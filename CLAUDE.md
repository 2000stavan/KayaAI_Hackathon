# CLAUDE.md: Foreman (Kaya AI Hackathon, Track 01)

## What this project is
**Foreman**: a durable construction agent exposed as an **MCP server**. You give it a job in plain English; it plans, acts on a simulated project (Project Alpha) across simulated days, tracks **promises** pulled from messages (Promise Ledger), computes schedule consequences with **deterministic CPM** (Impact Graph), asks a human before anything irreversible, survives a real kill and restart without duplicate actions, and cites a source plus confidence for every output item.

**Round 1 deadline:** Sun 6 Dec 2026, so we submit by midday IST. Feature freeze Fri 4 Dec night. Saturday is deliverables only.

## Read before working
The full context is in `docs/`. Start with `docs/00-INDEX.md`. Key files:
- Requirements with IDs: `docs/03-REQUIREMENTS.md`
- Features, tiers, acceptance criteria: `docs/04-FEATURES.md`
- Architecture, durability, confidence, citations: `docs/05-ARCHITECTURE.md`
- **Shared JSON formats (the contract):** `docs/06-DATA-MODEL.md`
- Decisions, open questions, risks: `docs/10-RISKS-AND-DECISIONS.md`

## Hard rules
1. **Build only MUST/SHOULD/COULD features from `docs/04-FEATURES.md`.** Roadmap items (R-xx) are slide-only. Don't build them.
2. **Follow the shared formats in `docs/06-DATA-MODEL.md` exactly.** Changing a format needs a decision log entry and a team message.
3. **The model proposes, the code decides.** Tiers, dedupe, dates, CPM, citations, confidence, state and **follow-up timing** (D-18, `FOLLOW_UP_POLICY`) are code, never model output.
4. **T2 actions (send_email, issue_po, notify_external) always go through the approval gate.** The model may raise a tier, never lower it.
5. **Every side-effecting action uses an action key**; the mail service refuses duplicate keys.
6. **Every state change is committed in a SQLite transaction before moving on.** Resume loads the plan; it never regenerates it.
7. **Every output item has `sources[]` and `confidence`**; the citation checker blocks invalid sources.
8. **Never invent** vendors, products, model numbers, spec numbers or sources. Project Alpha data is synthetic and labelled so; unverified "real" facts must be checked or labelled synthetic.
9. **Never commit secrets.** `.env` is gitignored; only `.env.example` is committed.
10. No job-specific code paths. Generality comes from the planner plus the tool registry.
11. **MCP errors:** raise `ToolError` (from `mcp.server.mcpserver.exceptions`) for anything the caller can fix, such as a bad argument or unknown ID, so the message reaches them. Never return an invented object for an unknown ID.
12. **Always read files with `encoding="utf-8"`** (plus `newline=""` for CSV). Teammates run Windows, which defaults to cp1252.

## Status
All build phases are done and the code is ready to freeze; still open: unseen jobs by an outsider, deck, video, submission. See `TASKS.md` for the live checklist and progress log. Stack: Python + `uv`; model xAI Grok 4.7 (D-20), direct or through OpenRouter. Try it offline with `uv run foreman-demo`; `uv run pytest` runs everything with a fake model. Remaining open questions (division, deadline time, roles) are in `docs/10-RISKS-AND-DECISIONS.md` §2.
