"""A real (non dry-run) dispatch must reach LiveKit: room + agent dispatch with the call metadata."""
import json
from types import SimpleNamespace
from unittest import mock

from fastapi.testclient import TestClient

import call_api
import settings
import store


class FakeLK:
    def __init__(self):
        self.rooms, self.dispatches = [], []

        async def create_room(req):
            self.rooms.append(req)

        async def create_dispatch(req):
            self.dispatches.append(req)

        self.room = SimpleNamespace(create_room=create_room)
        self.agent_dispatch = SimpleNamespace(create_dispatch=create_dispatch)

    async def aclose(self):
        pass


def test_real_dispatch_reaches_livekit():
    settings.save_config({"ALLOWED_COUNTRY_CODES": "64", "CALL_HOURS": "00:00-24:00", "SIP_MODE": "existing-pbx",
                          "QUIET_HOURS": "off"})
    store.init()
    with store._conn() as con:  # clear cool-downs left by other tests
        con.execute("UPDATE calls SET created_at='2000-01-01T00:00:00+00:00'")
    lk = FakeLK()

    async def trunk(_lk):
        return "ST_test"

    with mock.patch.object(call_api, "lk_api", lambda: lk), mock.patch.object(call_api, "ensure_trunk", trunk), \
         mock.patch.object(call_api.render, "render", lambda: []), TestClient(call_api.app) as c:
        r = c.post("/dispatch", json={"phone": "021 555 0199", "task": "Ask about the parcel", "mode": "general"},
                   headers={"X-Call-Token": settings.get("CALL_API_TOKEN")})
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["status"] == "queued"
    assert len(lk.rooms) == 1 and len(lk.dispatches) == 1
    d = lk.dispatches[0]
    assert d.agent_name == "callclerk" and d.room == f"call-{body['call_id']}"
    meta = json.loads(d.metadata)
    assert meta["phone_e164"] == "+64215550199" and meta["trunk_id"] == "ST_test" and meta["task"] == "Ask about the parcel"
    assert store.get_call(body["call_id"])["status"] == "queued"


def _clear_cooldowns():
    with store._conn() as con:
        con.execute("UPDATE calls SET created_at='2000-01-01T00:00:00+00:00'")


async def _no_checks():
    return {"ok": {"ok": True, "detail": "test"}}


def test_quiet_hours_warning_blocks_unless_allowed():
    """Calling-hours warning: refused (nothing dialled) unless allow_quiet_hours=true; greeting/language reach the worker."""
    settings.save_config({"ALLOWED_COUNTRY_CODES": "64", "CALL_HOURS": "00:00-24:00", "SIP_MODE": "existing-pbx",
                          "QUIET_HOURS": "00:00-23:59"})
    store.init()
    lk = FakeLK()

    async def trunk(_lk):
        return "ST_test"

    h = {"X-Call-Token": settings.get("CALL_API_TOKEN")}
    body = {"phone": "021 555 0177", "task": "Ask about the parcel", "mode": "personal", "target_name": "Sam",
            "greeting": "Kia ora", "language": "Maori"}
    with mock.patch.object(call_api, "lk_api", lambda: lk), mock.patch.object(call_api, "ensure_trunk", trunk), \
         mock.patch.object(call_api.render, "render", lambda: []), TestClient(call_api.app) as c:
        _clear_cooldowns()
        r = c.post("/dispatch", json=body, headers=h)
        assert r.status_code == 409 and "calling-hours warning" in r.text, r.text
        assert lk.dispatches == []
        _clear_cooldowns()
        with mock.patch.object(call_api, "full_checks", _no_checks):
            r = c.post("/dispatch", json={**body, "dry_run": True}, headers=h)  # dry run is never blocked
        assert r.status_code == 202 and r.json()["status"] == "dry_run_ok", r.text
        assert lk.dispatches == []
        _clear_cooldowns()
        r = c.post("/dispatch", json={**body, "allow_quiet_hours": True}, headers=h)
    settings.save_config({"QUIET_HOURS": "off"})
    assert r.status_code == 202, r.text
    meta = json.loads(lk.dispatches[0].metadata)
    assert meta["greeting"] == "Kia ora" and meta["language"] == "Maori"
