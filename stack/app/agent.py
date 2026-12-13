"""callclerk worker: dials via LiveKit SIP, talks with Gemini Live, posts the finished call to call-api."""
import asyncio
import json
import logging
import time
from datetime import datetime, timezone

import httpx
from google.genai import types
from google.protobuf.duration_pb2 import Duration
from livekit import api, rtc
from livekit.agents import Agent, AgentSession, JobContext, RoomInputOptions, WorkerOptions, cli, get_job_context
from livekit.plugins import google

import settings
from common import is_closing_reply, is_e164, is_goodbye, is_voicemail_greeting, map_sip_status, to_dial
from prompts import build_instructions, load_persona, opening_line, wrap_up_instruction

log = logging.getLogger("callclerk-agent")

API_VERSION = "v1beta"
CALL_API = "http://call-api:8088"
_model_ok: dict[str, float] = {}


async def pick_model() -> str:
    """Quick Live API handshake before dialling; if the main model fails (429/503/unsupported), use the fallback."""
    from google import genai
    MODEL, FALLBACK_MODEL = settings.get("GEMINI_LIVE_MODEL"), settings.get("GEMINI_LIVE_FALLBACK_MODEL")
    candidates = [MODEL] + ([FALLBACK_MODEL] if FALLBACK_MODEL and FALLBACK_MODEL != MODEL else [])
    for m in candidates:
        if time.time() - _model_ok.get(m, 0) < 600:
            return m
        try:
            client = genai.Client(api_key=settings.get("GOOGLE_API_KEY"), http_options={"api_version": API_VERSION})
            async def _probe():
                async with client.aio.live.connect(
                        model=m, config=types.LiveConnectConfig(response_modalities=["AUDIO"])):
                    pass
            await asyncio.wait_for(_probe(), timeout=6)
            _model_ok[m] = time.time()
            if m != MODEL:
                log.warning("using fallback model %s", m)
            return m
        except Exception as e:
            log.warning("model %s not usable: %s", m, str(e)[:200])
    return MODEL


# Turn-taking defaults that worked best on real phone calls (override in the environment if needed).
VAD_START = settings.get("VAD_START_SENSITIVITY", "DEFAULT").upper()
VAD_END = settings.get("VAD_END_SENSITIVITY", "LOW").upper()
VAD_SILENCE_MS = int(settings.get("VAD_SILENCE_MS", "700"))
VAD_PREFIX_MS = int(settings.get("VAD_PREFIX_MS", "300"))
HANGUP_SILENCE_S = float(settings.get("HANGUP_SILENCE_SECONDS", "3.0"))  # callee silence needed after our goodbye
HELLO_WAIT_S = float(settings.get("HELLO_WAIT_SECONDS", "0.9"))
PROACTIVE_AUDIO = settings.get("GEMINI_PROACTIVE_AUDIO", "0") == "1"
AFFECTIVE_DIALOG = settings.get("GEMINI_AFFECTIVE_DIALOG", "0") == "1"


def _vad_config() -> types.RealtimeInputConfig:
    aad = {"prefix_padding_ms": VAD_PREFIX_MS, "silence_duration_ms": VAD_SILENCE_MS}
    if VAD_START in ("HIGH", "LOW"):
        aad["start_of_speech_sensitivity"] = getattr(types.StartSensitivity, f"START_SENSITIVITY_{VAD_START}")
    if VAD_END in ("HIGH", "LOW"):
        aad["end_of_speech_sensitivity"] = getattr(types.EndSensitivity, f"END_SENSITIVITY_{VAD_END}")
    return types.RealtimeInputConfig(automatic_activity_detection=types.AutomaticActivityDetection(**aad))


def _optional_model_kwargs() -> dict:
    import inspect
    params = inspect.signature(google.realtime.RealtimeModel.__init__).parameters
    kw = {}
    if PROACTIVE_AUDIO and "proactivity" in params:
        kw["proactivity"] = True
    if AFFECTIVE_DIALOG and "enable_affective_dialog" in params:
        kw["enable_affective_dialog"] = True
    return kw


def now_iso():
    return datetime.now(timezone.utc).isoformat()


class CallState:
    def __init__(self, meta: dict):
        self.meta = meta
        self.transcript: list[dict] = []
        self.follow_ups: list[str] = []
        self.status = "failed"
        self.end_reason = ""
        self.started_at = now_iso()
        self.answered_ts: float | None = None
        self.identity = f"callee-{meta.get('call_id', 'x')}"
        self.ending = False
        self.callback_sent = False
        self.max_s = settings.get_int("MAX_CALL_SECONDS", 540)
        self.voicemail = False
        self.user_speaking = False
        self.last_user_activity = 0.0
        self.goodbye_gen = 0          # bump to cancel a pending goodbye hang-up
        self.goodbye_said_at = 0.0


