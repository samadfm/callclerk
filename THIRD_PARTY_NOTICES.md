# Third-party software

callclerk's own code is licensed under Apache-2.0 (see LICENSE). It runs alongside, but does not include or
link to, the following software. Each is pulled as a separate Docker image or Python package under its own licence.

| Component | Licence | How it is used |
|---|---|---|
| Asterisk (`andrius/asterisk` image) | GPL-2.0 | Separate, unmodified container, talks over SIP/RTP. Only our config templates are in this repo. |
| LiveKit server, LiveKit SIP, livekit-agents | Apache-2.0 | Separate containers / Python packages. |
| Redis | RSALv2 / SSPLv1 / AGPLv3 (7.4+) | Unmodified separate container, internal only. |
| n8n (optional) | Sustainable Use License | Optional separate container; we only ship workflow JSON files. You may not offer n8n itself as a paid hosted service. |
| Google Gemini API | Google API Terms | Your own API key; your use is subject to Google's terms (free tier data may be used to improve Google products). |
| FastAPI, Uvicorn, httpx, PyYAML, google-genai | MIT / BSD / Apache-2.0 | Python dependencies. |
