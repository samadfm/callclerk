# Security policy

## Reporting a vulnerability
Please **do not open a public issue**. Use GitHub's private reporting: *Security* tab > *Report a vulnerability*.
We aim to reply within 7 days.

## Supported versions
Only the latest release on `main` gets security fixes.

## What callclerk does by default
- Console and API listen on `127.0.0.1` only. LiveKit, Redis and Asterisk AMI have no host ports.
- One admin login (scrypt-hashed password, HttpOnly + SameSite=Strict session cookie, lockout after 5 failed tries),
  created only with a one-time setup code printed in the server logs.
- API calls need a 256-bit random token. Strict CSP, no iframes, no API docs endpoint.
- Toll-fraud guards enforced server-side: country allowlist, premium/emergency prefix blocklist, daily cap,
  calling hours, maximum call length, do-not-call list, 1 call per minute, same number at most every 10 minutes.
- Append-only activity log (logins, failed logins, setting changes, token views/rotation, every call request).
- Secrets live in `./data` (git-ignored, docker-ignored, files `0600`). Nothing secret is baked into images.
- Containers run as non-root with all Linux capabilities dropped and `no-new-privileges`.
- Task text and fetched job ads are treated as untrusted data in the AI prompt; hard rules come last.

See `docs/SECURITY_GUIDE.md` for running it on a server or exposing it over HTTPS.

## Secrets in config files (known CodeQL alerts)

GitHub code scanning (CodeQL) reports "Clear-text storage of sensitive information" in
`stack/app/render.py` and `stack/app/init.py`. This is expected and accepted:

- Asterisk reads the SIP password and AMI secret only from `pjsip.conf` / `manager.conf`, and LiveKit /
  LiveKit SIP read their API key only from `livekit.yaml` / `sip.yaml`. Neither program can take a hash or
  an encrypted value, so these files must hold the real secret.
- The files live under `data/`, which is created `0700` (only its owner can open it). `pjsip.conf`,
  `manager.conf`, `secrets.json`, `config.json`, `admin.json` and the setup code are created `0600` from
  the first byte. The LiveKit files are `0644` inside that folder because the LiveKit containers run as a
  different user; they hold only the internal LiveKit key, which is never exposed outside Docker.
- No secret is written to logs, the call log or emails, and `data/` is in `.gitignore` and `.dockerignore`.

Keep `data/` private: do not sync it to cloud folders or share it. Back it up like a password file.