async def hang_up(state: CallState, reason: str, session: AgentSession | None = None, grace: float = 1.5):
    """Goodbye path: wait for the goodbye audio to finish, drop the SIP leg, end the job."""
    if state.ending:
        return
    state.ending = True
    state.end_reason = state.end_reason or reason
    job = get_job_context()
    if session is not None:
        try:
            speech = session.current_speech
            if speech is not None:
                await speech.wait_for_playout()
        except Exception as e:
            log.info("wait_for_playout: %s", e)
    await asyncio.sleep(grace)  # audio still buffered in the SIP/RTP path
    try:
        await job.api.room.remove_participant(
            api.RoomParticipantIdentity(room=job.room.name, identity=state.identity))
    except Exception as e:  # participant may already be gone
        log.info("remove participant: %s", e)
    job.shutdown(reason=reason)


class Caller(Agent):
    """No live tools: tool calls inside the native-audio session caused Gemini to close it (1007).
    Follow-ups are extracted after the call by the n8n summary step."""

    def __init__(self, state: CallState):
        super().__init__(instructions=build_instructions(state.meta))
        self.state = state


async def send_callback(state: CallState):
    """Hand the finished call to call-api (SQLite log, summary, email, webhooks)."""
    if state.callback_sent:
        return
    state.callback_sent = True
    duration = int(time.time() - state.answered_ts) if state.answered_ts else 0
    payload = {"call_id": state.meta.get("call_id"), "status": state.status, "duration_s": duration,
               "transcript": state.transcript, "end_reason": state.end_reason or "ended",
               "live_model": state.meta.get("live_model", "")}
    async with httpx.AsyncClient(timeout=15) as client:
        for attempt in range(4):
            try:
                r = await client.post(f"{CALL_API}/internal/result", json=payload,
                                      headers={"X-Call-Token": settings.get("CALL_API_TOKEN")})
                if r.status_code < 500:
                    log.info("result sent: %s", r.status_code)
                    return
            except Exception as e:
                log.warning("result attempt %d failed: %s", attempt + 1, e)
            await asyncio.sleep(2 * (attempt + 1))


async def call_timer(session: AgentSession, state: CallState):
    await asyncio.sleep(max(state.max_s - 60, 0))
    if state.ending:
        return
    session.generate_reply(instructions=wrap_up_instruction())
    await asyncio.sleep(60)
    if not state.ending:
        session.generate_reply(instructions="Time is up. Say one short, warm goodbye sentence now.")
        await hang_up(state, "max_duration", session=session, grace=3)


async def goodbye_watch(session: AgentSession, state: CallState, gen: int):
    """After our goodbye: hang up only once the goodbye has played AND the callee stays quiet
    for HANGUP_SILENCE_S. If they speak again, the hang-up is cancelled and the chat goes on."""
    try:
        speech = session.current_speech
        if speech is not None:
            await speech.wait_for_playout()
    except Exception as e:
        log.info("wait_for_playout: %s", e)
    played = time.time()
    while not state.ending:
        await asyncio.sleep(0.2)
        if state.goodbye_gen != gen:
            return
        if state.user_speaking:
            continue
        quiet_since = max(played, state.last_user_activity)
        if time.time() - quiet_since >= HANGUP_SILENCE_S:
            log.info("hang-up: mutual goodbye / %.1fs silence after goodbye", HANGUP_SILENCE_S)
            await hang_up(state, "voicemail" if state.voicemail else "completed", grace=0.3)
            return


async def wait_call_active(ctx: JobContext, identity: str, timeout: float = 5.0):
    """Wait until LiveKit SIP reports the callee leg as answered (sip.callStatus == active)."""
    end = time.time() + timeout
    while time.time() < end:
        p = ctx.room.remote_participants.get(identity)
        if p is not None and p.attributes.get("sip.callStatus") == "active":
            return True
        await asyncio.sleep(0.05)
    return False


