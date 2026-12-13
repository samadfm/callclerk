# Connecting your phone line

## 1. Username + password line (default: `asterisk-register`)
For most home and small-business VoIP accounts: the provider gives you a server, username and password to put
in a softphone or desk phone. These providers usually reject calls from anything that has not *registered*,
which LiveKit SIP cannot do by itself. callclerk's Asterisk container registers for you and relays the calls.

Console > Phone line: server, port (usually 5060), username, password, Auth ID (only if your provider gives a
separate one). Caller ID is usually the username. Then Status should show *Phone line registration: Registered*.

Only one device can be registered on many lines. If calls to your own softphone stop, that is why: give
callclerk its own line/extension if your provider allows it.

## 2. SIP trunk (`direct-trunk`)
Twilio Elastic SIP, Telnyx, VoIP.ms and similar. Enter the trunk's termination host, username and password
(credential auth). Number format is usually `+E.164`. After changing to this mode run `docker compose up -d
--force-recreate sip` once, and forward UDP 10000-10040 to this computer if your provider needs to reach it.

## 3. Your own PBX (`existing-pbx`)
FreePBX, 3CX, etc. Create a SIP trunk or extension for callclerk on the PBX that accepts calls from this
computer's IP, then enter the PBX address and credentials. Let the PBX handle outbound routes and caller ID.

## Number format
`DIAL_FORMAT`: `e164` (+6421...), `national` (021..., other countries get `00` + number), or `digits` (6421...).
If calls fail with 404/484 or "number not found", try the other formats.
