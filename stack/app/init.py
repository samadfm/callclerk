"""First step of every `docker compose up`: make secrets (first boot only) and render server configs."""
import settings
import render

LIVEKIT = """port: 7880
rtc:
  tcp_port: 7881
  port_range_start: 50000
  port_range_end: 50060
  use_external_ip: false
redis:
  address: redis:6379
keys:
  {key}: {secret}
logging:
  level: info
"""

SIP = """api_key: {key}
api_secret: {secret}
ws_url: ws://livekit:7880
redis:
  address: redis:6379
sip_port: 5070
rtp_port: 10000-10040
use_external_ip: {external}
logging:
  level: info
"""


def main():
    s = settings.ensure_secrets()
    out = settings.DATA / "rendered"
    out.mkdir(parents=True, exist_ok=True)
    (settings.DATA / "recordings").mkdir(exist_ok=True)
    k, sec = s["LIVEKIT_API_KEY"], s["LIVEKIT_API_SECRET"]
    external = "true" if settings.get("SIP_MODE") == "direct-trunk" else "false"
    for name, text in (("livekit.yaml", LIVEKIT.format(key=k, secret=sec)),
                       ("sip.yaml", SIP.format(key=k, secret=sec, external=external))):
        p = out / name
        p.write_text(text, encoding="utf-8")
        p.chmod(0o644)  # read by the livekit containers (non-root); contains only the internal API key
    render.render()
    import os
    if hasattr(os, "geteuid") and os.geteuid() == 0:  # hand the data folder to the app user (uid 10001)
        own = (str(settings.DATA / "recordings"), str(settings.DATA / "n8n"))  # owned by asterisk / n8n users
        for root, dirs, files in os.walk(settings.DATA):
            if root.startswith(own):
                continue
            for n in [root] + [os.path.join(root, f) for f in files]:
                try:
                    os.chown(n, 10001, 10001)
                except OSError:
                    pass
    try:
        os.chmod(settings.DATA, 0o700)  # other users on this computer cannot browse data/ (containers use mounts)
    except OSError:
        pass
    print("callclerk init: secrets ready, configs rendered")


if __name__ == "__main__":
    main()