async def entrypoint(ctx: JobContext):
    try:
        meta = json.loads(ctx.job.metadata or "{}")
    except json.JSONDecodeError:
        meta = {}
    state = CallState(meta)

    async def on_shutdown(*_):
        await send_callback(state)
    ctx.add_shutdown_callback(on_shutdown)

    await ctx.connect()

    phone = meta.get("phone_e164", "")
    trunk_id = meta.get("trunk_id", "")
    if not is_e164(phone) or not trunk_id:
        state.end_reason = "invalid_phone" if not is_e164(phone) else "no_trunk_configured"
        ctx.shutdown(reason=state.end_reason)
        return

    model = await pick_model()
    state.meta["live_model"] = model
    # Built and started before dialing (Gemini session pre-warmed while the phone rings).
    session = AgentSession(
        llm=google.realtime.RealtimeModel(
            model=model, voice=settings.get("GEMINI_VOICE") or load_persona()["voice"].get("gemini_voice") or "Puck",
            temperature=0.6, api_version=API_VERSION,
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            realtime_input_config=_vad_config(),
            session_resumption=types.SessionResumptionConfig(),
            context_window_compression=types.ContextWindowCompressionConfig(
                sliding_window=types.SlidingWindow()),
            **_optional_model_kwargs(),
        ),
        false_interruption_timeout=1.5,
        resume_false_interruption=True,
    )

    @session.on("conversation_item_added")
    def _on_item(ev):
        item = ev.item
        text = getattr(item, "text_content", None)
        if text and getattr(item, "role", "") in ("user", "assistant"):
            state.transcript.append({"role": item.role, "text": text, "ts": now_iso()})
            if (item.role == "user" and state.answered_ts and not state.voicemail
                    and time.time() - state.answered_ts < 20 and is_voicemail_greeting(text)):
                state.voicemail = True
                state.status = "voicemail"
                log.info("voicemail greeting detected")
            if item.role == "user" and state.goodbye_said_at:
                state.goodbye_gen += 1
                if is_closing_reply(text):
                    # they answered our goodbye with "ok / bye / thanks": final quiet check, then hang up
                    asyncio.create_task(goodbye_watch(session, state, state.goodbye_gen))
                else:
                    state.goodbye_said_at = 0.0  # a real new question: keep talking
                    log.info("hang-up cancelled: callee said more after goodbye")
            elif item.role == "assistant" and state.goodbye_said_at and not is_goodbye(text):
                state.goodbye_gen += 1
                state.goodbye_said_at = 0.0
            if item.role == "assistant" and state.answered_ts and is_goodbye(text):
                state.goodbye_said_at = time.time()
                state.goodbye_gen += 1
                asyncio.create_task(goodbye_watch(session, state, state.goodbye_gen))

    heard_them = asyncio.Event()
    agent_spoke = asyncio.Event()

    @session.on("agent_state_changed")
    def _on_agent_state(ev):
        if getattr(ev, "new_state", "") == "speaking":
            agent_spoke.set()

    @session.on("user_state_changed")
    def _on_user_state(ev):
        new = getattr(ev, "new_state", "")
        state.last_user_activity = time.time()
        state.user_speaking = new == "speaking"
        if new == "speaking":
            heard_them.set()  # (speech only pauses a pending hang-up; real words cancel it, see _on_item)

    @ctx.room.on("participant_disconnected")
    def _on_left(p: rtc.RemoteParticipant):
        if p.identity == state.identity and not state.ending:
            state.ending = True
            state.end_reason = state.end_reason or "remote_hangup"
            ctx.shutdown(reason="remote_hangup")

    start_task = asyncio.create_task(session.start(
        agent=Caller(state), room=ctx.room,
        room_input_options=RoomInputOptions(participant_identity=state.identity)))

    try:
        await ctx.api.sip.create_sip_participant(api.CreateSIPParticipantRequest(
            room_name=ctx.room.name, sip_trunk_id=trunk_id,
            sip_call_to=to_dial(phone, settings.get("DIAL_FORMAT"), settings.get("DEFAULT_COUNTRY_CODE"),
                                settings.get("INTL_PREFIX")),
            headers={"X-Callclerk-Id": str(meta.get("call_id", "")), "X-Callclerk-Rec": "1" if meta.get("recording") else "0"},
            participant_identity=state.identity, participant_name=meta.get("target_name") or phone,
            wait_until_answered=True, play_dialtone=False,
            ringing_timeout=Duration(seconds=settings.get_int("RING_TIMEOUT_SECONDS", 40)),
            max_call_duration=Duration(seconds=state.max_s + 30),
        ))
    except api.TwirpError as e:
        code = (e.metadata or {}).get("sip_status_code")
        state.status = map_sip_status(code)
        state.end_reason = f"sip {code or '?'}: {e.message}"[:200]
        log.info("call not answered: %s", state.end_reason)
        start_task.cancel()
        ctx.shutdown(reason=state.status)
        return
    except Exception as e:
        state.end_reason = f"dial error: {e}"[:200]
        start_task.cancel()
        ctx.shutdown(reason="failed")
        return

    await start_task
    await wait_call_active(ctx, state.identity)
    state.answered_ts = time.time()
    state.status = "completed"
    heard_them.clear()
    agent_spoke.clear()
    # Most people say "Hello?" within a second of answering. If they do, Gemini replies to it
    # with the opening line (its instructions say so). If they stay silent, we open ourselves.
    if HELLO_WAIT_S > 0:
        try:
            await asyncio.wait_for(heard_them.wait(), timeout=HELLO_WAIT_S)
        except asyncio.TimeoutError:
            pass
    if heard_them.is_set():
        log.info("callee spoke first; Gemini answers with the opening")
        try:  # safety net: if Gemini did not answer their hello, open ourselves
            await asyncio.wait_for(agent_spoke.wait(), timeout=3.0)
        except asyncio.TimeoutError:
            heard_them.clear()
    if not heard_them.is_set() and not agent_spoke.is_set():
        await asyncio.sleep(0.2)
        session.generate_reply(
            instructions=(f'The call just connected. Say your opening now: "{opening_line(meta)}" '
                          "then continue naturally as your instructions describe."))
    asyncio.create_task(call_timer(session, state))


if __name__ == "__main__":
    cli.run_app(WorkerOptions(entrypoint_fnc=entrypoint, agent_name="callclerk", ws_url="ws://livekit:7880",
                              api_key=settings.get("LIVEKIT_API_KEY"), api_secret=settings.get("LIVEKIT_API_SECRET")))
