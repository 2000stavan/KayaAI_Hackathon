# TASKS: Phase-wise Development Plan

> Source of truth for **what to build next**. Detailed specs live in `docs/` (feature IDs `F-xx`, requirement IDs `FR-xx`/`HR-xx`, scenarios `Sx`).
> **Status keys:** `[ ]` todo · `[~]` in progress · `[x]` done · `[-]` cut.
> **Roles:** A = runtime · B = agent · C = data and story (see `docs/09-DEVELOPMENT-PLAN.md`).
> **Stack (Q-04 resolved):** Python 3.11+ · `uv` · official MCP Python SDK (`mcp`) · SQLite (stdlib) · Anthropic SDK · `python-dateutil` · `jsonschema` · `pytest`.

## Phase overview

| Phase | Name | Day | Owner | Exit check |
|---|---|---|---|---|
| **P0** | Repo scaffold | Wed | A | `uv sync` works; package imports; tests run |
| **P1** | MCP skeleton (dummy JSON) | Wed | A (+B schemas) | All 12 MCP tools callable from MCP Inspector or Claude Desktop, returning schema-valid dummy JSON |
| **P2** | Project Alpha dataset and loader | Wed (freeze night) | C (+A loader) | Dataset loads into SQLite; every cross-reference resolves; tag `data-v1` |
| **P3** | Durable core | Thu | A | S7 kill test and S8 duplicate test pass |
| **P4** | Agent layer (model calls) | Thu–Fri | B | Job A gets a real goal and plan from the model, persisted and executed |
| **P5** | Promise Ledger and trust layer | Thu–Fri | B | Promise extracted with verified quote; paraphrase blocked; S12 blocked; confidence on every item |
| **P6** | Impact Graph (CPM) | Thu–Fri | C | Matches 3 hand-computed examples; slip range; ranking |
| **P7** | Integration and end to end | Fri | All | Job A end to end from Claude Desktop; scenarios S1, S5–S9, S11, S12 pass; **feature freeze** |
| **P8** | Generality | Fri | B + C | Job C runs; 5 unseen jobs graded |
| **P9** | Deliverables | Sat–Sun | All | README, cost table, deck, video, fresh-clone test, submitted |

**Never cut:** P1, P3, P5 (quote check, citations, confidence), P6, the core of P7, P9.
**Cut order if late:** F-20 specialist scene → S2/S3/S4 → timeline view → Job C → unseen jobs reduced to 3.

---

## P0: Repo scaffold (A · Wed)
- [x] P0.1 `pyproject.toml` (uv, Python ≥ 3.11) with dependencies: `mcp`, `anthropic`, `python-dateutil`, `jsonschema`; dev: `pytest`
- [x] P0.2 Package layout per `docs/05-ARCHITECTURE.md` §9: `foreman/{mcp_server, engine, store, world, promises, impact, trust, sim}`
- [x] P0.3 `.env.example` (`XAI_API_KEY` since D-20, `FOREMAN_MODEL`, `FOREMAN_PACE_SECONDS`, `FOREMAN_DB`); `.gitignore` covers `.env`, `*.db`, `.venv`
- [x] P0.4 `LICENSE` (MIT)
- [x] P0.5 `foreman/config.py`: reads env with defaults (no key required for the skeleton)
- [x] P0.6 Minimal `README.md` stub (full README in P9)
- [x] P0.7 `tests/` with one smoke test; `uv run pytest` passes

**Done when:** fresh `uv sync && uv run pytest` passes.

