# 03: Requirements

Every requirement has an ID so features, tests and the demo can point back to it.
**Priority:** `MUST` = submission fails or loses heavily without it · `SHOULD` = strongly expected · `COULD` = nice to have.
**Source:** `HR` = hackathon rule (all tracks) · `T1` = Track 01 rule · `TEAM` = our own decision.

---

## 1. Hackathon rules (HR): non-negotiable

| ID | Requirement | Source | Priority | How we meet it | Feature |
|---|---|---|---|---|---|
| HR-01 | Return **structured output** (JSON), not only free text | All entries | MUST | Every MCP tool returns JSON following [06-DATA-MODEL.md](06-DATA-MODEL.md) | F-01 |
| HR-02 | **Callable by another agent as an MCP server** | All entries | MUST | Foreman is an MCP server; the demo is driven from Claude Desktop | F-01 |
| HR-03 | **Show sources for every answer** (document, page, row, recording, website) | All entries | MUST | Every output item has `sources[]`; the citation checker blocks invalid ones | F-11 |
| HR-04 | **Confidence score with each answer** | All entries | MUST | `confidence` object on every output item (promises, impacts, report lines, plan steps) | F-12 |
| HR-05 | **Hand off to a human when unsure** instead of guessing | All entries | MUST | Confidence below threshold → `needs_human`; shown in approvals and report | F-06, F-12 |
| HR-06 | **Never make things up** (vendors, products, model numbers, sources) | All entries | MUST | Fictional data labelled fictional; quote check; citation existence check; no free-form vendor discovery | F-09, F-11 |
| HR-07 | **Easy to run**: README and simple setup | All entries | MUST | One run command; `.env.example`; tested on a fresh clone | F-21 |
| HR-08 | **Name AI models**, with rough **cost and response time per run** | All entries | MUST | Measured from real runs; in README and one slide | F-22 |
| HR-09 | Public data or self-made sample data, **cited**, with an explanation of how it was built | Data rules | MUST | [07-MOCK-DATA.md](07-MOCK-DATA.md) becomes a section of the README | F-07 |
| HR-10 | **No confidential client data** | Data rules | MUST | All synthetic or public | F-07 |
| HR-11 | Original work built during the hackathon | Eligibility | MUST | Fresh repo created during the event | n/a |
| HR-12 | Working repo at submission (otherwise ineligible) | Eligibility | MUST | Fresh-clone test Friday night | F-21 |
| HR-13 | Video **under 5 minutes** | Round 1 | MUST | Script in [11-DELIVERABLES.md](11-DELIVERABLES.md) | n/a |
| HR-14 | Slide deck of **8–10 slides** | Round 1 | MUST | Outline in [11-DELIVERABLES.md](11-DELIVERABLES.md) | n/a |
| HR-15 | Not a solo team; division matches team membership | Eligibility | MUST | 3 members; division to confirm | n/a |

## 2. Track 01 rules (T1)

| ID | Requirement | Priority | How we meet it | Feature |
|---|---|---|---|---|
| T1-01 | **Asks a human before anything that can't be undone** | MUST | Action tiers; T2 (external email, PO, notify owner) always goes through the approval gate; the model can raise a tier but never lower it | F-06 |
| T1-02 | **Logs every action it takes and every specialist it calls** | MUST | Append-only `audit_log`; every tool call, model call, specialist call, decision and approval | F-13 |
| T1-03 | **Keeps its own record of where each job stands**, picks up after restart | MUST | Durable job, step and action state in the database; resume on start | F-04 |
| T1-04 | Handles **more than one kind of job** (generality) | MUST | No job-specific code; Job A plus Job C plus unseen jobs | F-02, F-03, F-16, F-17 |
| T1-05 | **Never does the same thing twice** (two emails to same vendor, two orders) | MUST | Action keys enforced at the mail boundary | F-05 |
| T1-06 | **Recovers from setbacks** on its own where it can (tool failures, late replies) | MUST | Retry with backoff → mark blocked → keep other steps going; follow-up rules on waits | F-03, F-19 |
| T1-07 | **Clear trail a project manager can follow** | MUST | Audit log with human-readable reasons, plus timeline view | F-13, F-18 |
| T1-08 | Plans and **adapts** as things change (dates slip, prices change) | MUST | Replanning on events, with a logged plan diff and reason | F-03 |
| T1-09 | **Notices what's missing** (missing documents, missing data) | SHOULD | Step outcome `missing_input` → request exactly the missing item, or flag to a human | F-03 |
| T1-10 | Works with specialists; catches disagreements | COULD | One mock specialist plus the disagreement check | F-20 |
| T1-11 | Grounded in real construction work | SHOULD | Realistic submittal and schedule data; mentor validation; real spec section references | F-07 |

## 3. Functional requirements (FR): what Foreman does

### Job handling
| ID | Requirement | Priority |
|---|---|---|
| FR-01 | Accept a job as plain English plus an optional project ID through MCP `submit_job` | MUST |
| FR-02 | Turn the job into a structured goal: objective, constraints, success criteria, open questions | MUST |
| FR-03 | Produce a plan of steps with dependencies, each step with a type, inputs, tool, tier and status | MUST |
| FR-04 | Execute steps through the tool registry only (no hidden job-specific logic) | MUST |
| FR-05 | Support steps that **wait** on a condition (reply received OR N days pass). Follow-up timing comes from **code policy, not the model** (D-18, [05 §5a](05-ARCHITECTURE.md)): chase round 2 after 3 working days with no reply, escalate to a person 3 working days after that; max 2 chases per vendor per item | MUST |
| FR-06 | Replan when an event changes inputs; log the plan diff with reason | MUST |
| FR-07 | Produce a structured **report** at the end of a job (and interim on request) with sources and confidence per line | MUST |
| FR-08 | If a job needs a tool that doesn't exist, say so plainly in the report (no pretending) | MUST |
| FR-09 | Cancel a job; resume a job | SHOULD |

