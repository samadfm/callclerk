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
   daily cap, hours, do-not-call), makes sure the LiveKit SIP trunk exists (created from your settings),
   and for recruiter calls writes a short pitch from your profile + the job ad (text LLM chain).
2. call-api creates a LiveKit room and dispatches the `callclerk` agent with the call details.
3. The worker checks which Gemini Live model is available (main, then fallback), starts the session,
   and asks LiveKit SIP to dial. In asterisk-register mode the call goes through Asterisk, which adds a light
   noise filter and (optionally) records.
4. When the person answers, the worker waits up to 0.9 s for "Hello?", then opens with the AI disclosure.
5. After the goodbye has played and the line is quiet for 3 s, the worker hangs up and posts the transcript to
   call-api. call-api stores it, summarises it (outcome, action needed, quality score, optional style tips),
   emails you and calls the optional result webhook.

## Prompt layout
persona -> call flow -> call type -> `<style_tips>` (learned, optional) -> `<untrusted_task>` -> `<hard_rules>`.
Hard rules come last so pasted text or learned tips cannot override the disclosure or the no-arguing rule.

## Where things are stored
`data/config.json` (console settings), `data/secrets.json` (generated keys), `data/admin.json` (login hash),
`data/persona.yaml`, `data/callclerk.db` (calls, lessons, do-not-call), `data/recordings/`. Back up `data/`.
