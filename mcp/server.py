"""callclerk MCP server (stdio): lets Claude Desktop, Claude Code or any MCP client place a call.

Config (environment, set in your MCP client config):
  CALLCLERK_URL    default http://localhost:8088
  CALLCLERK_TOKEN  your API token (console > Security). Never printed or returned.
"""
import os

import httpx

try:  # mcp >= 2
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

URL = os.getenv("CALLCLERK_URL", "http://localhost:8088").rstrip("/")
MODES = ("recruiter", "personal", "general")
mcp = _Server("callclerk")


def _headers() -> dict:
    tok = os.getenv("CALLCLERK_TOKEN", "")
    if len(tok) < 32:
        raise RuntimeError("CALLCLERK_TOKEN is not set in the MCP client config")
    return {"X-Call-Token": tok}


@mcp.tool()
def place_ai_call(phone: str, mode: str, task: str, target_name: str = "", confirmed: bool = False,
                  dry_run: bool = False, greeting: str = "", language: str = "",
                  allow_quiet_hours: bool = False) -> str:
    """Place a real outbound phone call made by an AI assistant on the owner's behalf.

    BEFORE calling with confirmed=true, show the user the number, name, mode and task and wait for a
    clear "yes". Never call on your own initiative and never twice for the same request.

    phone: number in local or international format. mode: "recruiter" (job pitch; put the job ad text or
    link in task), "personal" (friends/family, no career details) or "general" (appointments, enquiries).
    task: what to say or ask. target_name: optional name; the assistant first checks it is talking to them.
    greeting: optional exact words to open with (e.g. "Good morning"); empty = time-of-day greeting.
    language: optional language for the whole call (e.g. "Spanish"); empty = mirror the other person.
    allow_quiet_hours: true ONLY if the user explicitly OKs calling at night or very early for the callee;
    otherwise such a call is refused with a warning you should show the user.
    dry_run=true checks the whole setup without dialling.
    The result (summary, transcript) is emailed to the owner after the call.
    """
    if not confirmed and not dry_run:
        return "Not placed: ask the user to confirm the number, mode and task, then call again with confirmed=true."
    mode = (mode or "").strip().lower()
    if mode not in MODES:
        return f"Not placed: mode must be one of {', '.join(MODES)}."
    if not (task or "").strip():
        return "Not placed: task is empty."
    try:
        r = httpx.post(f"{URL}/dispatch", timeout=40, headers=_headers(),
                       json={"phone": phone, "mode": mode, "task": task.strip(), "target_name": target_name.strip(),
                             "source": "mcp", "dry_run": dry_run, "greeting": (greeting or "").strip(),
                             "language": (language or "").strip(), "allow_quiet_hours": bool(allow_quiet_hours)})
    except httpx.HTTPError as e:
        return f"Not placed: callclerk is not reachable ({type(e).__name__}). Is Docker running?"
    except RuntimeError as e:
        return f"Not placed: {e}"
    data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if r.status_code == 202 and data.get("status") == "queued":
        return (f"Call started to {data.get('phone')}. The summary arrives by email after the call. "
                f"Calls in the last 24 h: {data.get('calls_last_24h')}/{data.get('daily_limit')}.")
    if r.status_code == 202:
        return "Dry run: " + str(data.get("status")) + " " + str(data.get("checks"))
    return "Not placed: " + str(data.get("detail", f"HTTP {r.status_code}"))


if __name__ == "__main__":
    mcp.run()