## P1: MCP skeleton with dummy JSON (A + B · Wed)
- [x] P1.1 JSON Schemas in `schemas/` for the shared formats in `docs/06-DATA-MODEL.md`: Source, Confidence, Flag, Job, Step, Action, Approval, Promise, Event, ImpactResult, Report, AuditEntry, ToolSpec
- [x] P1.2 `foreman/schemas.py`: loads schemas and validates (used by tests and, later, at runtime)
- [x] P1.3 `foreman/dummy.py`: realistic, **schema-valid** dummy payloads (Project Alpha IDs), all marked `"dummy": true` so nothing fake is mistaken for real
- [x] P1.4 `foreman/mcp_server.py`: stdio MCP server exposing all 12 tools from F-01: `submit_job, get_job_status, list_pending_approvals, decide_approval, get_report, get_promises, get_impact, get_audit_trail, cancel_job, advance_clock, inject_event, get_world_state`
- [x] P1.5 Tool registry constant (`foreman/tools.py`) = the **single tool list with tiers** (06 §15, D-17)
- [x] P1.6 Tests: every MCP tool's dummy output validates against its schema; tool registry tiers match the docs
- [x] P1.7 Run with MCP Inspector or an MCP client script; README snippet for the Claude Desktop config (verified 2 Dec: MCP client launched `uv --directory <fresh clone> run foreman-mcp`, 12 tools, calls OK)

**Done when:** an MCP client lists 12 tools and each returns schema-valid JSON.

## P2: Project Alpha dataset and loader (C + A · Wed, freeze tonight)
- [x] P2.1 `data/project_alpha/project.json` (sim start Mon 2027-01-11, milestones, PM contact)
- [x] P2.2 `activities.csv` (25) and `activity_links.csv` (~30): backbone from `docs/07-MOCK-DATA.md` §4
- [x] P2.3 `vendors.csv` (8, all "(fictional)") and `contacts.csv` (~14, `@example.com`, one out-of-office with delegate)
- [x] P2.4 `spec_index.csv` (6–8): **section numbers verified on wbdg.org**, or labelled synthetic
- [x] P2.5 `submittals.csv` (15; ~5 more than a week late; `SUB-26-05` critical; one late with plenty of float)
- [x] P2.6 `pos.csv` (6) and `po_lines.csv` (~15; fictional patterned model numbers); chiller PO for Job C; quote with 32-week lead time
- [x] P2.7 `mailbox_seed.jsonl` (~10 threads, messy on purpose) and `expected/promises.json`
- [x] P2.8 `expected/impact_examples.json`: 3 hand-computed CPM answers
- [x] P2.9 `docs/sources.md`: every external URL and its use
- [x] P2.10 `foreman/world/loader.py`: loads into SQLite plus a **cross-reference check** (fails loudly). **Every file read uses `encoding="utf-8"`** (plus `newline=""` for CSV): Windows defaults to cp1252 and breaks on `§` and `–`
- [x] P2.11 Freeze: tag `data-v1` (commit `a3c7215`)

**Done when:** loader passes with 0 broken references; tag pushed.

## P3: Durable core (A · Thu)
- [x] P3.1 `store/db.py`: SQLite connection, migrations for all tables in 06 §16, transaction helper
- [x] P3.2 `store/audit.py`: append-only audit writer (plain-English `summary` required)
- [x] P3.3 `world/mail_service.py`: own table, `send(action_key, payload)` with UNIQUE key (returns existing on repeat), `lookup(key)`, fault injection (`tool_faults`)
- [x] P3.4 `trust/tiers.py`: tier policy from the tool registry; `effective_tier = max(policy, model, confidence escalation)`
- [x] P3.5 Action keys: `sha256(job|step|type|recipient|round)[:16]`
- [x] P3.6 `engine/executor.py`: step state machine; `intended → send → confirmed` with commits; pace sleeps (`FOREMAN_PACE_SECONDS`)
- [x] P3.7 Approval gate: create approval for T2; `decide_approval` approve / reject / edit
- [x] P3.8 `sim/clock.py`: `advance_clock` day by day; `sim/events.py`: event intake with `event_id` dedupe
- [x] P3.9 `engine/resume.py`: reconcile `intended` actions; reset `running` → `ready`; keep waits; audit `resumed`
- [x] P3.10 Retry with backoff (3×) → `blocked` → retry next sim day (F-19)
- [x] P3.11 `sim/runner.py` CLI: `foreman-run scenario S7 --pace 3` + scorecard printer
- [x] P3.12 Tests: S7 kill variants 2 and 3 (kill via subprocess), S8 duplicate event, T2 never without approval, email requested as T1 forced to T2
- [x] P3.13 `foreman/policy.py`: `FOLLOW_UP_POLICY` table (D-18, `docs/05-ARCHITECTURE.md` §5a) plus a function that fills `wait.deadline_sim_date` and `wait.on_timeout` from it (working days; open-promise deadline shift). Tests: model-supplied timings are overwritten; 3rd chase is never created; escalation after round 2

