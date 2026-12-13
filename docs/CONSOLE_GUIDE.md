# Console guide (with screenshots)

The console is at **http://localhost:8088** after `./start.sh` (Windows: `start.ps1`).
Screens below use demo data.

## 1. First run: create your admin login
The setup code is printed by the start script and in `docker compose logs call-api`. It works once.

![First run](images/01-first-run.png)

## 2. Status
Every part shows OK or *Needs attention* with the reason. Fill the numbered tabs until all are green.

![Status](images/02-status.png)

## 3. Phone line
Pick how you connect, enter what your provider gave you, and choose the number format your provider expects.

![Phone line](images/03-phone-line.png)

## 4. AI
Paste your free Gemini key (aistudio.google.com). Keep a fallback model set: the worker switches by itself if
Google retires the main one. Extra free text keys (Groq, NVIDIA, OpenRouter) are optional.

## 5. About you
Your name, pronouns, time zone, an optional second language, and the only facts the assistant may use in
recruiter calls.

![About you](images/04-about-you.png)

## 6. Email and privacy
SMTP for the after-call email (use an app password), what each email contains, recording on/off,
learning from past calls, noise filter, retention, and an optional webhook (n8n / Google Sheets).

![Email and privacy](images/05-email-privacy.png)

## 7. Safety rules
Countries allowed, daily cap, calling hours, maximum length, blocked prefixes.

![Safety rules](images/06-safety-rules.png)

## 8. Make a call
Keep *Dry run* ticked for the first try: it checks everything without dialling.

![Make a call](images/07-make-a-call.png)

## 9. Call log
Click a row for the summary, action needed, task, transcript and recording.

![Call log](images/09-call-log.png)

## 10. Ways to call
The console, an n8n form, Claude Desktop / MCP, or plain HTTP, all using your API token.

![Ways to call](images/08-ways-to-call.png)

## Security tab
Show or rotate the API token, change your password, and read the append-only activity log.
