"""Regression tests for the security review (2026-12)."""
import asyncio
import ssl
from unittest import mock

from fastapi.testclient import TestClient

import auth
import call_api
import postcall
import settings
import store

H = {"X-Requested-With": "callclerk"}


def _login(c):
    auth.ADMIN_FILE.unlink(missing_ok=True)
    code = auth.setup_code()
    assert c.post("/api/setup", json={"code": code, "username": "sec", "password": "Abcdefgh1234"}, headers=H).status_code == 200


def test_logout_revokes_cookie():
    with TestClient(call_api.app) as c:
        _login(c)
        old = c.cookies.get("cc_session")
        assert c.post("/api/logout", headers=H).status_code == 200
        assert not auth.valid_session(old)


def test_non_ascii_login_is_401_not_500():
    with TestClient(call_api.app) as c:
        _login(c)
        auth._fails.clear()
        r = c.post("/api/login", json={"username": "bôss", "password": "pässwörd"}, headers=H)
        assert r.status_code == 401
        auth._fails.clear()


def test_bad_values_do_not_crash():
    with TestClient(call_api.app) as c:
        _login(c)
        assert c.post("/api/config", json={"MAX_CALL_SECONDS": "abc"}, headers=H).status_code == 422
        assert c.post("/api/persona", json={"yaml": "- just a list"}, headers=H).status_code == 422
        assert c.post("/api/call", json=["x"], headers=H).status_code == 422


def test_reused_call_id_cannot_overwrite_log():
    settings.save_config({"ALLOWED_COUNTRY_CODES": "64", "CALL_HOURS": ""})
    store.insert_call("keepme", phone="+6421000333", status="completed", task="original")
    with TestClient(call_api.app) as c:
        r = c.post("/dispatch", json={"phone": "021 555 0101", "task": "x", "call_id": "keepme"},
                   headers={"X-Call-Token": settings.get("CALL_API_TOKEN")})
        assert r.status_code in (409, 422)
    assert store.get_call("keepme")["task"] == "original"


def test_parallel_dispatch_cannot_bypass_limits():
    settings.save_config({"ALLOWED_COUNTRY_CODES": "64", "CALL_HOURS": "00:00-24:00", "MIN_SECONDS_BETWEEN_CALLS": "60"})
    # clear the cooldown left by other tests
    with store._conn() as con:
        con.execute("UPDATE calls SET created_at='2000-01-01T00:00:00+00:00'")

    async def slow_trunk(_lk):
        await asyncio.sleep(0.2)
        raise RuntimeError("stop here")

    async def go():
        reqs = [call_api.DispatchRequest(phone=f"02155501{i:02d}", task="x") for i in range(5)]
        return await asyncio.gather(*(call_api.start_call(r) for r in reqs), return_exceptions=True)

    with mock.patch.object(call_api, "ensure_trunk", slow_trunk), mock.patch.object(call_api.render, "render", lambda: []):
        res = asyncio.run(go())
    refused = [r for r in res if getattr(r, "status_code", 0) == 422 and "wait" in str(r.detail)]
    assert len(refused) == 4, res


def test_result_for_unknown_or_finished_call_is_ignored():
    with TestClient(call_api.app) as c:
        h = {"X-Call-Token": settings.get("CALL_API_TOKEN")}
        with mock.patch.object(postcall, "process_result") as pr:
            assert c.post("/internal/result", json={"call_id": "nope"}, headers=h).json().get("ignored")
            store.insert_call("done1", status="completed")
            assert c.post("/internal/result", json={"call_id": "done1"}, headers=h).json().get("ignored")
            pr.assert_not_called()


def test_smtp_verifies_certificates_and_subject_is_clean():
    settings.save_config({"SMTP_HOST": "smtp.example.com", "SMTP_PORT": "587", "EMAIL_TO": "a@example.com"})
    seen = {}

    class FakeSMTP:
        def __init__(self, *a, **k): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def starttls(self, context=None): seen["ctx"] = context
        def login(self, *a): pass
        def send_message(self, msg): seen["subject"] = msg["Subject"]

    with mock.patch.object(postcall.smtplib, "SMTP", FakeSMTP):
        assert postcall.send_email({"call_id": "x1", "status": "completed", "target_name": "Bob\r\nBcc: evil@example.com"})
    assert isinstance(seen["ctx"], ssl.SSLContext) and seen["ctx"].verify_mode == ssl.CERT_REQUIRED
    assert "\n" not in seen["subject"] and "\r" not in seen["subject"]


def test_ssrf_blocks_private_and_mapped_addresses():
    for bad in ("127.0.0.1", "10.0.0.5", "169.254.169.254", "0.0.0.0", "::1", "::ffff:127.0.0.1", "fd00::1", "100.64.0.1"):
        assert not postcall._public_ip(bad), bad
    assert postcall._public_ip("8.8.8.8")


def test_private_files_are_owner_only(tmp_path):
    import os
    p = tmp_path / "s.json"
    settings._write_private(p, {"a": 1})
    assert oct(os.stat(p).st_mode & 0o777) == "0o600"


def test_recording_lookup_cannot_escape_folder():
    import console
    assert console._recording("../../etc/passwd") is None
    assert console._recording("no-such-call") is None


def test_link_fetch_refuses_internal_and_odd_ports():
    for task in ("see http://127.0.0.1/jd", "see http://localhost/x", "https://example.com:8443/jd", "http://[::1]/"):
        assert asyncio.run(postcall.fetch_link_text(task)) == "", task


def test_link_fetch_connects_to_checked_ip_with_real_host_name():
    import httpx
    seen = {}

    class Peer:
        def get_extra_info(self, k):
            return ("93.184.215.14", 443) if k == "server_addr" else None

    def handler(request):
        seen.update(url=str(request.url), host=request.headers["host"], sni=request.extensions.get("sni_hostname"))
        return httpx.Response(200, headers={"content-type": "text/html"}, text="<p>Great job</p>",
                              extensions={"network_stream": Peer()})

    real = httpx.AsyncClient
    with mock.patch.object(postcall, "_resolve_public", lambda h: "93.184.215.14"), \
         mock.patch.object(postcall.httpx, "AsyncClient", lambda **k: real(transport=httpx.MockTransport(handler), **k)):
        text = asyncio.run(postcall.fetch_link_text("JD https://jobs.example.com/role?id=7"))
    assert text == "Great job"
    assert seen == {"url": "https://93.184.215.14/role?id=7", "host": "jobs.example.com", "sni": "jobs.example.com"}