### Promise Ledger
| ID | Requirement | Priority |
|---|---|---|
| FR-10 | Extract promises from each new inbound message: promisor, promisee, deliverable, due expression, **exact quote**, linked entity (submittal or PO) | MUST |
| FR-11 | Code checks the quote appears in the source message (after normalizing whitespace and case); otherwise discard and log | MUST |
| FR-12 | Code parses the due date relative to the message date: exact date → single date; vague ("early next week") → date **range** and `soft=true` | MUST |
| FR-13 | Promise lifecycle: `open → kept / broken / at_risk / superseded / cancelled`; evaluated on every clock tick and every new message | MUST |
| FR-14 | Broken promise → creates a follow-up step (subject to the approval gate) | MUST |
| FR-15 | Track our own side's promises ("we'll respond to the RFI in 3 days") | SHOULD |
| FR-16 | A new promise about the same deliverable supersedes the old one (keeps history) | SHOULD |

### Impact Graph
| ID | Requirement | Priority |
|---|---|---|
| FR-20 | Load schedule activities (duration, predecessors finish-to-start with lag, milestones) | MUST |
| FR-21 | Link submittals and POs to activities (submittal → approval → fabrication lead time → delivery → install activity) | MUST |
| FR-22 | Run CPM forward and backward pass → early and late dates, total float, critical path | MUST |
| FR-23 | Given a slip (or a slip range from a soft promise), compute milestone impact as **min / likely / max** (three CPM runs) | MUST |
| FR-24 | Output the impact chain with every node's ID as sources | MUST |
| FR-25 | Rank at-risk items by milestone impact (not by how late they are) | MUST |

### Durability, safety and audit
| ID | Requirement | Priority |
|---|---|---|
| FR-30 | All job, step, action and promise state persisted in the database; every state change in a transaction | MUST |
| FR-31 | On start, resume all active jobs from the database: don't plan again from scratch, don't redo finished steps | MUST |
| FR-32 | Every side-effecting action has a deterministic **action key**; the mail service refuses duplicates | MUST |
| FR-33 | On restart, an action recorded as `intended` but not `confirmed` is reconciled by asking the mail service about its key | MUST |
| FR-34 | Every tool call, model call, specialist call, decision, approval and event is written to the append-only audit log | MUST |
| FR-35 | Tool failures retry with exponential backoff (max 3), then mark the step `blocked` and continue other steps | MUST |
| FR-36 | A duplicate delivery of the same inbound event is processed once (event ID dedupe) | MUST |

### Approval gate
| ID | Requirement | Priority |
|---|---|---|
| FR-40 | Every action has a tier: T0 read / T1 reversible write / T2 irreversible | MUST |
| FR-41 | T2 actions create an approval request (draft, reasoning, sources, confidence) and wait | MUST |
| FR-42 | A human can approve, reject, or edit-then-approve through MCP `decide_approval` | MUST |
| FR-43 | The tier policy lives in code; the model may raise but never lower a tier | MUST |
| FR-44 | Low-confidence T1 actions are also escalated to approval | SHOULD |

### Simulation
| ID | Requirement | Priority |
|---|---|---|
| FR-50 | A simulated clock is Foreman's "today"; `advance_clock` moves it forward and triggers processing | MUST |
| FR-51 | Scenario files inject timed events (inbound emails, schedule changes, tool failures) | MUST |
| FR-52 | `inject_event` MCP tool lets judges feed in their own event (e.g. their own vendor reply) | MUST |
| FR-53 | Mail service can be told to fail N times (to test recovery) | MUST |
| FR-54 | **Pace setting** (environment variable) that pauses between steps so a real Ctrl+C can be timed on camera | MUST |

## 4. Non-functional requirements (NFR)

| ID | Requirement | Target | Priority |
|---|---|---|---|
| NFR-01 | One-command run of the demo scenario from a fresh clone | ≤ 3 setup commands, then 1 run command | MUST |
| NFR-02 | Cost per Job A demo run | Measured; aim under $0.50 | MUST (measure) |
| NFR-03 | Latency per step | Measured; aim under 10 s per model-driven step | MUST (measure) |
| NFR-04 | Secrets never committed | `.env` in `.gitignore` from first commit; `.env.example` only | MUST |
| NFR-05 | Deterministic test runs | Scenarios scripted; model temperature low; same scorecard result on reruns for deterministic parts | SHOULD |
| NFR-06 | Readable audit trail | Every audit entry has a plain-English `summary` | MUST |
| NFR-07 | License | MIT | MUST |
| NFR-08 | Runs offline except the model API | No other network dependencies at run time | SHOULD |
| NFR-09 | API spending limit set in the console | $10 cap | MUST |

## 5. Scorecard targets (the measurable definition of "works")

| Metric | Target |
|---|---|
| Duplicate external actions across all scenarios (including kill and restart) | **0** |
| T2 actions executed without approval | **0** |
| Output items with invalid or invented citations reaching the user | **0** |
| Promises with a quote not found in the source | **0** (blocked by checker) |
| Correct resume after kill (no replanning from scratch, no redone steps) | **100%** of kill tests |
| Broken promises detected on the day they break | **100%** in scenarios |
| Unseen jobs | Report honestly: pass / partial / fail |
