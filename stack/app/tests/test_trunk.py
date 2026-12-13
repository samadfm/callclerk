"""The SIP trunk must come back by itself after LiveKit/Redis lose it (restart) or when settings change."""
import asyncio
from types import SimpleNamespace

import settings
import trunk


class FakeSip:
    def __init__(self):
        self.trunks, self.n = {}, 0

    async def list_sip_outbound_trunk(self, _req):
        return SimpleNamespace(items=list(self.trunks.values()))

    async def create_sip_outbound_trunk(self, req):
        self.n += 1
        t = req.trunk
        tid = f"ST_{self.n}"
        self.trunks[tid] = SimpleNamespace(sip_trunk_id=tid, name=t.name, address=t.address, numbers=list(t.numbers),
                                           auth_username=t.auth_username, auth_password=t.auth_password)
        return self.trunks[tid]

    async def delete_sip_trunk(self, req):
        self.trunks.pop(req.sip_trunk_id, None)


def test_trunk_recreated_after_restart_and_on_settings_change():
    settings.save_config({"SIP_MODE": "asterisk-register", "SIP_CALLER_ID": "091234567"})
    lk = SimpleNamespace(sip=FakeSip())
    first = asyncio.run(trunk.ensure_trunk(lk))
    assert asyncio.run(trunk.ensure_trunk(lk)) == first and len(lk.sip.trunks) == 1   # reused, not duplicated
    lk.sip.trunks.clear()                                                            # LiveKit/Redis restarted
    second = asyncio.run(trunk.ensure_trunk(lk))
    assert second != first and second in lk.sip.trunks
    settings.save_config({"SIP_CALLER_ID": "099999999"})                             # caller ID changed in console
    third = asyncio.run(trunk.ensure_trunk(lk))
    assert third != second and list(lk.sip.trunks) == [third]


def test_fixed_trunk_id_that_vanished_is_reported(monkeypatch):
    monkeypatch.setenv("SIP_OUTBOUND_TRUNK_ID", "ST_gone")
    lk = SimpleNamespace(sip=FakeSip())
    try:
        asyncio.run(trunk.ensure_trunk(lk))
        assert False, "should fail"
    except RuntimeError as e:
        assert "does not exist" in str(e)
