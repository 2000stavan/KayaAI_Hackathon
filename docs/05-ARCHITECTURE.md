# 05: Architecture

> Language and stack are **not yet locked** (open question Q-04). The recommendation is **Python 3.11+**, the official MCP Python SDK, **SQLite** (standard library), the Anthropic Python SDK, and `python-dateutil` for date parsing. Everything in this doc is described independently of language.

## 1. Components

```
                ┌──────────────────────────────────────────────┐
  Amber /       │                 FOREMAN                      │
  Claude Desktop│                                              │
  MCP Inspector │  ┌────────────┐   ┌────────────┐             │
 ───── MCP ────▶│  │ MCP Server │──▶│ Job Engine │             │
   (stdio)      │  └────────────┘   │  intake    │             │
                │        │          │  planner   │◀──┐         │
  Scenario      │        │          │  executor  │   │ replan  │
  runner CLI ──▶│        │          │  replanner │───┘         │
                │        ▼          └─────┬──────┘             │
                │  ┌──────────┐           │ tool calls only    │
                │  │ Sim Clock│     ┌─────▼──────────────────┐ │
                │  │ + Events │────▶│     Tool Registry      │ │
                │  └──────────┘     │ (tier from policy)     │ │
                │                   └─┬──────┬──────┬──────┬─┘ │
                │      ┌──────────────┘      │      │      │   │
                │      ▼                     ▼      ▼      ▼   │
                │ ┌──────────┐ ┌───────────┐ ┌─────────┐ ┌────────────┐
                │ │ Approval │ │ Promise   │ │ Impact  │ │ Simulated  │
                │ │ Gate     │ │ Ledger    │ │ Graph   │ │ World      │
                │ └──────────┘ └───────────┘ │ (CPM)   │ │ mail svc*, │
                │                            └─────────┘ │ log, sched,│
                │  ┌─────────────────────┐               │ POs, vendors│
                │  │ Citation Checker +  │◀── every      └────────────┘
                │  │ Confidence Model    │    output
                │  └─────────────────────┘
                │  ┌─────────────────────┐   ┌──────────────────────┐
                │  │ Audit Log (append)  │   │ SQLite: state tables │
                │  └─────────────────────┘   └──────────────────────┘
                └──────────────────────────────────────────────┘
   * mail service has its own table keyed by action_key (UNIQUE)
```

