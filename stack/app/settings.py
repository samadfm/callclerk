"""Runtime settings. Order: data/config.json (saved by the web console) > data/secrets.json (generated on
first boot) > environment > default. Files are re-read when they change, so most settings apply to the
next call without a restart. Nothing here is ever written to the repo."""
import json
import os
import secrets as _secrets
from pathlib import Path

DATA = Path(os.getenv("DATA_DIR", "/data"))
CONFIG_FILE = DATA / "config.json"
SECRETS_FILE = DATA / "secrets.json"
PERSONA_FILE = DATA / "persona.yaml"
_cache: dict = {}

# Keys the console may write (anything else is ignored). Secret ones are masked when read back.
EDITABLE = {
    "SIP_MODE": "asterisk-register", "SIP_HOST": "", "SIP_PORT": "5060", "SIP_TRANSPORT": "udp",
    "SIP_USERNAME": "", "SIP_AUTH_ID": "", "SIP_PASSWORD": "", "SIP_CALLER_ID": "", "SIP_FROM_HOST": "",
    "DIAL_FORMAT": "e164", "DEFAULT_COUNTRY_CODE": "64", "INTL_PREFIX": "00",
    "ALLOWED_COUNTRY_CODES": "", "BLOCKED_PREFIXES": "", "MAX_CALLS_PER_DAY": "15", "CALL_HOURS": "08:00-20:00",
    "QUIET_HOURS": "21:00-08:00",
    "MAX_CALL_SECONDS": "540", "RING_TIMEOUT_SECONDS": "40",
    "GOOGLE_API_KEY": "", "GEMINI_LIVE_MODEL": "gemini-4-live", "GEMINI_LIVE_FALLBACK_MODEL": "gemini-3.8-live",
    "GEMINI_VOICE": "", "TEXT_LLM_CHAIN": "gemini:gemini-flash-latest",
    "GROQ_API_KEY": "", "NVIDIA_API_KEY": "", "OPENROUTER_API_KEY": "",
    "SMTP_HOST": "", "SMTP_PORT": "587", "SMTP_USER": "", "SMTP_PASSWORD": "", "EMAIL_FROM": "", "EMAIL_TO": "",
    "RESULT_WEBHOOK_URL": "", "RESULT_WEBHOOK_TOKEN": "", "LESSONS_ENABLED": "0", "TRANSCRIPT_RETENTION_DAYS": "0",
    "ASTERISK_DENOISE": "1", "RECORD_CALLS": "0", "EMAIL_INCLUDE": "summary,transcript",
    "PUBLIC_IP": "auto",
}
SECRET_KEYS = {"SIP_PASSWORD", "GOOGLE_API_KEY", "GROQ_API_KEY", "NVIDIA_API_KEY", "OPENROUTER_API_KEY",
               "SMTP_PASSWORD", "RESULT_WEBHOOK_TOKEN"}


def _read(path: Path) -> dict:
    try:
        st = path.stat().st_mtime
    except FileNotFoundError:
        return {}
    hit = _cache.get(path)
    if hit and hit[0] == st:
        return hit[1]
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        data = {}
    _cache[path] = (st, data)
    return data


def get(key: str, default: str = "") -> str:
    for src in (_read(CONFIG_FILE), _read(SECRETS_FILE)):
        v = src.get(key)
        if v not in (None, ""):
            return str(v)
    v = os.getenv(key)
    if v not in (None, ""):
        return v
    return EDITABLE.get(key, default) or default


def get_int(key: str, default: int = 0) -> int:
    try:
        return int(get(key, str(default)))
    except ValueError:
        return default


def _write_private(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    write_private_text(tmp, json.dumps(data, indent=2))
    tmp.replace(path)


def write_private_text(path: Path, text: str):
    """Create/overwrite a file readable only by its owner (0600 from the first byte)."""
    path.unlink(missing_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(text)


def save_config(updates: dict) -> dict:
    """Merge console input into config.json. Masked/blank secret fields keep their old value."""
    cur = dict(_read(CONFIG_FILE))
    for k, v in updates.items():
        if k not in EDITABLE:
            continue
        v = str(v if v is not None else "").strip()
        if k in SECRET_KEYS and (v == "" or set(v) == {"*"}):
            continue
        cur[k] = v
    cur["schema_version"] = 1
    _write_private(CONFIG_FILE, cur)
    return cur


def public_config() -> dict:
    out = {}
    for k in EDITABLE:
        v = get(k)
        out[k] = ("********" if v else "") if k in SECRET_KEYS else v
    return out


def ensure_secrets() -> dict:
    """First boot: generate LiveKit keys, the call-api token and the Asterisk AMI secret."""
    cur = dict(_read(SECRETS_FILE))
    changed = False
    for k, make in (("LIVEKIT_API_KEY", lambda: "API" + _secrets.token_hex(6)),
                    ("LIVEKIT_API_SECRET", lambda: _secrets.token_urlsafe(32)),
                    ("CALL_API_TOKEN", lambda: _secrets.token_urlsafe(32)),
                    ("ASTERISK_AMI_SECRET", lambda: _secrets.token_urlsafe(24))):
        if not cur.get(k):
            cur[k] = make()
            changed = True
    if changed:
        _write_private(SECRETS_FILE, cur)
    return cur
