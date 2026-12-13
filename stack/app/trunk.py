"""Find-or-create the LiveKit SIP outbound trunk from .env (no manual trunk step).

SIP_MODE=asterisk-register  LiveKit -> Asterisk bridge (asterisk:5062, no auth) -> your provider (registration)
SIP_MODE=direct-trunk       LiveKit -> provider trunk with digest auth (Twilio/Telnyx/VoIP.ms style)
SIP_MODE=existing-pbx       LiveKit -> your PBX (FreePBX/3CX/...) as a SIP trunk/extension
"""
import asyncio
import logging
from livekit import api

import settings

log = logging.getLogger("trunk")
NAME = "callclerk"
_lock = asyncio.Lock()

TRANSPORTS = {"udp": api.SIPTransport.SIP_TRANSPORT_UDP, "tcp": api.SIPTransport.SIP_TRANSPORT_TCP,
              "tls": api.SIPTransport.SIP_TRANSPORT_TLS}


def wanted() -> dict:
    mode = settings.get("SIP_MODE", "asterisk-register")
    caller = settings.get("SIP_CALLER_ID") or settings.get("SIP_USERNAME") or "callclerk"
    if mode == "asterisk-register":
        return {"address": settings.get("ASTERISK_BRIDGE_ADDRESS", "asterisk:5062"), "transport": TRANSPORTS["udp"],
                "numbers": [caller], "auth_username": "", "auth_password": "", "from_host": ""}
    host, port = settings.get("SIP_HOST"), settings.get("SIP_PORT", "5060")
    return {"address": f"{host}:{port}", "transport": TRANSPORTS.get(settings.get("SIP_TRANSPORT", "udp").lower(),
                                                                       api.SIPTransport.SIP_TRANSPORT_AUTO),
            "numbers": [caller], "auth_username": settings.get("SIP_USERNAME", ""),
            "auth_password": settings.get("SIP_PASSWORD", ""), "from_host": settings.get("SIP_FROM_HOST", host)}


async def ensure_trunk(lk: api.LiveKitAPI) -> str:
    """Return the trunk id; create it when it is missing or when the SIP settings changed.

    LiveKit keeps trunks in Redis, which is not saved to disk, so a restart of Redis/LiveKit (or the whole PC)
    loses them. We therefore ask LiveKit every time (one local call) instead of trusting a remembered id.
    """
    async with _lock:
        res = await lk.sip.list_sip_outbound_trunk(api.ListSIPOutboundTrunkRequest())
        fixed = settings.get("SIP_OUTBOUND_TRUNK_ID")
        if fixed:
            if any(t.sip_trunk_id == fixed for t in res.items):
                return fixed
            raise RuntimeError("SIP_OUTBOUND_TRUNK_ID does not exist in LiveKit (was it lost on restart?)")
        w = wanted()
        if not w["address"] or w["address"].startswith(":"):
            raise RuntimeError("SIP_HOST is not set")
        found = ""
        for t in res.items:
            if t.name != NAME:
                continue
            same = (t.address == w["address"] and list(t.numbers) == w["numbers"]
                    and t.auth_username == w["auth_username"] and t.auth_password == w["auth_password"])
            if same and not found:
                found = t.sip_trunk_id
                continue
            await lk.sip.delete_sip_trunk(api.DeleteSIPTrunkRequest(sip_trunk_id=t.sip_trunk_id))
            log.info("old or duplicate callclerk trunk removed")
        if found:
            return found
        info = api.SIPOutboundTrunkInfo(name=NAME, **{k: v for k, v in w.items() if v != ""})
        t = await lk.sip.create_sip_outbound_trunk(api.CreateSIPOutboundTrunkRequest(trunk=info))
        log.info("SIP trunk created (%s mode)", settings.get("SIP_MODE", "asterisk-register"))
        return t.sip_trunk_id
