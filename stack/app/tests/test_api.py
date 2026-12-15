from fastapi.testclient import TestClient

import auth
import call_api
import settings

H = {"X-Requested-With": "callclerk"}


def client():
    return TestClient(call_api.app)


def test_console_security_headers_and_pages():
    with client() as c:
        r = c.get("/")
        assert r.status_code == 200 and "callclerk" in r.text
        assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
        assert c.get("/static/../settings.py").status_code == 404
        assert c.get("/docs").status_code == 404


def test_config_needs_login_and_csrf():
    with client() as c:
        assert c.get("/api/config").status_code == 401
        assert c.post("/api/config", json={}).status_code == 403


def test_full_console_flow():
    with client() as c:
        auth.ADMIN_FILE.unlink(missing_ok=True)
        code = auth.setup_code()
        assert c.post("/api/setup", json={"code": "NOPE", "username": "boss", "password": "Abcdefgh1234"}, headers=H).status_code == 400
        assert c.post("/api/setup", json={"code": code, "username": "boss", "password": "Abcdefgh1234"}, headers=H).status_code == 200
        assert c.post("/api/setup", json={"code": code, "username": "x2", "password": "Abcdefgh1234"}, headers=H).status_code == 400
        assert c.get("/api/config").status_code == 200
        assert c.post("/api/config", json={"SIP_PORT": "abc"}, headers=H).status_code == 422
        assert c.post("/api/config", json={"MAX_CALLS_PER_DAY": "5", "DEFAULT_COUNTRY_CODE": "64"}, headers=H).status_code == 200
        assert c.post("/api/persona", json={"yaml": "not: [valid"}, headers=H).status_code == 422
        assert c.post("/api/persona", json={"yaml": "owner:\n  full_name: Test Person\n"}, headers=H).status_code == 200
        tok = c.get("/api/token").json()["token"]
        assert len(tok) >= 32


def test_dispatch_guards():
    settings.save_config({"ALLOWED_COUNTRY_CODES": "64", "CALL_HOURS": "", "QUIET_HOURS": "off"})
    tok = settings.get("CALL_API_TOKEN")
    with client() as c:
        assert c.post("/dispatch", json={"phone": "021 123 4567", "task": "x"}).status_code == 401
        h = {"X-Call-Token": tok}
        r = c.post("/dispatch", json={"phone": "+14155550123", "task": "x"}, headers=h)
        assert r.status_code == 422 and "country" in r.text
        r = c.post("/dispatch", json={"phone": "0900 12345", "task": "x"}, headers=h)
        assert r.status_code == 422 and "premium" in r.text
        r = c.post("/do-not-call", json={"phone": "021 999 8888"}, headers=h)
        assert r.status_code == 200
        r = c.post("/dispatch", json={"phone": "021 999 8888", "task": "x"}, headers=h)
        assert r.status_code == 422 and "do-not-call" in r.text
        r = c.post("/dispatch", json={"phone": "021 123 4567", "task": "  "}, headers=h)
        assert r.status_code == 422


def test_dns_rebinding_blocked():
    with client() as c:
        assert c.get("/health", headers={"Host": "evil.example"}).status_code == 421
        assert c.get("/health", headers={"Host": "localhost:8088"}).status_code == 200


def test_audit_is_append_only_and_cooldown():
    import sqlite3
    import store
    store.audit("test", "x")
    con = sqlite3.connect(store.DB_PATH)
    try:
        con.execute("DELETE FROM audit_log")
        con.commit()
        assert False, "delete should fail"
    except sqlite3.DatabaseError:
        pass
    finally:
        con.rollback()
        con.close()
    store.insert_call("cool1", phone="+6421000111", status="queued")
    assert "wait" in (call_api.check_guards("+6421000222") or "")
