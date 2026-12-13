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
    settings.save_config({"ALLOWED_COUNTRY_CODES": "64", "CALL_HOURS": "00:00-24:00", "SIP_MODE": "existing-pbx"})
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
