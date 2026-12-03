# 04: Feature Specifications

Each feature has: **tier**, **owner role** (A = runtime, B = agent, C = data and story, see [09-DEVELOPMENT-PLAN.md](09-DEVELOPMENT-PLAN.md)), **requirements covered**, **behaviour**, **acceptance criteria** and **out of scope**.

**Tiers:** `MUST` (Round 1 fails without it) · `SHOULD` · `COULD` · `ROADMAP` (slide only).

## Feature summary

| ID | Feature | Tier | Owner | Day |
|---|---|---|---|---|
| F-01 | MCP server interface | MUST | A | Wed (skeleton) → Fri |
| F-02 | Job intake (plain English → structured goal) | MUST | B | Thu |
| F-03 | Planner and executor loop (with replanning) | MUST | B | Thu–Fri |
| F-04 | Durable state and restart or resume | MUST | A | Thu |
| F-05 | Action keys and no-duplicate mail boundary | MUST | A | Thu |
| F-06 | Approval gate (action tiers) | MUST | A | Thu |
| F-07 | Simulated world (Project Alpha) | MUST | C | Wed |
| F-08 | Simulated clock, scenario runner, event injection | MUST | A | Thu |
| F-09 | Promise Ledger | MUST | B | Thu–Fri |
| F-10 | Impact Graph (CPM) | MUST | C | Thu–Fri |
| F-11 | Citation and source checker | MUST | B | Thu |
| F-12 | Confidence model | MUST | B (+C for impact) | Thu–Fri |
| F-13 | Audit log | MUST | A | Thu |
| F-14 | Report generation | MUST | B | Fri |
| F-15 | Pace setting (for the real kill on camera) | MUST | A | Thu |
| F-19 | Tool-failure recovery | MUST | A | Thu |
| F-21 | One-command setup and run | MUST | A | Fri |
| F-22 | Cost and latency measurement | MUST | B | Fri–Sat |
| F-16 | Second job type: chiller slip (Job C) | SHOULD | B | Fri |
| F-17 | Unseen-job evaluation | SHOULD | C | Fri |
| F-18 | Timeline view ("what Foreman knew on day N") | SHOULD | A | Fri |
| F-20 | Specialist disagreement scene (1.2) | COULD | B | **Built 3 Dec** (S10) |
| R-01…R-07 | Roadmap items | ROADMAP | n/a | slide only |

---

## F-01: MCP server interface
- **Tier:** MUST · **Owner:** A · **Covers:** HR-01, HR-02, FR-01, FR-42, FR-52
- **Behaviour:** Foreman runs as an MCP server (stdio transport, so Claude Desktop can launch it locally). It exposes the tools below; every tool returns JSON matching [06-DATA-MODEL.md](06-DATA-MODEL.md).

| Tool | Input | Returns |
|---|---|---|
| `submit_job` | `instruction` (text), `project_id` | `job_id`, structured goal, initial plan |
| `get_job_status` | `job_id` | job, steps with status, waits, pending approvals |
| `list_pending_approvals` | `job_id?` | list of approval requests |
| `decide_approval` | `approval_id`, `decision` (approve/reject/edit), `edited_payload?`, `note?` | updated approval and action |
| `get_report` | `job_id` | report (lines with sources and confidence) |
| `get_promises` | `job_id?`, `status?` | promises |
| `get_impact` | `entity_id` or `promise_id` | impact result |
| `get_audit_trail` | `job_id`, `since_day?`, `until_day?` | audit entries |
| `cancel_job` | `job_id` | job |
| `advance_clock` | `days` or `to_date` | new sim date plus summary of what was processed |
| `inject_event` | event JSON (e.g. an inbound email) | event ID plus processing result |
| `get_world_state` | `what` (submittals/schedule/mailbox/pos) | read-only view of the simulated world |

