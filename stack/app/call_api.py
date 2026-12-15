"""callclerk call-api: the only door into the stack.

POST /dispatch        start one call (token, guards, dry_run)
POST /internal/result worker posts the finished call here -> SQLite, summary, email, webhooks
GET  /calls, /calls/{id}, POST /do-not-call, GET /health, GET /health/full
"""
import asyncio
import json
import logging
import secrets
import shutil
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Literal
from zoneinfo import ZoneInfo

import httpx
from fastapi import FastAPI, Header, HTTPException
from livekit import api
from pydantic import BaseModel, ConfigDict, Field

import auth
import postcall
import render
import settings
import store
from common import QUIET_HOURS_DEFAULT, is_e164, normalize_phone, quiet_hours_warning
from prompts import clean_greeting, clean_language, load_persona
from trunk import ensure_trunk

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("call-api")

LK_URL = "http://livekit:7880"
# Premium / special-rate / emergency prefixes (E.164). Add your country's in the console.
DEFAULT_BLOCKED = "+64900,+640900,+64111,+1900,+1976,+1911,+449,+4487,+4470,+44999,+44112,+61190,+61000,+91100,+91112"


def lk_api() -> api.LiveKitAPI:
    return api.LiveKitAPI(LK_URL, settings.get("LIVEKIT_API_KEY"), settings.get("LIVEKIT_API_SECRET"))


def country() -> str:
    return settings.get("DEFAULT_COUNTRY_CODE").lstrip("+") or "64"


async def _housekeeping():
    """Every 15 min: health check (email only when UP/DOWN changes) and transcript retention."""
    await asyncio.sleep(60)
    while True:
        try:
            days = settings.get_int("TRANSCRIPT_RETENTION_DAYS", 0)
            n = store.purge_older_than(days) + store.purge_recordings(days, settings.DATA / "recordings")
            if n:
                log.info("retention: cleared %d old transcripts", n)
            if auth.admin().get("username") and settings.get("GOOGLE_API_KEY"):
                h = await health_full_run()
                if h["changed"]:
                    bad = ", ".join(f"{k}: {v['detail']}" for k, v in h["components"].items() if not v["ok"])
                    await asyncio.to_thread(postcall.send_email, {
                        "call_id": "health", "phone": "-", "target_name": f"System {h['status']}", "mode": "health",
                        "status": h["status"], "outcome": "health", "follow_up": bad or "All parts working again.",
                        "summary": "\n".join(h["healed"]) or "-", "task": "", "transcript": "[]", "duration_s": 0})
        except Exception as e:
            log.warning("housekeeping: %s", e)
        await asyncio.sleep(900)


@asynccontextmanager
async def lifespan(_app):
    store.init()
    settings.ensure_secrets()
    render.render()
    code = auth.setup_code()
    if code:
        log.warning("=" * 60)
        log.warning("FIRST-TIME SETUP: open http://localhost:8088 and enter setup code  %s", code)
        log.warning("=" * 60)
    task = asyncio.create_task(_housekeeping())
    yield
    task.cancel()


app = FastAPI(title="callclerk", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


_HOSTS = {"localhost", "127.0.0.1", "call-api", "host.docker.internal", "testserver"}


@app.middleware("http")
async def security_headers(request, call_next):
    # DNS-rebinding guard: only answer to known host names (add yours with ALLOWED_HOSTS=a.example,b.example).
    host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]").lower()
    extra = {h.strip().lower() for h in settings.get("ALLOWED_HOSTS").split(",") if h.strip()}
    if host not in _HOSTS | extra:
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse("unknown host", status_code=421)
    resp = await call_next(request)
    resp.headers["Content-Security-Policy"] = ("default-src 'self'; script-src 'self'; style-src 'self'; "
                                               "img-src 'self' data:; media-src 'self'; frame-ancestors 'none'; "
                                               "base-uri 'none'; form-action 'self'")
    resp.headers["X-Frame-Options"] = "DENY"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "no-referrer"
    resp.headers["Cache-Control"] = resp.headers.get("Cache-Control", "no-store")
    return resp


from console import router as console_router  # noqa: E402

app.include_router(console_router)


def _auth(token: str):
    good = settings.get("CALL_API_TOKEN")
    if len(good) < 32 or not secrets.compare_digest(token or "", good):
        raise HTTPException(401, "bad token")


class DispatchRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    phone: str = Field(default="", max_length=40)
    phone_e164: str = Field(default="", max_length=20)
    mode: Literal["recruiter", "personal", "general"] = "general"
    target_name: str = Field(default="", max_length=120)
    task: str = Field(default="", max_length=20000)
    callback_url: str = Field(default="", max_length=1000)
    source: str = Field(default="api", max_length=30)
    call_id: str = Field(default="", max_length=64, pattern=r"^[A-Za-z0-9_-]*$")
    dry_run: bool = False
    record: bool | None = None  # per-call override; can only turn recording OFF when it is on globally
    greeting: str = Field(default="", max_length=60)   # exact greeting to open with; empty = good morning/afternoon/evening
    language: str = Field(default="", max_length=40)   # lock the whole call to this language; empty = mirror the callee
    allow_quiet_hours: bool = False                     # call even when it is night / very early for the callee


def check_guards(phone: str) -> str | None:
    """Return an error message, or None when the number may be called now."""
    if not is_e164(phone):
        return "phone number is not valid"
    digits = phone[1:]
    ALLOWED = [c.strip().lstrip("+") for c in (settings.get("ALLOWED_COUNTRY_CODES") or country()).split(",") if c.strip()]
    BLOCKED = [p.strip() for p in (settings.get("BLOCKED_PREFIXES") or DEFAULT_BLOCKED).split(",") if p.strip()]
    MAX_PER_DAY = settings.get_int("MAX_CALLS_PER_DAY", 15)
    CALL_HOURS = settings.get("CALL_HOURS")
    if ALLOWED and not any(digits.startswith(c) for c in ALLOWED):
        return f"country not allowed (ALLOWED_COUNTRY_CODES={','.join(ALLOWED)})"
    if any(phone.startswith(p) for p in BLOCKED):
        return "premium / special-rate number blocked"
    if store.is_blocked(phone):
        return "number is on the do-not-call list"
    gap = store.seconds_since_last_call()
    if gap is not None and gap < settings.get_int("MIN_SECONDS_BETWEEN_CALLS", 60):
        return "please wait a minute between calls"
    gap = store.seconds_since_last_call(phone)
    if gap is not None and gap < 600:
        return "this number was called less than 10 minutes ago"
    if store.calls_since(24) >= MAX_PER_DAY:
        return f"daily limit reached ({MAX_PER_DAY} calls in 24 h)"
    if CALL_HOURS:
        try:
            start, end = CALL_HOURS.split("-")
            now = datetime.now(ZoneInfo(load_persona()["owner"]["timezone"])).strftime("%H:%M")
            if not (start <= now < end):
                return f"outside calling hours ({CALL_HOURS} local time)"
        except ValueError:
            pass
    return None


@app.post("/dispatch", status_code=202)
async def dispatch(req: DispatchRequest, x_call_token: str = Header(default=""), dry_run: bool = False):
    _auth(x_call_token)
    return await start_call(req, dry_run or req.dry_run)


_dispatch_lock = asyncio.Lock()


async def start_call(req: DispatchRequest, dry_run: bool = False) -> dict:
    phone = req.phone_e164 if is_e164(req.phone_e164) else normalize_phone(req.phone or req.phone_e164, country())
    if not req.task.strip():
        raise HTTPException(422, "task is empty")
    call_id = req.call_id or datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S") + "-" + uuid.uuid4().hex[:6]
    # Check the guards and reserve the slot in one step, so parallel requests cannot slip past the limits.
    async with _dispatch_lock:
        err = check_guards(phone)
        if not err and not req.allow_quiet_hours and not dry_run:  # a dry run never dials, so no warning
            err = quiet_hours_warning(phone, settings.get("QUIET_HOURS") or QUIET_HOURS_DEFAULT,
                                      load_persona()["owner"]["timezone"])
        if not err and store.get_call(call_id):
            err = "call_id already used"
        if err:
            store.audit(req.source, "dispatch_refused", err)
            raise HTTPException(409 if err == "call_id already used" or err.startswith("calling-hours") else 422, err)
        store.insert_call(call_id, source=req.source, phone=phone, target_name=req.target_name, mode=req.mode,
                          task=req.task[:20000], status="dry_run" if dry_run else "starting")
    problems = render.render()
    if problems and settings.get("SIP_MODE") == "asterisk-register" and not dry_run:
        store.update_call(call_id, status="dispatch_failed", end_reason="SIP settings incomplete")
        raise HTTPException(422, "SIP settings incomplete: " + "; ".join(problems))
    lk = lk_api()
    try:
        trunk_id = await ensure_trunk(lk)
        if dry_run:
            checks = await full_checks()
            return {"status": "dry_run_ok" if all(c["ok"] for c in checks.values()) else "dry_run_problems",
                    "call_id": call_id, "phone": phone, "trunk_ready": bool(trunk_id), "checks": checks}
        pitch = await postcall.build_pitch(req.task) if req.mode == "recruiter" else ""
        recording = (settings.get("RECORD_CALLS") == "1" and settings.get("SIP_MODE") == "asterisk-register"
                     and req.record is not False)
        meta = {"call_id": call_id, "phone_e164": phone, "mode": req.mode, "target_name": req.target_name,
                "task": req.task, "pitch": pitch, "greeting": clean_greeting(req.greeting),
                "language": clean_language(req.language), "trunk_id": trunk_id, "recording": recording,
                "style_tips": store.recent_lessons() if postcall.lessons_enabled() else ""}
        store.update_call(call_id, status="queued")
        store.audit(req.source, "dispatch", f"{call_id} {phone[:-4]}**** {req.mode} rec={int(recording)}")
        _callbacks[call_id] = req.callback_url
        room = f"call-{call_id}"
        await lk.room.create_room(api.CreateRoomRequest(name=room, empty_timeout=120, max_participants=4))
        await lk.agent_dispatch.create_dispatch(api.CreateAgentDispatchRequest(
            agent_name="callclerk", room=room, metadata=json.dumps(meta)))
    except HTTPException:
        raise
    except Exception as e:
        log.exception("dispatch failed")
        store.update_call(call_id, status="dispatch_failed", end_reason=f"dispatch: {type(e).__name__}")
        raise HTTPException(503, f"could not start the call: {type(e).__name__}: {str(e)[:150]}")
    finally:
        await lk.aclose()
    return {"status": "queued", "call_id": call_id, "phone": phone, "calls_last_24h": store.calls_since(24),
            "daily_limit": settings.get_int("MAX_CALLS_PER_DAY", 15)}


