# Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Status: registration *Rejected* / 401 / 403 | Wrong username, Auth ID or password | Re-enter them; ask your provider whether the Auth ID differs from the username |
| Status: registration *Unregistered*, no errors | Provider not reachable / wrong port | Check server and port; try TCP; check firewall |
| Phone never rings, logs show 403 on INVITE | Provider only accepts registered devices | Use `asterisk-register` mode |
| Rings but 404/484 | Number format | Change *How your provider wants numbers* |
| Call connects, nobody hears anything / one-way audio | NAT | Turn **SIP ALG off** on your router; set Public IP; forward UDP 10200-10240 (Asterisk mode) |
| AI silent at start | Gemini key or model | Status tab: Gemini check; set a fallback model |
| AI talks over a voicemail greeting | No answering-machine detection yet | Known limit; it waits for the beep in most cases |
| Call ends at ~9 min | Gemini Live session limit | By design; raise only up to 600 s |
| No email | SMTP | Use an app password (Gmail: Google account > Security > App passwords), port 587 |
| `daily limit reached` | Guard | Raise *Max calls per 24 h* |
| Windows: high CPU / many proxy processes | Big UDP port ranges on Docker Desktop | Keep the default small RTP ranges |

Logs: `docker compose logs -f call-api voice-agent asterisk sip`.
Forgot the console password: stop the stack, delete `data/admin.json`, start, use the new setup code.
