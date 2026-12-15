"""Web console: first-run admin setup, login, settings, persona, status, test email, test call, call log."""
import asyncio
import json
import re
import secrets
from pathlib import Path

import yaml
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel

import auth
import postcall
import render
import settings
import store

router = APIRouter()
STATIC = Path(__file__).resolve().parent / "static"
COOKIE = "cc_session"
RECORDINGS = settings.DATA / "recordings"


def require_login(request: Request):
    if request.method != "GET" and request.headers.get("x-requested-with") != "callclerk":
        raise HTTPException(403, "missing CSRF header")
    if not auth.valid_session(request.cookies.get(COOKIE, "")):
        raise HTTPException(401, "please log in")


def _ip(request: Request) -> str:
    return request.client.host if request.client else "?"


@router.get("/", response_class=HTMLResponse)
async def page():
    return HTMLResponse((STATIC / "console.html").read_text(encoding="utf-8"))


@router.get("/static/{name}")
async def static(name: str):
    if name not in ("console.js", "console.css"):
        raise HTTPException(404)
    return FileResponse(STATIC / name, headers={"Cache-Control": "no-cache"})


@router.get("/api/state")
async def state(request: Request):
    return {"needs_setup": auth.needs_setup(), "logged_in": auth.valid_session(request.cookies.get(COOKIE, ""))}


class SetupBody(BaseModel):
    code: str
    username: str
    password: str


def _set_cookie(resp: Response, request: Request):
    resp.set_cookie(COOKIE, auth.make_session(), max_age=auth.SESSION_TTL, httponly=True, samesite="strict",
                    secure=request.url.scheme == "https", path="/")


@router.post("/api/setup")
async def setup(body: SetupBody, request: Request, response: Response):
    if request.headers.get("x-requested-with") != "callclerk":
        raise HTTPException(403, "missing CSRF header")
    if auth.locked(_ip(request)):
        raise HTTPException(429, "Too many attempts. Wait 15 minutes.")
    err = await asyncio.to_thread(auth.create_admin, body.code, body.username, body.password)
    store.audit(_ip(request), "admin_setup", "ok" if not err else "refused")
    if err:
        auth._fails.setdefault(_ip(request), []).append(__import__("time").time())
        raise HTTPException(400, err)
    _set_cookie(response, request)
    return {"ok": True}


class LoginBody(BaseModel):
    username: str
    password: str


@router.post("/api/login")
async def login(body: LoginBody, request: Request, response: Response):
    if request.headers.get("x-requested-with") != "callclerk":
        raise HTTPException(403, "missing CSRF header")
    if auth.locked(_ip(request)):
        raise HTTPException(429, "Too many failed logins. Wait 15 minutes.")
    if not await asyncio.to_thread(auth.check_login, _ip(request), body.username, body.password):
        store.audit(_ip(request), "login_failed", "locked" if auth.locked(_ip(request)) else "")
        raise HTTPException(401, "Wrong username or password.")
    store.audit(_ip(request), "login", body.username[:40])
    _set_cookie(response, request)
    return {"ok": True}


@router.post("/api/logout")
async def logout(request: Request, response: Response):
    if request.headers.get("x-requested-with") != "callclerk":
        raise HTTPException(403, "missing CSRF header")
    if auth.valid_session(request.cookies.get(COOKIE, "")):
        auth.revoke_sessions()  # the old cookie is useless even if it was copied
        store.audit(_ip(request), "logout")
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


class PasswordBody(BaseModel):
    old: str
    new: str


@router.post("/api/password")
async def password(body: PasswordBody, request: Request, response: Response):
    require_login(request)
    err = await asyncio.to_thread(auth.change_password, body.old, body.new)
    if err:
        raise HTTPException(400, err)
    store.audit(_ip(request), "password_changed")
    _set_cookie(response, request)
    return {"ok": True}


@router.get("/api/config")
async def get_config(request: Request):
    require_login(request)
    persona = settings.PERSONA_FILE.read_text(encoding="utf-8") if settings.PERSONA_FILE.exists() else \
        (Path("/app/persona.example.yaml").read_text(encoding="utf-8")
         if Path("/app/persona.example.yaml").exists() else "")
    return {"config": settings.public_config(), "persona": persona, "persona_saved": settings.PERSONA_FILE.exists(),
            "username": auth.admin().get("username")}


@router.post("/api/config")
async def save_config(request: Request):
    require_login(request)
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(422, "bad body")
    errs = validate(body)
    if errs:
        raise HTTPException(422, " ".join(errs))
    settings.save_config(body)
    store.audit(_ip(request), "config_saved", ",".join(sorted(k for k in body if k in settings.EDITABLE))[:300])
    problems = render.render()
    return {"ok": True, "problems": problems}


