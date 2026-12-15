"""Small pure helpers shared by the worker and call-api: phone numbers, dial formats, goodbye detection."""
import re
from urllib.parse import urlsplit, urlunsplit

E164_RE = re.compile(r"^\+[1-9]\d{7,14}$")


def is_e164(value) -> bool:
    return isinstance(value, str) and bool(E164_RE.match(value))


def normalize_phone(raw: str, country_code: str) -> str:
    """'021 123 4567' + '64' -> '+64211234567'. Returns '' when it cannot be made E.164."""
    s = str(raw or "").strip()
    plus = s.startswith("+")
    digits = re.sub(r"\D", "", s)
    if not digits:
        return ""
    if plus:
        out = "+" + digits
    elif digits.startswith("00"):
        out = "+" + digits[2:]
    elif digits.startswith(country_code) and len(digits) > 9:
        out = "+" + digits
    elif digits.startswith("0"):
        out = "+" + country_code + digits[1:]
    else:
        out = "+" + country_code + digits
    return out if is_e164(out) else ""


def to_dial(phone_e164: str, fmt: str = "e164", country: str = "64", intl_prefix: str = "00") -> str:
    """Number format the SIP provider expects.
    e164: +6421..., digits: 6421..., national: 021... (other countries get intl_prefix + digits)."""
    if fmt == "e164":
        return phone_e164
    digits = phone_e164.lstrip("+")
    if fmt == "national":
        if digits.startswith(country):
            return "0" + digits[len(country):]
        return intl_prefix + digits
    return digits


def map_sip_status(code) -> str:
    try:
        code = int(code)
    except (TypeError, ValueError):
        return "failed"
    if code in (486, 600):
        return "busy"
    if code in (408, 480, 487):
        return "no_answer"
    if code in (603, 403):
        return "rejected"
    return "failed"


def rewrite_callback(url: str) -> str:
    """URLs that say localhost mean the Docker host when used from inside a container."""
    if not url:
        return ""
    parts = urlsplit(url)
    if (parts.hostname or "") in ("localhost", "127.0.0.1", "::1", "0.0.0.0"):
        parts = parts._replace(netloc="host.docker.internal" + (f":{parts.port}" if parts.port else ""))
    return urlunsplit(parts)


_GOODBYES = re.compile(
    r"\b(good ?bye|bye(?: ?bye)?|take care|ka kite|alvida|khuda ?hafiz|allah ?hafiz|adios|ciao)\b[\s!.,]*$"
    r"|\b(have a (?:great|lovely|good|nice|wonderful) (?:day|evening|night|afternoon|weekend|one))\b[^?]{0,40}$",
    re.IGNORECASE)


def is_goodbye(text: str) -> bool:
    """True when the agent's turn ENDS with a farewell (only the tail is checked)."""
    tail = (text or "").strip()[-80:]
    return bool(tail) and "?" not in tail[-30:] and bool(_GOODBYES.search(tail))


_VOICEMAIL = re.compile(
    r"leave (?:a|your) (?:message|name)|after the (?:tone|beep)|not available|unavailable|voice ?mail|mailbox"
    r"|can'?t (?:take|come to) (?:your|the) (?:call|phone)|record your message|at the tone|is not reachable",
    re.IGNORECASE)


def is_voicemail_greeting(text: str) -> bool:
    return bool(text) and bool(_VOICEMAIL.search(text))


_CLOSING = re.compile(
    r"\b(bye|good ?bye|ok(?:ay)?|thanks?|thank you|theek hai|thik hai|achha|accha|shukriya|khuda ?hafiz|allah ?hafiz"
    r"|see you|talk (?:to you )?later|take care|have a good \w+|cheers|alright|sure|done)\b", re.IGNORECASE)


def is_closing_reply(text: str) -> bool:
    """Short callee reply that only acknowledges a goodbye (no new question)."""
    t = (text or "").strip()
    return bool(t) and "?" not in t and len(t.split()) <= 8 and bool(_CLOSING.search(t))


_PII = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+|\+?\d[\d \-]{6,}\d|https?://\S+")


def scrub_pii(text: str) -> str:
    return _PII.sub("[removed]", str(text or ""))


def style_tips(raw, max_tips: int = 12, max_chars: int = 1200) -> str:
    """Clean, de-duplicate and cap lessons from earlier calls (newline separated)."""
    seen, out, total = set(), [], 0
    for line in str(raw or "").splitlines():
        tip = _PII.sub("", line).strip(" -*\t")[:200]
        key = re.sub(r"\W+", " ", tip.lower()).strip()
        if len(tip) < 8 or key in seen:
            continue
        if total + len(tip) > max_chars or len(out) >= max_tips:
            break
        seen.add(key)
        out.append("- " + tip)
        total += len(tip)
    return "\n".join(out)


# ---------- calling-hours warning (callee's local time) ----------
QUIET_HOURS_DEFAULT = "21:00-08:00"
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d-([01]\d|2[0-3]):[0-5]\d$")


def callee_timezones(phone_e164: str, default_tz: str = "UTC") -> list[str]:
    """Time zones of the callee's number (from libphonenumber data); default_tz when unknown."""
    try:
        import phonenumbers
        from phonenumbers import timezone as pn_tz
        zones = [z for z in pn_tz.time_zones_for_number(phonenumbers.parse(phone_e164)) if "/" in z and "Unknown" not in z]
        if zones:
            return list(zones)
    except Exception:
        pass
    return [default_tz]


def in_window(hhmm: str, window: str) -> bool:
    start, end = window.split("-")
    return (start <= hhmm < end) if start <= end else (hhmm >= start or hhmm < end)


def quiet_hours_warning(phone_e164: str, window: str = QUIET_HOURS_DEFAULT, default_tz: str = "UTC",
                        now=None) -> str | None:
    """Warning text when it is night or very early for the callee, else None. "off" or "" turns it off.
    Numbers that span several time zones warn when any of them is inside the window."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    window = (window or "").replace(" ", "")
    if not window or window.lower() == "off" or not _HHMM.match(window):
        return None
    now = now or datetime.now(timezone.utc)
    for tz in callee_timezones(phone_e164, default_tz):
        try:
            hhmm = now.astimezone(ZoneInfo(tz)).strftime("%H:%M")
        except Exception:
            continue
        if in_window(hhmm, window):
            return (f"calling-hours warning: it is {hhmm} for the person you are calling ({tz}), inside quiet hours "
                    f"{window}. Not started. To call anyway, send it again with allow_quiet_hours=true.")
    return None