_callbacks: dict[str, str] = {}


class ResultBody(BaseModel):
    model_config = ConfigDict(extra="ignore")
    call_id: str
    status: str = "failed"
    duration_s: int = 0
    end_reason: str = ""
    transcript: list[dict] = []
    live_model: str = ""


@app.post("/internal/result", status_code=202)
async def result(body: ResultBody, x_call_token: str = Header(default="")):
    _auth(x_call_token)
    c = store.get_call(body.call_id)
    if not c or c.get("status") not in ("queued", "starting"):
        # unknown call, or a result was already stored: ignore (no duplicate emails / webhooks)
        return {"ok": False, "ignored": True}
    store.update_call(body.call_id, status="processing")
    asyncio.create_task(postcall.process_result(body.call_id, body.model_dump(), _callbacks.pop(body.call_id, "")))
    return {"ok": True}


@app.get("/calls")
async def calls(limit: int = 50, x_call_token: str = Header(default="")):
    _auth(x_call_token)
    return store.recent_calls(min(limit, 500))


@app.get("/calls/{call_id}")
async def call(call_id: str, x_call_token: str = Header(default="")):
    _auth(x_call_token)
    c = store.get_call(call_id)
    if not c:
        raise HTTPException(404, "not found")
    return c


class DncBody(BaseModel):
    phone: str
    note: str = ""


@app.post("/do-not-call")
async def do_not_call(body: DncBody, x_call_token: str = Header(default="")):
    _auth(x_call_token)
    phone = normalize_phone(body.phone, country())
    if not phone:
        raise HTTPException(422, "phone number is not valid")
    store.block(phone, body.note[:200])
    return {"ok": True, "phone": phone}


# ---------------- health ----------------
AMI_HOST = "asterisk"
WORKER_URL = "http://voice-agent:8081/"
_state: dict = {"status": None, "since": None}
_gemini_cache: dict = {"at": 0.0, "result": None}


async def _ami(actions: list[str], timeout: float = 8.0) -> str:
    async def run():
        r, w = await asyncio.open_connection(AMI_HOST, 5038)
        try:
            await r.readline()
            w.write(f"Action: Login\r\nUsername: healthcheck\r\nSecret: {settings.get('ASTERISK_AMI_SECRET')}\r\nEvents: off\r\n\r\n".encode())
            await w.drain()
            if "Success" not in (await r.readuntil(b"\r\n\r\n")).decode(errors="ignore"):
                raise RuntimeError("AMI login failed")
            out = ""
            for a in actions:
                w.write(a.encode())
                await w.drain()
                while True:
                    block = (await r.readuntil(b"\r\n\r\n")).decode(errors="ignore")
                    out += block
                    if "EventList: Complete" in block or ("Response:" in block and "EventList: start" not in block):
                        break
            w.write(b"Action: Logoff\r\n\r\n")
            await w.drain()
            return out
        finally:
            w.close()
    return await asyncio.wait_for(run(), timeout)


async def _asterisk_registered() -> tuple[bool, str]:
    if not settings.get("ASTERISK_AMI_SECRET"):
        return False, "AMI not configured"
    txt = await _ami(["Action: PJSIPShowRegistrationsOutbound\r\n\r\n"])
    for block in txt.split("\r\n\r\n"):
        if "OutboundRegistrationDetail" in block and "ObjectName: upstream-reg" in block:
            st = next((l.split(":", 1)[1].strip() for l in block.splitlines() if l.startswith("Status:")), "?")
            return st == "Registered", f"registration {st}"
    return False, "registration not found"


