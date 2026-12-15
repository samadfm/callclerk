# Architecture

| Container | Job | Host ports |
|---|---|---|
| `init` | First boot: makes secrets in `data/secrets.json`; every boot: renders LiveKit/SIP/Asterisk config | none |
| `call-api` | Web console, `/dispatch` API, guards, SQLite log, summaries, email, health checks | `127.0.0.1:8088` |
| `voice-agent` | livekit-agents worker: dials, talks with Gemini Live, sends the transcript to call-api | none |
| `livekit` | Media server the worker and SIP bridge meet in | none |
| `sip` | LiveKit SIP: turns the room into a SIP call | RTP `10000-10040/udp` |
| `asterisk` | Registers to your provider and relays calls (asterisk-register mode) | RTP `10200-10240/udp` |
| `redis` | LiveKit state | none |
| `n8n` (optional profile) | Call form, optional Google Sheets log | `127.0.0.1:5678` |

## A call, step by step
1. A trigger sends `POST /dispatch` with the token. call-api checks the guards (country, premium prefixes,
   daily cap, hours, do-not-call, and quiet hours in the callee's own time zone), makes sure the LiveKit SIP trunk exists (created from your settings),
   and for recruiter calls writes a short pitch from your profile + the job ad (text LLM chain).
2. call-api creates a LiveKit room and dispatches the `callclerk` agent with the call details.
3. The worker checks which Gemini Live model is available (main, then fallback), starts the session,
   and asks LiveKit SIP to dial. In asterisk-register mode the call goes through Asterisk, which adds a light
   noise filter and (optionally) records.
4. When the person answers, the worker waits up to 0.9 s for "Hello?", then opens (see "How a call opens").
5. After the goodbye has played and the line is quiet for 3 s, the worker hangs up and posts the transcript to
   call-api. call-api stores it, summarises it (outcome, action needed, quality score, optional style tips),
   emails you and calls the optional result webhook.

## How a call opens
1. **Greeting.** The call's `greeting` exactly as given; otherwise good morning / afternoon / evening in the
   owner's time zone (or the persona's `second_language.greeting` when that language is locked).
2. **Identity first.** With a `target_name`, the opening is only "..., am I speaking with <name>?". Nothing about
   the reason for the call is said until they confirm. Without a name, the opening carries the AI disclosure.
3. **Someone else answers.** The assistant says it is an AI assistant calling for you, then only asks whether the
   person is available or when to call back. It never gives the reason or details.
4. **Good time?** After the name is confirmed: AI disclosure + transcription notice, then "Is now a good time
   for two minutes?". If not, it asks for a better time and closes politely.
5. **Voicemail.** One short fixed message (who called, for whom, will try again). Never the reason or details.
6. **Language lock.** With `language`, the whole call (greeting kept as written, disclosure, fallback line,
   voicemail) is in that language. Empty = the assistant mirrors the other person.
7. **Recap.** Before goodbye it repeats the main point and next step in one sentence and waits for a yes.
8. **Quiet hours.** `QUIET_HOURS` (default `21:00-08:00`, `off` to disable) is checked against the callee's
   time zone(s) from the number. Inside it, `/dispatch` answers 409 with a warning and nothing is dialled,
   unless the request has `allow_quiet_hours: true`. A dry run is never blocked. `CALL_HOURS` (your own time)
   still applies as before. Note: a mobile number in a country with several time zones (US, Canada, Australia,
   Russia, Brazil...) maps to all of them, and the warning fires if any one is in quiet hours, so such numbers
   are blocked for much of the day. Send `allow_quiet_hours: true` when you know their local time is fine.

## Prompt layout
persona -> call flow -> call type -> `<style_tips>` (learned, optional) -> `<untrusted_task>` -> `<hard_rules>`.
Hard rules come last so pasted text or learned tips cannot override the disclosure or the no-arguing rule.

## Where things are stored
`data/config.json` (console settings), `data/secrets.json` (generated keys), `data/admin.json` (login hash),
`data/persona.yaml`, `data/callclerk.db` (calls, lessons, do-not-call), `data/recordings/`. Back up `data/`.
