"""Render Asterisk config into data/rendered/asterisk/. The asterisk container watches that folder and
reloads on change, so the console never needs Docker access."""
import re

import settings

OUT = settings.DATA / "rendered" / "asterisk"
DOCKER_SUBNET = "172.16.0.0/12"


def _v(key: str, pattern: str = r"[^\s;\[\]]*") -> str:
    """Config values may not contain newlines, ';' or brackets (no config injection)."""
    val = settings.get(key).strip()
    return val if re.fullmatch(pattern, val) else ""


PJSIP_BASE = """; Rendered by callclerk. Do not edit: change settings in the web console.
[global]
type=global
user_agent=callclerk
keep_alive_interval=15

[transport-udp]
type=transport
protocol=udp
bind=0.0.0.0:5062
{external}local_net=172.16.0.0/12
local_net=192.168.0.0/16
local_net=10.0.0.0/8

; ---------- LiveKit SIP (Docker network only, no auth) ----------
[livekit]
type=endpoint
transport=transport-udp
context=from-livekit
disallow=all
allow=ulaw,alaw
direct_media=no
rtp_symmetric=yes
force_rport=yes
dtmf_mode=rfc4733

[livekit-identify]
type=identify
endpoint=livekit
match={subnet}
"""

PJSIP_UPSTREAM = """
; ---------- Your SIP provider (Asterisk registers like a desk phone) ----------
[upstream-auth]
type=auth
auth_type=userpass
username={auth_id}
password={password}

[upstream-reg]
type=registration
transport=transport-udp
outbound_auth=upstream-auth
server_uri=sip:{host}:{port}
client_uri=sip:{user}@{host}
contact_user={user}
expiration=120
retry_interval=30
forbidden_retry_interval=120
max_retries=10000
line=yes
endpoint=upstream

[upstream-aor]
type=aor
contact=sip:{host}:{port}
qualify_frequency=30

[upstream]
type=endpoint
transport=transport-udp
context=from-upstream
disallow=all
allow=ulaw,alaw
outbound_auth=upstream-auth
aors=upstream-aor
from_user={user}
from_domain={from_host}
direct_media=no
rtp_symmetric=yes
force_rport=yes
rewrite_contact=yes
send_pai=no
dtmf_mode=rfc4733

[upstream-identify]
type=identify
endpoint=upstream
match={host}
"""

EXTENSIONS = """; Rendered by callclerk.
[general]
static=yes
writeprotect=yes

[from-livekit]
exten => _X.,1,NoOp(callclerk call to ${{EXTEN}})
 same => n,Set(CC_ID=${{FILTER(A-Za-z0-9_-,${{PJSIP_HEADER(read,X-Callclerk-Id)}})}})
{record} same => n,Dial(PJSIP/${{EXTEN}}@upstream,45,b(callee-audio^s^1))
 same => n,Hangup()

[callee-audio]
exten => s,1,{denoise}
 same => n,Return()

[from-upstream]
; Inbound calls are not answered.
exten => _X.,1,Hangup()
exten => s,1,Hangup()
"""

MANAGER = """; AMI for the call-api health check only. Port 5038 is never published.
[general]
enabled = yes
port = 5038
bindaddr = 0.0.0.0
displayconnects = no

[healthcheck]
secret = {secret}
deny = 0.0.0.0/0.0.0.0
permit = {subnet}
read = system,reporting
write = system
"""


def render() -> list[str]:
    """Write the files; return the list of problems (empty = ready)."""
    OUT.mkdir(parents=True, exist_ok=True)
    problems = []
    public_ip = _v("PUBLIC_IP", r"auto|\d{1,3}(\.\d{1,3}){3}|")
    ip = public_ip if public_ip and public_ip != "auto" else "AUTO_PUBLIC_IP"  # start.sh fills in the real IP
    external = f"external_media_address={ip}\nexternal_signaling_address={ip}\n"
    pjsip = PJSIP_BASE.format(external=external, subnet=DOCKER_SUBNET)
    if settings.get("SIP_MODE") == "asterisk-register":
        host = _v("SIP_HOST", r"[A-Za-z0-9.-]+")
        user = _v("SIP_USERNAME", r"[A-Za-z0-9_.+@-]+")
        pw = settings.get("SIP_PASSWORD")
        if not host or not user or not pw:
            problems.append("SIP host, username and password are needed")
        if any(c in pw for c in "\r\n;"):
            problems.append("SIP password may not contain ';' or line breaks")
            pw = ""
        if not problems:
            pjsip += PJSIP_UPSTREAM.format(
                host=host, port=_v("SIP_PORT", r"\d{1,5}") or "5060", user=user,
                auth_id=_v("SIP_AUTH_ID", r"[A-Za-z0-9_.+@-]*") or user, password=pw,
                from_host=_v("SIP_FROM_HOST", r"[A-Za-z0-9.-]*") or host)
    # Recording is decided per call by call-api (X-Callclerk-Rec header). CC_ID is filtered to [A-Za-z0-9_-].
    record = (" same => n,Set(CC_REC=${FILTER(01,${PJSIP_HEADER(read,X-Callclerk-Rec)})})\n"
              " same => n,ExecIf($[\"${CC_REC}\" = \"1\" & \"${CC_ID}\" != \"\"]?MixMonitor(/recordings/${CC_ID}.wav))\n")
    denoise = "Set(DENOISE(rx)=on)" if settings.get("ASTERISK_DENOISE") != "0" else "NoOp(denoise off)"
    files = {
        "pjsip.conf": pjsip,
        "extensions.conf": EXTENSIONS.format(record=record, denoise=denoise),
        "manager.conf": MANAGER.format(secret=settings.get("ASTERISK_AMI_SECRET"), subnet=DOCKER_SUBNET),
        "rtp.conf": "[general]\nrtpstart=10200\nrtpend=10240\n",
    }
    for name, text in files.items():
        path = OUT / name
        if not path.exists() or path.read_text(encoding="utf-8") != text:
            tmp = path.with_name(name + ".tmp")  # write then rename: Asterisk never sees a half-written file
            if name in ("pjsip.conf", "manager.conf"):
                settings.write_private_text(tmp, text)  # SIP password / AMI secret: owner-only from the start
            else:
                tmp.write_text(text, encoding="utf-8")
            tmp.replace(path)
    return problems
