# Running callclerk safely

## Defaults (keep them)
- Console/API bound to `127.0.0.1:8088`. Nothing else has a host port except RTP media ranges.
- Do not publish Asterisk 5062 or AMI 5038. They are internal on purpose.

## Using it from another device
Pick one:
1. **Tailscale / WireGuard** (easiest and safest): keep the default binding and reach the computer over the VPN.
2. **Reverse proxy with HTTPS** (Caddy, nginx, Cloudflare Tunnel with Access): proxy to `127.0.0.1:8088`.
   Add an extra login layer (Cloudflare Access / basic auth) in front. Never expose plain HTTP.
   callclerk only answers known host names (DNS-rebinding guard): add yours to the `call-api` service as
   `environment: [ALLOWED_HOSTS=calls.example.com]`.

Do not set `CONSOLE_BIND=0.0.0.0` on a machine with a public IP.

## Keep it safe
- Use a long password; rotate the API token if it ever appears in a screenshot or chat.
- Keep the country allowlist to your own country and the daily cap low. Premium and emergency prefixes are blocked;
  add your country's special-rate prefixes in Safety rules.
- Ask your SIP provider for a spending limit and to block international/premium calls you don't need.
- Update regularly: `git pull && docker compose up -d --build`.
- Back up `data/` privately; it holds your secrets and call history.
