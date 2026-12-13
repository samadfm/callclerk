# callclerk MCP server

Lets an AI assistant (Claude Desktop, Claude Code, any MCP client) place calls through your callclerk.
It always asks you to confirm before dialling, and the same safety rules (countries, daily limit, hours,
do-not-call list) apply.

## Install

Linux / macOS:
```sh
cd mcp && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```
Windows (PowerShell):
```powershell
cd mcp; py -m venv .venv; .venv\Scripts\pip install -r requirements.txt
```

## Connect

Claude Desktop: Settings > Developer > Edit Config, and add the block from
`claude_desktop_config.example.json` (fix the two paths; on Windows use `.venv\\Scripts\\python.exe`).
Paste your API token from the console's Security tab. Restart Claude Desktop.

Claude Code:
```sh
claude mcp add callclerk --env CALLCLERK_TOKEN=YOUR_TOKEN -- /path/to/mcp/.venv/bin/python /path/to/mcp/server.py
```

Then just ask: "Call 021 123 4567 and book a haircut for Friday afternoon."

The token is a password: keep it out of shared files and screenshots.