**Done when:** a real Ctrl+C mid-send → restart → exactly 1 message; S8 passes.

## P4: Agent layer (B · Thu–Fri)
- [x] P4.1 `engine/llm.py`: provider-agnostic model wrapper (xAI Grok by default, D-20) with strict JSON-schema output, and **logging of model, tokens, latency and cost** to the audit log (F-22)
- [x] P4.2 `engine/intake.py`: instruction → `goal` (validated; open questions instead of guesses)
- [x] P4.3 `engine/planner.py`: goal → steps using **only registered tools**; validated; tier policy applied
- [x] P4.4 `engine/replanner.py`: plan + event → `PlanDiff`; may not touch `done` steps
- [x] P4.5 Wait steps: the planner sets only `wait.condition`; timings come from `FOLLOW_UP_POLICY` (P3.13, D-18). Planner validation calls the policy to fill `deadline_sim_date` and `on_timeout`; the planner prompt says timings are not its job
- [x] P4.6 `engine/report.py`: facts → report lines (sources and confidence per line)
- [x] P4.7 `unsupported` and `missing_input` handling
- [x] P4.8 Tests with a **fake LLM** (recorded responses) so tests don't spend credits

**Done when:** Job A's goal and plan come from the model, persist, and execute through P3.

## P5: Promise Ledger and trust layer (B · Thu–Fri)
- [x] P5.1 `promises/extract.py`: model → `PromiseCandidate[]`
- [x] P5.2 `promises/verify.py`: normalized word-for-word quote check (paraphrase fails)
- [x] P5.3 `promises/dates.py`: "by Friday", "early next week", "end of month", "in 2 weeks", "Jan 22" → exact or range; unparseable → null and `needs_human`
- [x] P5.4 Entity link (explicit ID → keyword match → flag)
- [x] P5.5 `promises/lifecycle.py`: open / kept / at_risk / broken / superseded / cancelled on tick and message; broken → follow-up step and impact run
- [x] P5.6 `trust/citations.py`: checker for all 9 source types (05 §7); blocks with `Flag citation_blocked`
- [x] P5.7 `trust/confidence.py`: product of factors (promise, impact, step), minimum for report lines; bands; `basis[]`
- [x] P5.8 Tests: date table, quote check, every citation type valid and invalid, S12 negative test, confidence maths

**Done when:** planted promises are extracted with verified quotes, and an invented citation is blocked.

## P6: Impact Graph (C · Thu–Fri)
- [x] P6.1 `impact/graph.py`: activities plus derived supply-chain nodes (SUB review → FAB → DEL → install)
- [x] P6.2 `impact/cpm.py`: forward and backward pass, working days, total float, critical path
- [x] P6.3 `impact/slip.py`: min / likely / max slip → three runs → milestone delay range plus driving chain
- [x] P6.4 `impact/rank.py`: rank at-risk items by likely milestone delay, then float used
- [x] P6.5 `ImpactResult` with `computation` source and confidence
- [x] P6.6 Tests against `expected/impact_examples.json`

**Done when:** all 3 hand examples match exactly.

## P7: Integration and end to end (All · Fri → FEATURE FREEZE)
- [x] P7.1 Replace dummy MCP handlers with real engine calls (keep the same output shapes)
- [x] P7.2 Promise → broken → impact → follow-up → report flow
- [x] P7.3 Scenario files S1, S5, S6, S7, S8, S9, S11, S12 (+ S2/S3/S4 if time)
- [x] P7.4 Scorecard passes for all must-have scenarios
- [x] P7.5 Timeline view (F-18): `get_audit_trail(until_day)` plus a static HTML or terminal render
- [x] P7.6 Job A end to end from Claude Desktop (live via `foreman-demo --live`, 3 Dec; a by-hand run in Claude Desktop is still worth doing for the video)
- [x] P7.7 One-command demo run (`uv run foreman-demo`)
- [~] P7.8 **Fresh-clone test** (Fri night) → tag `freeze`