def validate(c: dict) -> list[str]:
    errs = []
    rules = {
        "SIP_MODE": r"asterisk-register|direct-trunk|existing-pbx", "SIP_PORT": r"\d{1,5}",
        "SIP_TRANSPORT": r"udp|tcp|tls", "DIAL_FORMAT": r"e164|national|digits", "DEFAULT_COUNTRY_CODE": r"\+?\d{1,4}",
        "SIP_HOST": r"[A-Za-z0-9.-]{0,253}", "SIP_FROM_HOST": r"[A-Za-z0-9.-]{0,253}",
        "SIP_USERNAME": r"[A-Za-z0-9_.+@-]{0,80}", "SIP_AUTH_ID": r"[A-Za-z0-9_.+@-]{0,80}",
        "SIP_CALLER_ID": r"\+?[A-Za-z0-9_.-]{0,40}", "MAX_CALLS_PER_DAY": r"\d{1,3}",
        "CALL_HOURS": r"(\d\d:\d\d-\d\d:\d\d)?", "QUIET_HOURS": r"(\d\d:\d\d-\d\d:\d\d|off)?", "MAX_CALL_SECONDS": r"\d{2,4}", "SMTP_PORT": r"\d{1,5}",
        "PUBLIC_IP": r"auto|\d{1,3}(\.\d{1,3}){3}", "RECORD_CALLS": r"[01]", "LESSONS_ENABLED": r"[01]",
        "ASTERISK_DENOISE": r"[01]", "TRANSCRIPT_RETENTION_DAYS": r"\d{1,4}",
        "EMAIL_INCLUDE": r"[a-z,]{0,60}", "ALLOWED_COUNTRY_CODES": r"[+\d, ]{0,60}", "BLOCKED_PREFIXES": r"[+\d, ]{0,400}",
        "RESULT_WEBHOOK_URL": r"(https?://\S{3,500})?",
    }
    for k, pat in rules.items():
        if k in c and not re.fullmatch(pat, str(c[k] or "").strip()):
            errs.append(f"{k} looks wrong.")
    secs = str(c.get("MAX_CALL_SECONDS") or "540").strip()
    if secs.isdigit() and int(secs) > 600:
        errs.append("MAX_CALL_SECONDS: Gemini Live sessions end at about 10 minutes, use 600 or less.")
    return errs


class PersonaBody(BaseModel):
    yaml: str


@router.post("/api/persona")
async def save_persona(body: PersonaBody, request: Request):
    require_login(request)
    if len(body.yaml) > 20000:
        raise HTTPException(422, "Persona is too long.")
    try:
        data = yaml.safe_load(body.yaml)
    except yaml.YAMLError:
        data = None
    if not (isinstance(data, dict) and isinstance(data.get("owner"), dict) and data["owner"].get("full_name")):
        raise HTTPException(422, "Persona is not valid YAML or owner.full_name is missing.")
    settings.PERSONA_FILE.parent.mkdir(parents=True, exist_ok=True)
    settings.write_private_text(settings.PERSONA_FILE, body.yaml)
    store.audit(_ip(request), "persona_saved")
    return {"ok": True}


@router.get("/api/audit")
async def audit_log(request: Request):
    require_login(request)
    return store.recent_audit(200)


@router.get("/api/token")
async def token(request: Request):
    require_login(request)
    store.audit(_ip(request), "token_viewed")
    return {"token": settings.get("CALL_API_TOKEN")}


@router.post("/api/token/rotate")
async def rotate(request: Request):
    require_login(request)
    cur = json.loads(settings.SECRETS_FILE.read_text(encoding="utf-8"))
    cur["CALL_API_TOKEN"] = secrets.token_urlsafe(32)
    settings._write_private(settings.SECRETS_FILE, cur)
    store.audit(_ip(request), "token_rotated")
    return {"token": cur["CALL_API_TOKEN"]}


@router.get("/api/status")
async def status(request: Request):
    require_login(request)
    from call_api import full_checks
    return {"checks": await full_checks(), "calls_last_24h": store.calls_since(24),
            "daily_limit": settings.get_int("MAX_CALLS_PER_DAY", 15), "render_problems": render.render()}


@router.post("/api/test-email")
async def test_email(request: Request):
    require_login(request)
    ok = await asyncio.to_thread(postcall.send_email, {
        "call_id": "test", "phone": "-", "target_name": "Test email", "mode": "test", "status": "test",
        "outcome": "test", "summary": "If you can read this, email notifications work.", "follow_up": "",
        "task": "", "transcript": "[]", "duration_s": 0})
    if not ok:
        raise HTTPException(400, "Email failed. Check SMTP host, port, user and app password (see Docker logs).")
    return {"ok": True}


@router.post("/api/call")
async def call(request: Request):
    require_login(request)
    from call_api import DispatchRequest, start_call
    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(422, "bad body")
    try:
        req = DispatchRequest(**{**body, "source": "console"})
    except ValueError as e:
        raise HTTPException(422, str(e)[:300])
    return await start_call(req, bool(body.get("dry_run")))


@router.get("/api/calls")
async def calls(request: Request):
    require_login(request)
    return store.recent_calls(100)


@router.get("/api/calls/{call_id}")
async def call_detail(call_id: str, request: Request):
    require_login(request)
    c = store.get_call(call_id)
    if not c:
        raise HTTPException(404)
    c["has_recording"] = _recording(call_id) is not None
    return c


def _recording(call_id: str) -> Path | None:
    """The file name comes from the stored call record (not from the URL) and must stay inside RECORDINGS."""
    c = store.get_call(call_id) if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", call_id) else None
    if not c:
        return None
    name = f"{c['call_id']}.wav"
    for p in RECORDINGS.glob("*.wav"):
        if p.name == name and p.is_file():
            return p
    return None


@router.get("/api/recordings/{call_id}")
async def recording(call_id: str, request: Request):
    require_login(request)
    p = _recording(call_id)
    if not p:
        raise HTTPException(404)
    return FileResponse(p, media_type="audio/wav", filename=f"{call_id}.wav")
