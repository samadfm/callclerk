"""Console login: one admin account, scrypt-hashed password, signed HttpOnly session cookie, lockout.

First visit: the page asks for the one-time SETUP CODE (printed in `docker compose logs call-api` and saved in
data/setup-code.txt) plus a new username and password. After that the setup code is deleted.
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import time

import settings

ADMIN_FILE = settings.DATA / "admin.json"
SETUP_CODE_FILE = settings.DATA / "setup-code.txt"
SESSION_TTL = 12 * 3600
_fails: dict[str, list[float]] = {}


def _hash(password: str, salt: bytes) -> str:
    return base64.b64encode(hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)).decode()


def admin() -> dict:
    try:
        return json.loads(ADMIN_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def needs_setup() -> bool:
    return not admin().get("username")


def setup_code() -> str:
    """Create (once) the one-time code that proves the visitor can read the server's logs/files."""
    if not needs_setup():
        return ""
    if SETUP_CODE_FILE.exists():
        return SETUP_CODE_FILE.read_text(encoding="utf-8").strip()
    code = "-".join(secrets.token_hex(2).upper() for _ in range(3))
    settings.DATA.mkdir(parents=True, exist_ok=True)
    SETUP_CODE_FILE.write_text(code, encoding="utf-8")
    try:
        os.chmod(SETUP_CODE_FILE, 0o600)
    except OSError:
        pass
    return code


def password_problem(pw: str) -> str | None:
    if len(pw) < 12:
        return "Password must be at least 12 characters."
    if pw.lower() == pw or pw.upper() == pw or not any(c.isdigit() for c in pw):
        return "Use upper and lower case letters and at least one number."
    return None


def create_admin(code: str, username: str, password: str) -> str | None:
    if not needs_setup():
        return "Admin already exists."
    if not code or not hmac.compare_digest(code.strip().upper().encode(), setup_code().encode()):
        return "Setup code is wrong. Find it with: docker compose logs call-api"
    username = username.strip()
    if not (3 <= len(username) <= 40) or not username.replace("_", "").replace(".", "").isalnum():
        return "Username: 3-40 letters, numbers, dot or underscore."
    err = password_problem(password)
    if err:
        return err
    salt = secrets.token_bytes(16)
    data = {"username": username, "salt": base64.b64encode(salt).decode(), "hash": _hash(password, salt),
            "session_key": secrets.token_urlsafe(32), "created": int(time.time())}
    settings._write_private(ADMIN_FILE, data)
    SETUP_CODE_FILE.unlink(missing_ok=True)
    return None


def locked(ip: str) -> bool:
    now = time.time()
    _fails[ip] = [t for t in _fails.get(ip, []) if now - t < 900]
    return len(_fails[ip]) >= 5


def check_login(ip: str, username: str, password: str) -> bool:
    if locked(ip):
        return False
    a = admin()
    ok = bool(a) and hmac.compare_digest(username.strip().encode(), a["username"].encode()) and hmac.compare_digest(
        _hash(password, base64.b64decode(a["salt"])).encode(), a["hash"].encode())
    if not ok:
        _fails.setdefault(ip, []).append(time.time())
        time.sleep(0.5)
    else:
        _fails.pop(ip, None)
    return ok


def change_password(old: str, new: str) -> str | None:
    a = admin()
    if not hmac.compare_digest(_hash(old, base64.b64decode(a["salt"])).encode(), a["hash"].encode()):
        return "Current password is wrong."
    err = password_problem(new)
    if err:
        return err
    salt = secrets.token_bytes(16)
    a.update(salt=base64.b64encode(salt).decode(), hash=_hash(new, salt), session_key=secrets.token_urlsafe(32))
    settings._write_private(ADMIN_FILE, a)  # new session_key logs out every other session
    return None


def make_session() -> str:
    a = admin()
    exp = str(int(time.time()) + SESSION_TTL)
    sig = hmac.new(a["session_key"].encode(), f"{a['username']}|{exp}".encode(), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"


def valid_session(cookie: str) -> bool:
    a = admin()
    if not cookie or not a.get("session_key") or "." not in cookie:
        return False
    exp, sig = cookie.split(".", 1)
    if not exp.isdigit() or int(exp) < time.time():
        return False
    good = hmac.new(a["session_key"].encode(), f"{a['username']}|{exp}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig.encode(), good.encode())


def revoke_sessions():
    """New session key: every issued cookie stops working (used on logout)."""
    a = admin()
    if a.get("username"):
        a["session_key"] = secrets.token_urlsafe(32)
        settings._write_private(ADMIN_FILE, a)
