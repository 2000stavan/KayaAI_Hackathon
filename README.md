# Foreman

**The construction agent that never forgets a promise.** Kaya AI Hackathon, Track 01 (Amber General Intelligence).

> Work in progress. The full README (setup, MCP config, models, cost, results) lands in phase P9. See `TASKS.md` for current status and `docs/` for the plan.

## Quick start (development)

```bash
uv sync
cp .env.example .env   # add your Anthropic API key (not needed for the skeleton)
uv run pytest
uv run foreman-mcp     # starts the MCP server on stdio
```

## Use from Claude Desktop (MCP)

Add this to Claude Desktop's config file (`~/Library/Application Support/Claude/claude_desktop_config.json` on macOS), replacing the path with where you cloned the repo, then restart Claude Desktop:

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

If Claude Desktop can't find `uv`, use its full path (run `which uv`).

**Backup client:** `npx @modelcontextprotocol/inspector uv --directory /ABSOLUTE/PATH/TO/KayaAI_Hackathon run foreman-mcp`

> Current build: **P1 skeleton**. All 12 tools work and return schema-valid JSON, but the data is placeholder (every response has `"dummy": true`).
