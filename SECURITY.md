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