| Component | Responsibility | Model or code |
|---|---|---|
| MCP server | Exposes tools ([04-FEATURES.md F-01](04-FEATURES.md)); validates inputs and outputs against schemas | Code |
| Job intake | Instruction → structured goal | **Model** + schema validation |
| Planner | Goal → steps using only registered tools | **Model** + schema validation + tier policy |
| Executor | Runs ready steps, persists every transition, handles waits, retries | Code |
| Replanner | Event + current plan → plan diff with reason | **Model** + validation (can't touch finished steps) |
| Tool registry | Lists tools with description, input and output schema, **tier** | Code |
| Approval gate | Holds T2 (and low-confidence T1) actions until a human decides | Code |
| Promise Ledger | Extract (model) → quote check, date parse, link, lifecycle (code) | Model + code |
| Impact Graph | CPM, slip propagation, ranking | **Code only** |
| Citation checker | Verifies every source exists; blocks invalid output | **Code only** |
| Confidence model | Computes confidence from check results | **Code only** |
| Simulated world | Mail service, submittal log, schedule, POs, vendors, specs | Code + data |
| Sim clock and events | Today's date; scheduled scenario events; injection | Code |
| Audit log | Append-only record of everything | Code |
| Scenario runner CLI | Loads data, runs scenario with pace, prints scorecard | Code |

**Rule:** the model only ever *proposes* (goal, plan, plan diff, promise candidates, report wording). The code *decides* (tiers, dedupe, dates, CPM, citations, confidence, state).

## 2. Process model

- **One process at a time** uses the database: either the MCP server (launched by Claude Desktop) or the scenario runner CLI. Both host the same engine.
- **The engine is tick-driven, not a background daemon:** work happens when a tool is called (`submit_job`, `advance_clock`, `inject_event`, `decide_approval`) or when the runner advances the clock. This keeps things simple and makes "days" deterministic.
- On **every start**, the engine runs `resume()` (§4) before handling anything else.

## 3. Job lifecycle

```
submit_job
   └─▶ intake (model) ──▶ goal
         └─▶ planner (model) ──▶ steps[] ──▶ tier policy applied ──▶ persisted
               └─▶ executor loop:
                     for each ready step (deps done):
                        T0 query/analyze  → run → persist result
                        T1 write          → run → persist (old value kept)
                        T2 act            → create approval → step waiting_approval
                        wait              → register condition; code sets deadline + on_timeout (§5a)
                     until no ready steps
advance_clock(day):
   deliver due scenario events → process inbound messages (promise extraction)
   → evaluate promises (kept/at_risk/broken) → evaluate waits (met/timeout→follow-up)
   → replan if any relevant event → executor loop
decide_approval → execute or cancel the action → executor loop
all steps terminal → report → job status done
```

**Step statuses:** `pending → ready → running → done | failed | blocked | waiting | waiting_approval | cancelled | missing_input | unsupported`
**Job statuses:** `planning → active → done | cancelled | needs_human`

## 4. Durability design (decision D-03)

**Rejected:** event sourcing (rebuilding state by replaying the event log). Too risky in 4 days.
**Chosen:** current state stored directly in tables; every transition in a **SQLite transaction**; the audit log is a separate append-only record (for humans, not for rebuilding).

### Sending an external action safely
```
1. BEGIN; insert action(status=intended, action_key=K); audit action_intended; COMMIT
2. [pace sleep]  ← a real Ctrl+C here is the demo moment
3. mail_service.send(action_key=K, payload)      ← own table, UNIQUE(action_key)
      if K already exists → return the existing message (no new send)
4. BEGIN; update action(status=confirmed, message_id=M); step done; audit action_confirmed; COMMIT
```

### `resume()` on start
1. Set sim clock from DB.
2. For each action with `status=intended`: ask `mail_service.lookup(K)`.
   - Found → mark `confirmed` (it was sent before the crash). Audit `reconciled`.
   - Not found → re-send with the **same key** (safe). Audit `retried_after_restart`.
3. For each step with `status=running` → reset to `ready` (steps are idempotent because their side effects go through action keys; T1 writes record old and new values, and re-applying the same new value is a no-op).
4. Waits keep their original deadlines (stored as sim dates).
5. Audit `resumed` with counts. **The plan is never regenerated on resume.**

### Action key
`K = sha256(job_id | step_id | action_type | recipient | round)` truncated to 16 hex characters. `round` is the chase number, so a deliberate 2nd chase gets a new key while an accidental repeat does not.

### Inbound event dedupe
Every inbound event has an `event_id`; the `events` table has UNIQUE(`event_id`); a duplicate is logged `duplicate_event_ignored` and skipped.

**Honesty note (README):** the mail service is simulated in the same database. A real provider would need a transactional outbox plus a send that's safe to repeat. That's on the roadmap (R-05).

## 5. Approval gate and tier policy

- The tier policy is a **code table** keyed by tool name. It is the same list as the tool registry in [06 §15](06-DATA-MODEL.md); that list is the single source of truth:
  - T0 (read or compute): `read_mailbox, read_submittal_log, read_schedule, read_pos, read_vendors, read_spec_index, list_promises, compute_impact, lead_time_specialist`
  - T1 (reversible write): `update_log_field, add_internal_note, create_draft`
  - T2 (irreversible): `send_email, notify_external, issue_po`
- `effective_tier = max(policy_tier, model_suggested_tier, confidence_escalation)` where confidence < 0.5 on a T1 → T2.
- An approval record holds: action payload (full email text), reason (from the plan), sources, confidence, status `pending → approved | rejected | edited_approved`, decided by, note.
- Edit-then-approve stores both the original and the edited payload.

## 5a. Follow-up and escalation policy (decision D-18)

The model decides **what** a wait step waits for (`wait.condition`). The code decides **when** to act if nothing arrives. `wait.deadline_sim_date` and `wait.on_timeout` are always filled in by code from one policy table (`FOLLOW_UP_POLICY` in `foreman/policy.py`); any values the model puts there are overwritten when the plan is validated.

| Wait condition | Deadline | On timeout | Limit |
|---|---|---|---|
| `reply_from` (vendor reply about an entity) | **3 working days** after the chase was sent | Round 1 → chase **round 2** (a new T2 email, needs approval). After round 2 → **escalate** | Max **2 chases** per vendor per entity |
| `document_received` (a missing document was requested) | 3 working days | Same as `reply_from` | Max 2 requests |
| `days_elapsed` (plain pause) | N working days, as planned | Continue the plan | n/a |

**Escalate** means: no more emails for that item; the step ends `blocked`; a `needs_human` line is added to the report; an internal note (T1) records why. Only a person can restart chasing.

**Open promises shift the deadline:** if an open promise covers the same vendor and entity, the wait deadline becomes the promise's latest due date + 1 working day. A broken promise counts as the timeout of the current round.

**Repeated date slips (D-22):** once a vendor has pushed its date for the same item back `MAX_DATE_SLIPS` = 2 times, a new date no longer moves the wait deadline (chasing and escalation carry on as normal), and the report adds a `needs_human` line listing the dates (for example `2027-01-08 -> 2027-01-20 -> 2027-01-29`), citing the promises.

**Days** are working days (Mon–Fri), the same calendar as the Impact Graph. Changing the timings means editing the policy table in one place, never the prompt.

## 6. Confidence model (decision D-08)

Confidence is calculated from checks, always with a `basis[]` explanation. No model self-rating as the main signal.
- **Promises, impact results and plan steps:** `score = product of the factors` below (start at 1.0).
- **Report lines:** `score = minimum` of the items they are built from.

### Promise confidence
| Check | Pass | Fail or partial |
|---|---|---|
| Quote found verbatim in message | ×1.0 | **reject the promise** (never stored as fact) |
| Due date | exact date ×1.0 | soft range ×0.75 · unparseable ×0.4 |
| Entity link | explicit ID in message ×1.0 | matched by vendor + keywords ×0.8 · no match ×0.4 |
| Promisor identified | sender matches vendor contact ×1.0 | unknown sender ×0.7 |

### Impact confidence
| Check | Factor |
|---|---|
| Every chain link in schedule data | ×1.0, otherwise ×0.7 per assumed link |
| Lead time from PO or quote document | ×1.0; default or typical value ×0.6 |
| Slip input from exact promise | ×1.0; soft promise ×0.85 |

### Report line confidence
`min(confidence of the items it is built from)`.

### Plan step confidence
Starts at 1.0; ×0.6 if a required input is assumed; ×0.5 if the tool's output schema didn't fully validate.

**Bands:** ≥ 0.80 high · 0.50–0.79 medium (flagged) · < 0.50 low → `needs_human=true`.
*Factors are first guesses, to be tuned on Thursday or Friday; document the final values in the README.*

**Tuning watch-out (multiplying compounds quickly):** a few moderate weaknesses together fall below 0.5. Example: soft date (0.75) × entity matched by keywords (0.8) × unknown sender (0.7) = **0.42** → `needs_human`. That may be the right behaviour, but if it happens often the demo fills up with hand-offs.
- **Fri check:** after running the scenarios, count how many items land in each band. If more than ~1 in 4 promises go to a human, raise the partial-pass factors (e.g. soft date 0.85, keyword match 0.85) rather than lowering the 0.5 threshold.
- A quote that isn't found word for word is **never** tuned; it always rejects the promise.
- Record the final factors and the band counts in the README.

## 7. Citation checker

Every source uses the `Source` format from [06 §1](06-DATA-MODEL.md): `{ type, ref, locator, label }`. `ref` is always the ID being cited; `locator` holds the optional detail.

| `type` | `ref` | `locator` fields | Check |
|---|---|---|---|
| `email` | message ID (`MSG-0042`) | `quote?` | message exists in mail; quote is a normalized substring of the body |
| `file_row` | file name (`pos.csv`) | `row_id`, `field?` | file loaded and row exists (and field exists) |
| `activity` | activity ID (`A-2140`) | none | activity exists in schedule |
| `submittal` | submittal ID (`SUB-26-05`) | `field?` | exists in submittal log |
| `po` | PO ID (`PO-118`) | `line?` | exists (and line exists) |
| `promise` | promise ID (`PRM-0007`) | none | exists |
| `spec` | spec ref (e.g. "UFGS 26 xx xx") | `line?` (e.g. "§2.1") | exists in spec index file |
| `vendor` | vendor ID (`VEN-07`) | none | exists in vendor directory |
| `computation` | method (`cpm`) | `inputs[]` (other `Source`s) | every input source passes |

Invalid → item removed, `flags[]` entry `{ "code": "citation_blocked", "message": "<what failed>", "related": ["<item id>"] }` (the `Flag` format, [06 §3](06-DATA-MODEL.md)), audit `citation_blocked`.

## 8. Model usage

| Call | Purpose | Suggested model | Output |
|---|---|---|---|
| intake | instruction → goal | strong model | `goal` JSON |
| plan | goal → steps | strong model | `steps[]` JSON |
| replan | plan + event → diff | strong model | `plan_diff` JSON |
| extract_promises | message → candidates | strong model (cheaper model is an optional later swap) | `promise_candidate[]` |
| classify_reply | message → intent (submitted / delay / question / out of office) | same | label + quote |
| write_report | facts → wording | strong model | `report` JSON |

- **Decision D-05: one model** for Round 1 (simpler cost and latency reporting). Candidate: **Claude Sonnet 5.5** (`claude-sonnet-5-5`) for cost and speed; upgrade to Opus 5.5 only if quality demands it. Final choice is open question Q-06.
- All model calls use structured output (JSON schema or tool-use), low temperature, and prompt caching of the static system prompt plus project summary.
- Every call is logged: model, tokens in and out, latency, cost.

## 9. Repo layout (proposed)

```
foreman/
  CLAUDE.md
  README.md
  LICENSE                      (MIT)
  .env.example                 (ANTHROPIC_API_KEY=, FOREMAN_MODEL=, FOREMAN_PACE_SECONDS=0, FOREMAN_DB=foreman.db)
  .gitignore                   (.env, *.db, __pycache__, …)
  docs/                        (these planning docs)
  data/project_alpha/          (dataset, see 07)
  scenarios/                   (S1…S10 JSON, unseen_jobs.md)
  schemas/                     (JSON Schemas for every shared format, see 06)
  foreman/
    mcp_server.*               (role A)
    engine/  intake, planner, executor, replanner, report   (role B; executor persistence by A)
    store/   db, migrations, audit                          (role A)
    world/   mail_service, submittal_log, schedule, pos, vendors, loader  (A + C)
    promises/  extract, verify, dates, lifecycle            (role B)
    impact/    cpm, slip, rank                              (role C)
    trust/     citations, confidence, tiers                 (role B; tiers by A)
    sim/       clock, scenario_runner, events               (role A)
  tests/
```
