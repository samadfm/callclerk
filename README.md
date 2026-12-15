# callclerk

**A self-hosted AI phone assistant that makes outbound calls for you over your own SIP line. $0/month on free tiers.**

Tell it who to call and why (from a web page, an n8n form, Claude/any MCP client, or a simple HTTP call).
It phones the person, says clearly that it is an AI assistant calling on your behalf, has a natural
two-way conversation with Google Gemini Live, and emails you a summary, the action you need to take, and
the transcript (plus the recording, if you turn recording on).

Made for one person or a small office: booking appointments, following up with recruiters, passing on
messages to family. **It is not a cold-calling or bulk-dialling tool**, and it refuses to become one
(see [Legal and ethics](#legal-and-ethics)).

## What makes it different
- **Works with ordinary SIP accounts.** Most home/small-business VoIP lines only accept a registered phone.
  callclerk includes an Asterisk bridge that registers like a desk phone, so you don't need Twilio or a trunk.
- **Browser setup.** No config files to edit. Start it, open the console, fill six short tabs, press Test.
- **Private by default.** Everything runs on your machine; secrets stay in `./data`.
- **Safe by default.** AI disclosure is built in, plus country allowlist, premium-number block, daily cap,
  calling hours and an automatic do-not-call list.
- **Polite call openings.** It greets (your exact words, or good morning/afternoon/evening), checks it is
  talking to the right person before saying why it calls, never tells a receptionist or a voicemail the
  details, asks if it is a good time, and recaps the next step before goodbye. You can lock a call to one
  language, and it warns you before calling someone at night or very early in *their* time zone.

## Screenshots
| First run | Status | Make a call |
|---|---|---|
| ![First run](docs/images/01-first-run.png) | ![Status](docs/images/02-status.png) | ![Make a call](docs/images/07-make-a-call.png) |
| **Phone line** | **Email & privacy** | **Call log** |
| ![Phone line](docs/images/03-phone-line.png) | ![Email and privacy](docs/images/05-email-privacy.png) | ![Call log](docs/images/09-call-log.png) |

Full walkthrough: [docs/CONSOLE_GUIDE.md](docs/CONSOLE_GUIDE.md).

## How it works
```mermaid
flowchart LR
  A[Console / n8n form / MCP / HTTP] -->|token| B(call-api)
  B --> C[LiveKit]
  C --> D[AI worker<br/>Gemini Live]
  C --> E[LiveKit SIP]
  E -->|asterisk-register| F[Asterisk bridge] --> G[(Your SIP provider)]
  E -->|direct-trunk / PBX| G
  G --> H((Phone))
  D -->|transcript| B --> I[SQLite log + summary + email]
```
Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Quick start (about 15 minutes)
You need: Docker (Docker Desktop on Windows/macOS), a SIP account that can call phones, and a free
Gemini API key from [Google AI Studio](https://aistudio.google.com).

```sh
git clone https://github.com/<you>/callclerk.git
cd callclerk
./start.sh          # Windows: powershell -ExecutionPolicy Bypass -File .\start.ps1
```
1. Open **http://localhost:8088**. Enter the **setup code** the script printed
   (or run `docker compose logs call-api`) and create your admin login.
2. Fill the tabs in order: **Phone line**, **AI**, **About you**, **Email & privacy**, **Safety rules**.
3. **Status** should be all green. Then **Make a call** > dry run > then call your own mobile.

Step-by-step with screenshots: [docs/CONSOLE_GUIDE.md](docs/CONSOLE_GUIDE.md).

Want n8n too? `docker compose --profile with-n8n up -d`, then import `n8n/workflows/01-call-form.json`.

## Ways to start a call
| Way | Good for | How |
|---|---|---|
| Console | Testing | "Make a call" tab |
| n8n form | A bookmark on your phone | `n8n/workflows/01-call-form.json` |
| Claude Desktop / MCP | "Call the dentist and move my appointment" | [mcp/README.md](mcp/README.md) |
| HTTP | Scripts, other tools | `POST /dispatch` with `X-Call-Token` (example in the console) |

## Costs and limits
| Part | Cost | Limit to know |
|---|---|---|
| Gemini Live (free tier) | $0 | Rate limits; a session lasts about 10 minutes, so calls are capped at 9 minutes by default. Google may use free-tier data to improve its products. |
| Summary model (Gemini / Groq / NVIDIA free tiers) | $0 | Rate limits; chain falls back automatically. |
| Your SIP provider | Their per-minute price | Calls to mobiles usually cost more. |
| Hardware | Your PC or a small VPS | About 2 GB RAM free. |

Models change often. Set the live model and a fallback in the console (AI tab); the worker switches to
the fallback automatically if the main one is unavailable.

## SIP setups
Choose in the console: **username + password line** (Asterisk bridge, default), **SIP trunk**, or **own PBX**.
See [docs/SIP_PROVIDERS.md](docs/SIP_PROVIDERS.md) and [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md)
(401/403, no ring, one-way audio, SIP ALG, Windows).

## Security
Console on `127.0.0.1` only, admin login with lockout, API token, strict server-side call guards, non-root
containers. Read [SECURITY.md](SECURITY.md) and [docs/SECURITY_GUIDE.md](docs/SECURITY_GUIDE.md) before exposing anything.

## Legal and ethics
**Not legal advice. You are responsible for every call you make.** In short:
- The assistant always says it is an AI calling on your behalf and that the call is transcribed
  (or recorded and transcribed). This cannot be turned off.
- Do not use it for marketing or unsolicited sales calls. In the US, the FCC (Feb 2024) ruled that AI voices
  are "artificial voices" under the TCPA: such calls need prior express consent. The EU/UK (GDPR, PECR),
  New Zealand (Privacy Act 2020, Fair Trading Act) and most countries have similar rules.
- Some places require everyone's consent before recording. Leave recording off unless you are sure.
- Anyone who asks not to be called again goes on the do-not-call list automatically.

More: [docs/LEGAL.md](docs/LEGAL.md).

## Roadmap
Answering-machine detection with a custom Asterisk image, optional local speech pipeline (Whisper + Piper),
IVR menu navigation (DTMF), multiple users.

## Licence
Apache-2.0. Third-party components: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