## P8: Generality (B + C · Fri)
- [x] P8.1 Job C (chiller slip): runs with **no new code paths**
- [~] P8.2 5 unseen jobs (written by an outsider) run once, graded pass / partial / fail
- [ ] P8.3 (COULD) F-20 specialist disagreement: `lead_time_specialist` mock plus conflict flag (S10)

## P9: Deliverables (All · Sat–Sun)
- [x] P9.1 Measure cost and latency per Job A run and per step; models named
- [x] P9.2 README complete (outline in `docs/11-DELIVERABLES.md` §3)
- [ ] P9.3 Deck, 8–10 slides (outline in 11 §2), PDF export
- [ ] P9.4 Video under 5:00 from real runs (script in 11 §1); keep raw recordings
- [~] P9.5 Final fresh-clone test; repo public; MIT
- [ ] P9.6 Submission checklist (11 §4) → submit by **Sun midday IST** → tag `round1-submission`

---

## Progress log
| Date | Phase | Note |
|---|---|---|
| 2 Dec | Planning | Docs complete and consistent (commits `0c606d0`, `f1b7cb6`, `08fdefe`) |
| 2 Dec | P0 done | uv project, package layout, MIT, `.env.example`, `.gitignore`, README stub. Stack: Python 3.13 + uv, `mcp` 2.3 (v2 API: `MCPServer`, not `FastMCP`) |
| 2 Dec | P1 nearly done | 12 MCP tools return schema-valid dummy JSON (`"dummy": true`); all shared formats in `schemas/foreman.schema.json` (one file, one `$def` per format); 23 tests pass, including launching the real stdio server. **Left:** P1.7 check by hand in Claude Desktop or MCP Inspector |
| 2 Dec | P3.4 started | Tier policy (`effective_tier`) is in `foreman/tools.py` with tests; the approval gate itself is still P3.7 |
| 2 Dec | Review fixes | Teammate's P1 review: `ToolError` for caller errors, unknown job IDs are errors (no invented jobs), UTF-8 reads, Windows setup in README. 34 tests pass |
| 2 Dec | D-18 | Follow-up and escalation timing moved to code policy; added P3.13, updated P4.5 and docs 03, 04, 05 §5a, 06, 10 |
| 2 Dec | P2 built | Project Alpha dataset (25 activities, 15 submittals, 6 POs, 16 emails, 13 UFGS refs verified on wbdg.org) plus `expected/` answers checked by a separate script; `uv run foreman-load` validates every cross-reference and loads SQLite. 51 tests pass. **Left:** P2.11 tag `data-v1` on commit; details in `docs/07-MOCK-DATA.md` §8 |
| 2 Dec | P3 built | Durable core: SQLite store with explicit transactions, audit log, mail service keyed by action key, approval gate (T2 always; low-confidence T1 escalated), reversible writes with old values, D-18 follow-up policy (`foreman/policy.py`), retries (D-19), event intake with dedupe, simulated days, `resume()`, and `uv run foreman-run`. Scenarios S1, S1-escalate (new: round 2 then escalate), S6, S7, S8 use **scripted plans** until the P4 planner exists. S1's reply moved to day 2 so it lands before the 3-working-day deadline. Kill tests: hard exit at both crash points (`FOREMAN_CRASH_AT`, test only) and a real external SIGKILL mid-send. 74 tests pass |
| 2 Dec | P6 built | Impact Graph in `foreman/impact/` (graph from the DB, forward and backward passes, float to target and to forecast, slip min/likely/max, driving chain, ranking, stored results). Written separately from the scratch script and matches all 3 expected examples exactly. `compute_impact` is now a real T0 tool. `milestone_delay_days` means days past the milestone's TARGET; `on_critical_path` means it drives the current forecast. Impact confidence lives in `foreman/trust/confidence.py` (P5.7 started). 85 tests pass |
| 2 Dec | P5 built (except live model) | Promise Ledger in `foreman/promises/` (date rules, word-for-word quote check, entity linking, parties, supersede, lifecycle open/at_risk/broken/kept) and `foreman/trust/citations.py` (all 9 source types; blocks and flags). Matches all 10 planted promises and their statuses at sim start; the planted paraphrase is rejected; the no-date promise scores 0.32 and needs a person. Wired into the engine: new inbound emails are scanned, promises are re-evaluated daily, `list_promises` is a T0 tool, and D-18's promise rules work (open promise moves the wait deadline; a promise that breaks after the wait started times it out). **P5.1 left:** the model-backed extractor; until P4, `RecordedExtractor` replays `data/project_alpha/recorded/promise_extractions.json`, a HAND-WRITTEN stand-in for model output (labelled as such). Scenarios opt in with `"promise_extractor": "recorded"`. 121 tests pass |
| 2 Dec | P4 built (not yet run live) | **D-20: provider is xAI Grok** (`grok-4.7`, reasoning effort low) via the `openai` SDK's Responses API with strict JSON schemas; prices from docs.grok.com logged per call. `engine/llm.py` (call, validate, retry once, log tokens, latency and cost; never logs the key), `engine/context.py` (project snapshot of real IDs), `engine/agent.py` (intake, planner, replanner; every model step is checked: registered tools only, earlier dependencies only, every ID must exist; one retry with the errors, then refuse), `engine/report.py` (facts with sources and confidence; the model may only reword facts by ID; citation check last), `promises/extract.py` ModelExtractor (P5.1 done). `apply_plan_diff` in the engine. `uv run foreman-llm-check` does one live call. **Left:** a live run with a real key; P4.4 automatic replan triggers on events are wired in P7. 141 tests pass (all with a fake model) |
| 2 Dec | Verification P0-P6 | Fresh clone of `main` (`0b0d236`): `uv sync --locked` OK, 141 tests pass, dataset check OK, scenarios S1, S1-escalate, S6, S7, S8 PASS, MCP server started the Claude Desktop way answers all 12 tools. **Not verified:** a live Grok call (no `.env` / `XAI_API_KEY` yet) |
| 2 Dec | P7 built | MCP server on the real engine (same 12 tools and shapes; one call at a time under a lock because the SDK uses worker threads; restart-safe). Broken promise -> impact recorded and, for a RUNNING job that no longer watches it, a chase added (finished jobs report it instead). Incomplete documents -> `missing_input` plus a request for exactly what's missing. A complete document updates the submittal log (old values kept) and keeps the promise. Report adds price/schedule changes and clear escalation wording. Automatic replan hook on schedule/PO changes when the model is configured (P4.4). New scenarios S2, S3, S4, S5, S9, S11 and the Job A demo DEMO-A (5 late submittals, 7 emails, 2 escalations); S12 stays a unit test. `uv run foreman-demo` (offline) and `uv run foreman-timeline`. Clean copy of the committable files: lock-file install, 149 tests and the demo pass. **Left:** P7.6 plain-English Job A from Claude Desktop needs the Grok key; P7.8 fresh clone from GitHub after this is pushed, then tag `freeze` |
| 3 Dec | **Live Grok verified** | `foreman-llm-check`: 1 call, 1,761 in / 287 out tokens, 2.9 s, $0.0035; usage fields and JSON-schema output work. `foreman-demo --live`: Grok planned Job A from the plain-English instruction (the same 5 late submittals, chase + wait each, impact ranking, report) and the outcome matched the scripted run: 7 emails, 2 escalations, 0 duplicates, 0 unapproved sends. Whole live Job A run: 21 calls, about **$0.13**, 0 failures (plan call 37 s, intake 16 s, each email scan about 3 s). Live promise extraction on the seed mailbox after prompt tuning: **9/10 exact**, 0/4 must-not-extract picked up, 0 quotes rejected; the miss is our own promise with no ID (left unlinked, low confidence, goes to a person). Prompt tuning: conditional promises count; the extractor sees the sender company's real items; intake asks at most 2 blocking questions and lists only missing capabilities the job needs (re-run: 0 questions, 0 bogus capabilities, $0.047 for intake + plan). Runner now supports `promise_extractor: model` |
| 3 Dec | P8 (generality) | **Job C ran live on Grok with no job-specific code** (`scenarios/live/JOB-C.json`): read mail, PO, promises and schedule, computed the impact, notified the PM, site superintendent, MEP coordinator and Juniper Mechanical (after approval), report shows MS-HALL1-RFS 1 working day past target, matching EX-2; $0.06 for intake + plan. Found and fixed: planner double-counted an already-recorded slip (new rule). New: snapshot lists people and activities; planner rejects any email address not in the contacts; impact notices written by code (D-21); entity-aware email text; report shows answers from read steps (cited), draft text, a capped schedule-risk list, and leads with the direct answer. **Unseen jobs:** `uv run foreman-unseen scenarios/unseen/jobs.json` plus `scenarios/unseen/BRIEF.md` and `jobs.template.json` for the outside writer. A team-written PRACTICE set (P1 to P4, clearly labelled, not unseen) was run live twice (about $0.25 each); results in `scenarios/unseen/practice_results.md`. **Left:** someone outside the team writes the 5 real unseen jobs, we run them once and grade them. F-20 specialist scene not started (first item on the cut list). 155 tests pass |
| 3 Dec | P9 started | **Measured** (fresh live Job A, after prompt tuning): 21 calls, 55,059 in / 10,394 out tokens (7,644 reasoning), **$0.125**, 93 s wall; intake 8.8 s / $0.023, planning 27.2 s / $0.040, promise extraction 2.9 s avg (6.6 s max) / ~$0.0033 per email; 0 failures. Offline demo under 1 s. **README rewritten in full** (what it does, quick start, every command, Claude Desktop setup, MCP tool reference, trust guarantees with honesty note, architecture, models/cost/speed table, results, data, limitations, roadmap); every command and file link checked on a clean copy with no key. `docs/11-DELIVERABLES.md` section 0 now has the recording plan with real commands and numbers, and the 9-slide content. **Left:** deck, video (team records it), unseen-job results in the README, final fresh clone, submit |
| 3 Dec | Review fixes | **Promises now drive schedule risk.** New `expected_slip` (`foreman/impact/slip.py`): for each item still waiting to arrive, the slip versus what the schedule assumes comes from the latest live promise's date window (never before today), or "not here today" when the promise broke or there is none. Used by the report's risk lines, the broken-promise handler and `get_impact` (default when no `slip_days`). Report lines now say how far each milestone **moves because of that item** and how far past target it lands ("it was already N behind" when other work made it late), so items with plenty of float no longer inherit someone else's delay. Demo headline: Kestrel's "early next week" → switchgear 6-7 days later than planned → MS-ENERGIZE 3-4 past target, MS-HALL1-RFS 4-5. Graph: a submittal received during the simulation starts review the day it arrived (was: the data date). Windows: the real-kill test now polls read-only once the runner has created the database and kills with `proc.kill()` (no SIGKILL on Windows). 156 tests pass |
| 3 Dec | Hardening | **D-22: repeated date slips.** `date_slips()` in the ledger counts how often a vendor pushed its date for the same item back; after `MAX_DATE_SLIPS` = 2 a new date no longer moves the wait deadline (closes the "new date just before each deadline" loophole) and the report adds a cited `needs_human` line with the date history. Docs 05 §5a, 06 §12 (`float_before_days` and expected slip defined), 10 (D-22). `--fresh` on a database another process holds open (Windows) now gives a clear error instead of a traceback, in `foreman-run` and `foreman-demo`. Checked: every MCP tool rejects unknown IDs; a fresh clone runs on Windows |
| 3 Dec | F-20 built (1.2 conductor) | **Specialists** in `foreman/specialists.py`: `lead_time_specialist` and `spec_check_specialist` (mocks on labelled synthetic reference data in `data/project_alpha/specialists/`). The engine checks every answer before using it: output schema, P10 <= P50 <= P90, citations (new `document` source type: file must be inside the data folder, quotes word for word), then a code cross-check against the records. Kestrel's 32-week quote vs the specialist's 36-56 weeks → `conflict`, both sides cited, a person decides; quote's "bracing to be confirmed" → open item. Every call logged as `specialist_called`. Planner prompt says when to use them. New scenario **S10** (conductor). **Bug fixed:** `expected_slip` measured a PO with no promised date against the data date, so every undelivered PO looked late from day 1; it now uses the forward-pass early start (PO-118 has 2 days of float, not "1 day late"). D-23 logged. 166 tests pass |
| 3 Dec | S10 live + fixes | Teammate ran `scenarios/live/S10-LIVE.json` on Grok: PASS. With no script, Grok called `spec_check_specialist` and `lead_time_specialist` on PO-118 by itself; the report showed the 32 vs 36-56 weeks conflict and the open bracing item; 0 emails sent. Fixed what it showed: a search that finds nothing ("no matching emails") was dropped by the citation check because it had nothing to cite; it now cites the records it searched for. The scorecard now prints model calls, tokens and cost when a run used the model. 167 tests pass |
| 3 Dec | Polish | "Next Tuesday" said on a Monday was stored as an exact date a week away; people mean either tomorrow or a week tomorrow, so it is now a soft range covering both (lower confidence, wait runs to the later date). Said later in the week it is still exact. Spec-compliance specialist now has checklists for every PO (UPS, chillers, computer room units added); it catches that nothing on PO-121 shows N+1 UPS redundancy. Each spec flag now cites its own checklist row. Timeline labels specialist calls. 171 tests pass |
| 3 Dec | Live check + fixes | Teammate's live S10 re-run at `7dba892`: PASS; cost line matches the per-call audit totals (18 calls, 50,239 in / 11,295 out, $0.1302); "nothing found" lines now appear, cited, with 0 `citation_blocked`. Fixed what it showed: **building a report stored new impact rows every time**, so calling `get_report` twice gave new IMP ids and grew the table; `record()` is now idempotent (an identical result reuses its ID and writes nothing; changed evidence still gets a new ID, so history is kept). Scorecard and report cost now show cached input tokens. 172 tests pass |
| 3 Dec | Specialist fixes | Lead-time specialist matched equipment by substring and ignored voltage, so "15 kV switchgear" would get the 480 V reference and "ups" matched inside "startups"; it now matches whole words and refuses a voltage mismatch (says it can't answer instead). New `get_world_state("specialists")` MCP view: each specialist's inputs, outputs, checks and (synthetic) reference file, so Amber / a judge can see what the conductor can hand off. 173 tests pass |
| 3 Dec | Dashboard + real email | **`uv run foreman-dashboard`**: live, read-only PM page (needs you, ranked schedule risk, plan with step statuses, promises with quotes, specialist calls and flags, mail, latest activity); never resumes the engine, so it is safe beside Claude Desktop; reloads when the audit log changes (and not from its own reads). **Real email (D-24)**, optional: approved sends also go out through a `real_outbox` row committed with the send, ONLY to `FOREMAN_REAL_EMAIL_TO`, with a Message-ID from the action key; replies that answer our Message-IDs are read over IMAP (`advance_clock` or `foreman-mail poll`) and enter as the vendor's email. Tested with fake SMTP/IMAP (only the test inbox, once, SMTP down → retried, strangers ignored, polling twice → once). **Needs a test Gmail + app password in `.env` to try for real.** Fresh clone of `2fb31f1` passed everything; MCP stdio check of specialists passed. |
| 3 Dec | Real email verified + guard | **Real round trip done with a test Gmail:** approved chase MSG-9001 arrived in the inbox; a reply typed on the phone ("…drawings will be with you by Friday") was read back over IMAP as Kestrel's email (quoted text stripped), met the wait, and the job finished. **Mistake found and fixed:** with mail settings in `.env`, the test suite and scenario runs also sent their approved emails for real (to the test inbox only). Real email now needs the process to opt in: only the MCP server and `foreman-mail` call `activate()`; `tests/conftest.py` blanks the settings for the whole suite and its subprocesses; scenario runs and the demo checked to queue 0 real emails. Wait audit text now names the vendor and item ("a reply from VEN-07 about SUB-26-05"). 184 tests pass in ~10 s |
| 3 Dec | Live rehearsal fixes | Live run over MCP stdio with Grok + real email: Grok planned "chase the late switchgear drawings" by itself (7 steps), the approved chase arrived in the test inbox, the phone reply was read back. It found three bugs, now fixed: **(1)** every fresh database reuses MSG-9001, so a reply to an *earlier run's* email was taken as a reply to this one; replies now must match the action key in the Message-ID too. **(2)** When the model call failed (xAI 403: team out of credit), the exception escaped mid-poll: the reply was stored but never read for promises, nothing was reported, and `advance_clock` swallowed it silently. Now a model failure is audited (`promise_extraction_failed`), the report says "Reply MSG-… couldn't be read for promises; read it yourself", and each day's processing retries unscanned emails. **(3)** `advance_clock` now counts events from the inbox poll and returns what the mail check did (`real_mail`: new replies, or the error). 186 tests, all scenarios pass |
| 3 Dec | Restart badge + OpenRouter | **Dashboard restart badge:** after Foreman is stopped and started during a job, a green "Restarted" banner shows what `resume()` recovered (already sent: marked done, not sent again; interrupted before sending: sent once with the same key), that the plan was loaded not regenerated, and a recount from the records that every external action went out exactly once (red if not). Checked with a real `kill -9` of S7 mid-send, and tested at both crash points. Fixed `foreman-demo`, which reopened the database to print its report and so logged a restart that never happened. **OpenRouter:** the same `grok-4.7` through OpenRouter (`openai_compatible`), live Job A $0.13; tests can never use a real key. **Video tip:** crash on the simulated mailbox (`FOREMAN_PACE_SECONDS=3 uv run foreman-run scenarios/S7.json --fresh`, Ctrl+C mid-send, rerun without `--fresh`, dashboard `--db` on that file), not real email (at-least-once). 189 tests pass |
| 3 Dec | Rehearsal fixes (OpenRouter live) | Live rehearsal over MCP: Grok via OpenRouter planned "chase the late switchgear drawings" (10 steps), the approved chase went out for real to the test inbox. **Found and fixed:** (1) `late_by_days_min` meant *more than* N, so asking for 10 missed SUB-26-05 (exactly 10 late); now *at least* N (no scenario data sits on the boundary, all unchanged), plus a `submittal_id` filter; re-planned live, Grok now confirms SUB-26-05 directly ($0.064). (2) The chase email now quotes the vendor's own latest broken promise word for word with its date, cited (promise + email quote); none on record, no claim. (3) D-25: `get_world_state` returns a confidence (1.0 for copied records, weakest promise for the promises view). Clean clone with no `.env`: 191 tests, scenarios and demo pass |
| 4 Dec | Final check | Fresh clone from GitHub (`f9c1387`), no `.env`, installed from the lock file: 191 tests, all 13 scenarios, every command, the MCP server over stdio (12 tools, clear errors for a missing key and unknown IDs, what-if: a 10-day SUB-26-05 slip moves MS-ENERGIZE +7 and MS-HALL1-RFS +8 working days), no tracked secrets, all doc links resolve. **Fixed:** a missing key or file gave a Python traceback in `foreman-demo --live`, `foreman-run` and `foreman-unseen`; now a one-line error. `foreman-unseen` without a model would have recorded every job as "refused"; it now stops before running any. `foreman-timeline` printed other entries for an unknown job; now an error. Stale counts in CLAUDE.md and docs/11. 192 tests pass |
