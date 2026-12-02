# Foreman

**The construction agent that never forgets a promise.** Kaya AI Hackathon, Track 01 (Amber General Intelligence).

> Work in progress. The full README (setup, MCP config, models, cost, results) lands in phase P9. See `TASKS.md` for current status and `docs/` for the plan.

## Quick start (development)

```bash
uv sync
cp .env.example .env   # add your xAI API key (XAI_API_KEY); only the model-backed steps need it
uv run pytest
uv run foreman-mcp     # starts the MCP server on stdio
```

## Use from Claude Desktop (MCP)

**Prerequisite:** `uv` must be installed (official installer from docs.astral.sh/uv, or `pip install uv`).

Add the block below to Claude Desktop's config file, replacing the path with where you cloned the repo, then fully restart Claude Desktop:

| OS | Config file |
|---|---|
| macOS | `~/Library/Application Support/Claude/claude_desktop_config.json` |
| Windows | `%APPDATA%\Claude\claude_desktop_config.json` |

On Windows, write the path with escaped backslashes (`"C:\\Users\\you\\KayaAI_Hackathon"`) or forward slashes.

```json
{
  "mcpServers": {
    "foreman": {
      "command": "uv",
      "args": ["--directory", "/ABSOLUTE/PATH/TO/KayaAI_Hackathon", "run", "foreman-mcp"]
    }
  }
}
```

If Claude Desktop can't find `uv`, put its full path in `"command"`: run `which uv` on macOS, or `where uv` on Windows.

**Backup client:** `npx @modelcontextprotocol/inspector uv --directory /ABSOLUTE/PATH/TO/KayaAI_Hackathon run foreman-mcp`

> Current build: **P1 skeleton**. All 12 tools work and return schema-valid JSON, but the data is placeholder (every response has `"dummy": true`).