async def _http_ok(url: str) -> tuple[bool, str]:
    async with httpx.AsyncClient(timeout=5) as c:
        r = await c.get(url)
        return r.status_code == 200, f"HTTP {r.status_code}"


async def _trunk() -> tuple[bool, str]:
    lk = lk_api()
    try:
        return bool(await ensure_trunk(lk)), "trunk ready"
    finally:
        await lk.aclose()


async def _gemini() -> tuple[bool, str]:
    """Cheap model lookup (no audio), cached 1 h to save free quota."""
    if _gemini_cache["result"] and time.time() - _gemini_cache["at"] < 3600:
        return _gemini_cache["result"]
    from google import genai
    if not settings.get("GOOGLE_API_KEY"):
        return False, "Gemini API key not set"
    client = genai.Client(api_key=settings.get("GOOGLE_API_KEY"), http_options={"api_version": "v1beta"})
    models = [m for m in (settings.get("GEMINI_LIVE_MODEL"), settings.get("GEMINI_LIVE_FALLBACK_MODEL")) if m]
    errors = []
    for m in models:
        try:
            await asyncio.to_thread(client.models.get, model=m)
            res = (True, f"{m} reachable" + (" (fallback)" if m != models[0] else ""))
            break
        except Exception as e:
            errors.append(f"{m}: {str(e)[:80]}")
    else:
        res = (False, "; ".join(errors) or "GEMINI_LIVE_MODEL not set")
    _gemini_cache.update(at=time.time(), result=res)
    return res


def _resources() -> tuple[bool, str]:
    mem = {}
    with open("/proc/meminfo") as f:
        for line in f:
            k, v = line.split(":", 1)
            mem[k] = int(v.split()[0]) // 1024
    disk = shutil.disk_usage("/").free // (1024 ** 3)
    return mem.get("MemAvailable", 0) >= 250 and disk >= 2, f"RAM free {mem.get('MemAvailable', 0)} MB, disk free {disk} GB"


async def _check(fn) -> tuple[bool, str]:
    for attempt in (1, 2):  # one retry 3 s later so a blip does not raise an alarm
        try:
            res = fn()
            ok, detail = (await res) if asyncio.iscoroutine(res) else res
        except Exception as e:
            ok, detail = False, f"{type(e).__name__}: {str(e)[:120]}"
        if ok or attempt == 2:
            return ok, detail
        await asyncio.sleep(3)


async def full_checks() -> dict:
    checks = {"livekit": lambda: _http_ok(LK_URL), "worker": lambda: _http_ok(WORKER_URL),
              "sip_trunk": _trunk, "gemini": _gemini, "resources": _resources}
    if settings.get("SIP_MODE") == "asterisk-register":
        checks["asterisk"] = _asterisk_registered
    skip = {x.strip() for x in settings.get("HEALTH_IGNORE").split(",") if x.strip()}
    names = [n for n in checks if n not in skip]
    results = await asyncio.gather(*(_check(checks[n]) for n in names))
    return {n: {"ok": ok, "detail": d} for n, (ok, d) in zip(names, results)}


@app.get("/health")
async def health():
    return {"ok": True}


@app.get("/health/full")
async def health_full(x_call_token: str = Header(default="")):
    _auth(x_call_token)
    return await health_full_run()


async def health_full_run() -> dict:
    """Self-heal: asks Asterisk to re-register if the line dropped."""
    comps = await full_checks()
    healed = []
    if "asterisk" in comps and not comps["asterisk"]["ok"] and settings.get("ASTERISK_AMI_SECRET"):
        try:
            await _ami(["Action: PJSIPRegister\r\nRegistration: upstream-reg\r\n\r\n"])
            await asyncio.sleep(6)
            ok, d = await _asterisk_registered()
            healed.append(f"asterisk re-register -> {'Registered' if ok else d}")
            comps["asterisk"] = {"ok": ok, "detail": d + " (after re-register)"}
        except Exception as e:
            healed.append(f"asterisk re-register failed: {str(e)[:80]}")
    status = "UP" if all(c["ok"] for c in comps.values()) else "DOWN"
    prev = _state["status"]
    changed = (prev is None and status == "DOWN") or (prev is not None and prev != status)
    now = datetime.now(timezone.utc).isoformat()
    if prev != status:
        _state.update(status=status, since=now)
    return {"status": status, "previous": prev, "changed": changed, "since": _state["since"],
            "checked_at": now, "components": comps, "healed": healed}