- **Acceptance:** Claude Desktop lists all tools; `submit_job` → `advance_clock` → `get_report` works end to end from Claude Desktop; MCP Inspector works as a backup.
- **Day-1 milestone:** skeleton with all tools returning dummy JSON in the agreed shapes.
- **Out of scope:** HTTP or SSE transport, auth.

## F-02: Job intake
- **Tier:** MUST · **Owner:** B · **Covers:** FR-02, T1-04
- **Behaviour:** the model reads the instruction plus a short project summary (available tools, entity types, today's sim date) and returns a structured `goal`: objective, constraints (deadlines, budget), success criteria, assumptions, open questions. If a critical input is missing (e.g. "within budget" with no number), the open question goes to the human rather than being guessed.
- **Acceptance:** Job A, Job C and 5 unseen jobs each produce a valid `goal` JSON; ambiguous jobs produce open questions.
- **Out of scope:** multi-turn clarification chat (one round of open questions only).

## F-03: Planner and executor loop
- **Tier:** MUST · **Owner:** B (+A for persistence) · **Covers:** FR-03…FR-06, FR-08, T1-04, T1-06, T1-08, T1-09
- **Behaviour:**
  1. **Plan:** the model produces steps from the goal, using only tools in the registry. Each step: `type` (query / act / wait / analyze / report), tool, inputs, `depends_on`, tier (proposed; the code applies policy).
  2. **Execute:** the executor runs ready steps in order. Read steps run automatically, T1 runs and is logged, T2 goes to the approval gate.
  3. **Wait:** the planner chooses the wait condition (`reply_from` X about Y, `document_received`, or `days_elapsed` N). The deadline and what happens on timeout come from the **code follow-up policy** (D-18, [05 §5a](05-ARCHITECTURE.md)): chase round 2 after 3 working days, escalate to a person after round 2. The model never sets timings.
  4. **Replan:** on a relevant event (new message, schedule change, broken promise, failed step), the model gets the current plan plus the event and returns a **plan diff** (add, cancel or modify steps) with a reason. Finished steps are never undone.
  5. **Missing inputs:** a step can end `missing_input` → the planner adds a step requesting exactly what's missing, or flags it to a human.
  6. **Unknown capability:** if no tool fits, the step ends `unsupported` and the report says so.
- **Acceptance:** Job A completes across scenarios S1–S9; replans appear in the audit log with reasons; no job-specific branches in the code (code review check).
- **Out of scope:** parallel execution threads (sequential is fine), long-term learning.

## F-04: Durable state and restart or resume
- **Tier:** MUST · **Owner:** A · **Covers:** T1-03, FR-30, FR-31, FR-33
- **Behaviour:** SQLite database. Every state change (step status, action status, promise status, clock) is committed in a transaction **before** moving on. On process start: load all jobs with status `active`, reconcile actions stuck in `intended` (ask the mail service by action key), reset steps stuck in `running` to `ready`, then continue. **The plan is loaded, not regenerated.**
- **Acceptance:** a real Ctrl+C during any step (with pacing on), then restart → the job continues from the same step; the audit log shows a `resumed` entry; zero duplicate actions; waits keep their original deadlines.
- **Out of scope:** rebuilding state by replaying the event log (deliberately rejected, see D-03), multi-process concurrency.

## F-05: Action keys and no-duplicate mail boundary
- **Tier:** MUST · **Owner:** A · **Covers:** T1-05, FR-32, FR-33, FR-36
- **Behaviour:** the action key is a deterministic hash of `job_id + step_id + action_type + recipient + round` (round = chase number, so an intentional 2nd chase is a different key). Sequence: record action `intended` (commit) → call the mail service with the key → the mail service stores the message keyed by `action_key` (UNIQUE) and returns the existing message if the key repeats → record `confirmed` (commit). The mail service lives behind its own module and table, so sending and recording are two separate steps (keeps the restart test honest).
- **Acceptance:** kill between `intended` and `confirmed` → restart → exactly one message in the mailbox for that key. Duplicate inbound event IDs are processed once.
- **README honesty note:** *"Duplicates are blocked by action keys at the mail boundary. A real email provider would need a transactional outbox and a send that's safe to repeat (roadmap)."*

## F-06: Approval gate
- **Tier:** MUST · **Owner:** A · **Covers:** T1-01, HR-05, FR-40…FR-44
- **Tier policy (in code):**

| Tier | Examples | Behaviour |
|---|---|---|
| T0 Read | search mailbox, read log, read schedule, run CPM | auto |
| T1 Reversible write | update submittal log cell (old value kept), add internal note, create draft | auto, logged; escalate if confidence < 0.5 |
| T2 Irreversible | send external email, issue PO, notify owner or client | **always** approval |

- **Behaviour:** a T2 action creates an `approval` with the draft (full email text), the reason, sources and confidence; the step waits. `decide_approval`: approve → execute; reject → step `cancelled`, planner informed; edit → execute the edited payload (edit logged).
- **Acceptance:** 0 T2 actions without approval across all scenarios; the model asking for T1 on an email is overridden to T2 (test).

## F-07: Simulated world (Project Alpha)
- **Tier:** MUST · **Owner:** C · **Covers:** HR-09, HR-10, T1-11
- **Behaviour:** a fictional data center project with a mailbox, submittal log, schedule, POs, vendors and spec references, loaded into the database from files in `data/project_alpha/`. Full spec in [07-MOCK-DATA.md](07-MOCK-DATA.md).
- **Acceptance:** dataset frozen **Wed night**; loader validates every cross-reference (each submittal's activity exists, each PO's vendor exists).

## F-08: Simulated clock, scenario runner, event injection
- **Tier:** MUST · **Owner:** A · **Covers:** FR-50…FR-53
- **Behaviour:** `sim_clock` table holds today's date. `advance_clock(n)` steps day by day; on each day: deliver scheduled scenario events → run the promise and wait checks → run the executor until idle. A scenario is a JSON file of `{day, event}` entries. The runner CLI: `run scenario S7 --pace 3`. `inject_event` adds an event immediately.
- **Acceptance:** each scenario S1–S10 runs headless and prints the scorecard.

## F-09: Promise Ledger
- **Tier:** MUST · **Owner:** B · **Covers:** FR-10…FR-16, HR-06
- **Pipeline per inbound message:**
  1. The model extracts candidate promises (structured JSON with `quote`, promisor, promisee, deliverable, `due_text`, linked entity guess).
  2. **Quote check (code):** normalized substring match against the message body → fail = discard and audit `promise_rejected`.
  3. **Date parse (code):** `due_text` relative to the message date → exact date, or range with `soft=true` ("early next week" → Mon–Wed; "end of month" → last 3 working days). Unparseable → `due=null`, `needs_human=true`.
  4. **Entity link check (code):** the linked submittal or PO ID must exist; otherwise match by vendor plus deliverable keywords; no match → flag.
  5. **Supersede:** a newer promise for the same promisor and entity supersedes the older one.
  6. **Confidence** from checks (see F-12).
- **Lifecycle (on each tick and message):** `open` → `kept` (fulfilling message or document arrives) / `at_risk` (due within 1 day, no sign of progress) / `broken` (due passed) / `superseded` / `cancelled`.
- **Broken →** a follow-up step (T2 email, needs approval) plus an Impact Graph run for the linked entity.
- **Acceptance:** in scenarios, 100% of planted promises extracted with valid quotes; 0 invented quotes; broken promises detected the same sim day.

## F-10: Impact Graph (CPM)
- **Tier:** MUST · **Owner:** C · **Covers:** FR-20…FR-25, "forecasting with ranges"
- **Graph:** nodes = schedule activities and milestones, plus derived nodes per submittal: `SUB review` → `fabrication (lead time from PO)` → `delivery` → install activity. Edges are finish-to-start with lag.
- **Calculation:** standard CPM forward and backward pass → ES/EF/LS/LF and total float, in working days (Mon–Fri; holidays ignored, documented).
- **Slip analysis:** input a slip for a node as `min/likely/max` days (from the promise's date range or lead-time range) → three CPM runs → milestone delay `min/likely/max` → the chain of nodes along the driving path.
- **Ranking:** at-risk items ordered by likely milestone delay, then by float consumed.
- **Acceptance:** hand-checked against 3 worked examples in the dataset (C prepares expected answers on Wed or Thu); every chain node ID exists.
- **Out of scope:** resource levelling, calendars, start-to-start or finish-to-finish links, Monte Carlo.

## F-11: Citation and source checker
- **Tier:** MUST · **Owner:** B · **Covers:** HR-03, HR-06
- **Behaviour:** runs on **every** output item before it's returned or stored as fact. Each `source` is checked by type: `email` → message ID exists (and quote is a substring if given); `file_row` → file plus row ID exists; `activity` → activity ID exists; `promise` → promise ID exists; `po` → PO ID exists; `spec` → spec reference exists in the spec index. Any failure → item removed from output, added to `flags[]` with reason, audit `citation_blocked`.
- **Acceptance:** a test that injects a fake model output with an invented message ID → blocked. Shown briefly in the video.

## F-12: Confidence model
- **Tier:** MUST · **Owner:** B (+C) · **Covers:** HR-04, HR-05
- **Principle:** confidence comes from **checks the code ran**, not from the model rating itself. Full formulas in [05-ARCHITECTURE.md §6](05-ARCHITECTURE.md).
- **Thresholds:** ≥ 0.80 `high` (act) · 0.50–0.79 `medium` (act and flag in report) · < 0.50 `low` → `needs_human=true`.
- **Every confidence object includes `basis[]`** listing which checks passed or failed, so it can be explained.
- **Acceptance:** every output item in every MCP response has a confidence object (schema validation test).

## F-13: Audit log
- **Tier:** MUST · **Owner:** A · **Covers:** T1-02, T1-07, FR-34, NFR-06
- **Behaviour:** append-only table; entry types: `job_submitted, plan_created, plan_revised, step_started, step_finished, tool_called, model_called (model, tokens, cost, latency), specialist_called, action_intended, action_confirmed, approval_requested, approval_decided, event_received, promise_extracted, promise_rejected, promise_status_changed, impact_computed, citation_blocked, retry, step_blocked, resumed, clock_advanced`. Each entry has sim date, wall time, job and step IDs, a plain-English `summary`, and a `data` JSON field.
- **Acceptance:** a PM can read Job A's trail top to bottom and understand every decision.

## F-14: Report generation
- **Tier:** MUST · **Owner:** B · **Covers:** FR-07, HR-01, HR-03, HR-04
- **Behaviour:** structured report: `summary`, `lines[]` (each with `text`, `category` e.g. at_risk / done / waiting / needs_human / unsupported, `sources[]`, `confidence`), `actions_taken[]`, `pending_approvals[]`, `open_promises[]`, `flags[]`. The model writes the text **from structured facts only**; the citation checker runs after.
- **Acceptance:** Job A report lists the at-risk submittals in Impact Graph order with chains and ranges; all lines cited.

## F-15: Pace setting
- **Tier:** MUST · **Owner:** A · **Covers:** FR-54
- **Behaviour:** environment variable `FOREMAN_PACE_SECONDS` (default 0) sleeps between steps and between `intended`/`confirmed`, so a teammate can press Ctrl+C mid-step on camera. Real kill, no "simulate crash" button.

## F-16: Second job type: chiller slip (Job C)
- **Tier:** SHOULD · **Owner:** B · **Covers:** T1-04
- **Job text:** *"The chiller delivery slipped two weeks. Figure out what it affects and tell the people who need to know."*
- **Expected behaviour:** find the chiller PO and linked activities → Impact Graph with a 10-working-day slip → identify affected trades or activities and their contacts → draft notifications (T2, approval) → report. **No new code paths**, same tools.

## F-17: Unseen-job evaluation
- **Tier:** SHOULD · **Owner:** C · **Covers:** T1-04, honesty
- **Behaviour:** someone **outside the team** writes 5 jobs in plain English about Project Alpha (without seeing our prompts). We run each once, unmodified, and record pass / partial / fail with notes. Results go in the README and on a slide, including failures.

## F-18: Timeline view
- **Tier:** SHOULD · **Owner:** A
- **Behaviour:** `get_audit_trail(job_id, until_day=N)` plus a simple render (a terminal table or a single static HTML page generated from the log): per sim day, what arrived, what Foreman decided, what it did, and its plan at that point. This is "rewind" as a read-only view.

## F-19: Tool-failure recovery
- **Tier:** MUST · **Owner:** A · **Covers:** T1-06, FR-35, FR-53
- **Behaviour:** tool error → retry with backoff (1 s, 2 s, 4 s wall time; in sim, same day) up to 3 → step `blocked` with reason → other independent steps continue → the blocked step is retried on the next sim day once → still failing → `needs_human` flag in report.

## F-20: Specialist disagreement scene (1.2)
- **Tier:** COULD · **Owner:** B
- **Behaviour:** a mock `lead_time_specialist` tool (structured I/O: equipment type and vendor → P10/P50/P90 weeks, sources, confidence). In Job B-lite, its P50 of 20 weeks conflicts with the vendor quote's 32 weeks. A code check compares the specialist's output against the source document → `conflict` flag → report shows both with sources, and the decision goes to a human. Audit `specialist_called`.
- **As built (3 Dec):** two mock specialists in `foreman/specialists.py`, `lead_time_specialist` (PO → P10/P50/P90 weeks) and `spec_check_specialist` (PO + spec section → per-item meets / open / missing), each with an output schema. The engine validates every answer (schema, P10 ≤ P50 ≤ P90, citations incl. word-for-word document quotes) and rejects a bad one; then a code cross-check against the records raises `conflict` (quote 32 weeks vs specialist 36-56) or an open item, shown with both sides' sources as `needs_human`. Reference data is synthetic and labelled (no public source cited for typical lead times, so the planned 20-week figure was replaced with a labelled synthetic range).

## F-21: One-command setup and run
- **Tier:** MUST · **Owner:** A · **Covers:** HR-07, HR-12, NFR-01
- **Behaviour:** `.env.example` (API key placeholder, pace, model names); setup = clone → install → copy `.env`; run = one command that loads Project Alpha and runs the demo scenario, printing the report and scorecard. Plus a Claude Desktop config snippet in the README. **Tested on a fresh clone Friday night.**

## F-22: Cost and latency measurement
- **Tier:** MUST · **Owner:** B · **Covers:** HR-08
- **Behaviour:** every model call logs model, input and output tokens, latency, and computed cost (price table in config, filled in from the provider's current pricing page). The scorecard prints totals per job and per scenario. The README plus one slide show the per-run figures.

---

## Roadmap (ROADMAP: slide only, do not build)
| ID | Item | One-line pitch |
|---|---|---|
| R-01 | What-if forks | Fork a job at day N with a different event; compare plans |
| R-02 | Earned Autonomy | Stop asking for action types the PM always approves; learn rules from PM edits; POs never automated |
| R-03 | ChaosBench | Publish our scenarios plus scorecard as an open benchmark |
| R-04 | PM dashboard | Plan, timeline, approvals inbox UI |
| R-05 | Real email | Transactional outbox, a send that's safe to repeat, real inbox |
| R-06 | Live judge-as-vendor | For the Mumbai finale: a judge replies from their phone |
| R-07 | Specialists and integrations | Track 03 specialists over MCP; Procore, Primavera P6, Outlook connectors |
