# 10: Risks, Decisions and Open Questions

## 1. Decision log

| ID | Date | Decision | Why | Alternatives rejected |
|---|---|---|---|---|
| D-01 | 2 Dec | **Track 01 (AGI)** | Engineering shows most; low hallucination exposure; low data burden; matches "go deeper" criteria | Track 02 (data burden, vision misreads), Track 03 (domain knowledge, hallucination penalty) |
| D-02 | 2 Dec | Core = **1.3 (work over days)**, framed as **1.1 (any job)**; 1.2 reduced to one COULD scene | Most testable and visible; fits 4 days | Full conductor with many specialists |
| D-03 | 2 Dec | **Durability = state tables in SQLite plus transactions plus action keys**; audit log is for humans only | Same guarantees, far less code, reliable on camera | Event sourcing with replay (too risky in 4 days) |
| D-04 | 2 Dec | **Impact Graph = deterministic CPM in code**, ranges from three runs (min/likely/max) | No hallucination possible; real "forecasting with ranges" | Model-estimated risk; Monte Carlo (time) |
| D-05 | 2 Dec | **One model** for all calls in Round 1 | Simple cost and latency reporting | Model mix (later optimization) |
| D-06 | 2 Dec | Live judge-as-vendor and real email → **finale/roadmap**; Round 1 uses a recorded unscripted reply plus `inject_event` | Round 1 is video plus repo | Live demo in Round 1 (impossible) |
| D-07 | 2 Dec | **Mail service behind its own boundary** with UNIQUE action_key; sending and recording are separate steps | Makes the restart test meaningful and honest | Same-transaction send (duplicate impossible by design, so the test proves nothing) |
| D-08 | 2 Dec | **Confidence calculated from checks** with `basis[]`, not model self-rating | Explainable, trustworthy | Model self-reported confidence |
| D-09 | 2 Dec | **Real kill (Ctrl+C) on camera**, timed with the `FOREMAN_PACE_SECONDS` pace setting | Not staged | "Simulate crash" button |
| D-10 | 2 Dec | **Never lead with chat** in the video; lead with Promise Ledger, impact chain, restart | Avoid looking like every other entry | Chat-first demo |
| D-11 | 2 Dec | Roadmap only: forks, Earned Autonomy, ChaosBench, dashboard, real email | 4-day scope | Building them half-done |
| D-12 | 2 Dec | Engine is **tick-driven** (work happens on tool calls or clock advance), not a background daemon | Deterministic days; simpler | Background scheduler |
| D-13 | 2 Dec | Demo client = **Claude Desktop over MCP** (stdio); MCP Inspector as backup | Visually proves "callable by another agent" | Custom UI as the main client |
| D-14 | 2 Dec | **Citations use only the 06 `Source` format** (`type, ref, locator, label`); the 05 §7 checker table rewritten to match | 05 and 06 disagreed on field names | Per-type fields (`message_id`, `submittal_id`, …) |
| D-15 | 2 Dec | **Blocked citations use the 06 `Flag` format** (`code, message, related`) | 05 used `{reason, detail}` | Separate flag shape |
| D-16 | 2 Dec | **Confidence = product of factors** for promises, impacts and steps; **minimum** for report lines | 05 left "product or minimum" open | Minimum everywhere |
| D-17 | 2 Dec | **One tool list** (06 §15) is the source of truth; 05 §5 tier policy matches it. `lead_time_specialist` is T0 | 05 and 06 listed different tool names | Two lists |
| D-18 | 2 Dec | **Follow-up and escalation timing is code policy** (`FOLLOW_UP_POLICY`, 05 §5a). The model chooses *what* to wait for (wait condition); the code sets the deadline and `on_timeout`, overwriting any model values. Default: wait 3 working days → chase round 2 → wait 3 more → escalate to a person; max 2 chases per vendor per item | Same job must chase on the same days every run (S1 testable); the model must not decide how often external emails go out; FR-05 and TASKS disagreed on when to escalate | Model writes `on_timeout` in the plan |
| D-19 | 2 Dec | **Tool retries: 3 attempts per sim day** (waits 1 s, 2 s), then the step is `blocked` and retried once on the next working day; still failing → needs a person. Constants in `foreman/policy.py` | FR-35 ("max 3") and F-19 ("1, 2, 4 s, up to 3") disagreed on whether 3 meant attempts or retries; S6 expects "fails 3 times → blocked → next day succeeds" | 1 attempt + 3 retries per day |
| D-20 | 2 Dec | **Model provider is xAI Grok** (team's choice), default model **`grok-4.7`** with reasoning effort `low`, called through the `openai` SDK's Responses API at `https://api.x.ai/v1` with strict JSON-schema output. The provider is a setting (`FOREMAN_PROVIDER`), so another OpenAI-compatible provider is a config change. Prices used for cost logging come from docs.grok.com/docs/models (read 2 Dec 2026): grok-4.7 $2.00 in / $0.50 cached / $6.00 out per 1M tokens under 200k prompt tokens; grok-4.3 $1.25 / $0.20 / $2.50. Supersedes the Claude assumption in D-05 and resolves Q-06 | Team decision; grok-4.7 is xAI's recommended model and supports structured outputs | Anthropic Claude (D-05 as written) |
| D-21 | 3 Dec | **Outgoing messages about schedule impact are written by code, not the model.** `notify_external` with an `about` item builds its text from the Impact Graph at send time (forecast vs target, path) and cites it. Emails may only go to addresses in the contact list (checked at plan time). The standard vendor text depends on the item: a chase only for a late submittal, a delivery-date check for a PO; anything else needs an explicit subject and body | Live Job C and practice runs showed the model would otherwise write numbers before they were computed, or send a 'we haven't received it' chase for something that wasn't late | Model-written notification text |
| D-22 | 3 Dec | **Repeated date slips stop extending the wait.** After a vendor has pushed its date for the same item back 2 times (`MAX_DATE_SLIPS` in `foreman/policy.py`), a new date no longer moves the wait deadline; chasing and escalation carry on, and the report adds a `needs_human` line with the date history | Otherwise a vendor could keep the item out of escalation forever by sending a new date just before each deadline | Unlimited extensions; escalate on the first slip |
| D-23 | 3 Dec | **Specialists are checked, never trusted.** Specialist tools declare an output schema; the engine rejects an answer that breaks it or cites anything that isn't there, then cross-checks it against the records in code. A disagreement is a `conflict` shown with both sides' sources and decided by a person; Foreman never picks a side. New source type `document` (a file in the dataset, quote checked word for word, path must stay inside the data folder). The two specialists are mocks on labelled synthetic reference data | Track 01 section 1.2 asks that disagreements be caught instead of passed on, and that a person can follow how the result was reached | Model-judged specialist answers; letting the conductor choose between the vendor and the specialist |
| D-24 | 3 Dec | **Real email is optional and goes to one test inbox only.** With `FOREMAN_REAL_EMAIL_TO` and SMTP settings in `.env`, an approved send also queues a real copy in `real_outbox` in the same transaction; it is sent only to that one address (body names the fictional recipient), with a Message-ID derived from the action key. Replies are read over IMAP only if they answer one of our Message-IDs, and enter as an ordinary inbound_email event from the original recipient. Also: a read-only PM dashboard (`foreman-dashboard`) that never resumes the engine | Show the loop is real (a person replies from a phone as the vendor) without any chance of mailing a real company; judges score what they see | Sending to real vendor addresses; a dashboard with write actions (would race the MCP server's engine) |
| D-25 | 3 Dec | **Raw reads carry a confidence too.** `get_world_state` now returns a required `confidence`: 1.0 (`read_from_project_records`) for records copied as they are, the weakest promise's score for the promises view (those were extracted from email), 1.0 for the specialist registry. Additive format change to `Out_get_world_state` | The rules ask for a confidence score with every answer; record reads had sources only | Leave reads without a score; per-row scores |

*Add new decisions here with the date. Never silently change a frozen decision.*

## 2. Open questions (resolve Wed)

| ID | Question | Owner | Status |
|---|---|---|---|
| Q-01 | **Division:** is any member a working professional? → Students or Professionals | All | ☐ |
| Q-02 | **Exact Round 1 deadline** time and zone (Devpost overview countdown or submission form); in IST = `____` | A | ☐ |
| Q-03 | **Role assignment:** who is A / B / C | All | ☐ |
| Q-04 | **Stack:** Python (recommended) vs TypeScript | All | ☐ |
| Q-05 | **Name:** keep "Foreman"? | All | ☐ |
| Q-06 | **Model:** resolved by D-20: xAI `grok-4.7` (reasoning effort low) | B | ☑ |
| Q-07 | **Submission form fields** (links, deck format, video host: YouTube unlisted? Drive?) | C | ☐ |
| Q-08 | Mentor office-hours slot booked? Questions: is "missed vendor promises" a real pain? what builds trust to let an agent chase vendors? | C | ☐ |
| Q-09 | Who writes the 5 unseen jobs (outside the team)? Needed by Thu evening | C | ☐ |

## 3. Risk register

| # | Risk | Likelihood | Impact | Mitigation | Owner |
|---|---|---|---|---|---|
| R1 | **Time: 4 days**, plan was sized for 2 weeks | High | Critical | Hard MUST / SHOULD / COULD tiers; cut list ([09 §4](09-DEVELOPMENT-PLAN.md)); feature freeze Fri night | All |
| R2 | **MCP server not working** at submission → ineligible | Med | Critical | MCP skeleton Wed; demo driven through MCP every evening | A |
| R3 | **Durable core buggy** → main selling point collapses on video | Med | High | Simplified design (D-03); kill tests S7 variants from Thu; done before model polish | A |
| R4 | **Live demo ideas don't fit Round 1** | Certain | Med | D-06: recorded unscripted reply plus `inject_event`; live for the finale | C |
| R5 | **Model makes things up** (promises, citations) | Med | High | Quote check; citation checker blocks; date parsing in code; S12 negative test shown in video | B |
| R6 | **"Any job" seen as hard-coded** | Med | High | No job-specific code; unseen jobs by an outsider, results published honestly; `unsupported` handled | B, C |
| R7 | **Data takes too long** | Med | Med | Small sizes (07); freeze Wed night | C |
| R8 | **Integration breaks at the end** | Med | High | Schemas agreed Wed morning; join-up every evening | All |
| R9 | **Too many features, none finished** | High | High | Roadmap-only list (D-11); cut list | All |
| R10 | **Looks like a chatbot** | Med | High | D-10 video structure | C |
| R11 | **Missing deliverables** (README, cost, models, deck, video) | Med | Critical | Saturday reserved; checklist in [11](11-DELIVERABLES.md) | All |
| R12 | **Eligibility** (division, original work, no confidential data) | Low | Critical | Q-01; fresh repo; synthetic data only | All |
| R13 | **No API access** (Claude Pro ≠ API) | High if ignored | Critical | Prepaid API key with spend limit Wed morning | A |
| R14 | **Claude Code usage limits** on Pro | High | Med | Stagger sessions; hand-write deck and script | All |
| R15 | **Overclaiming "exactly once"** | Med | Med | D-07; README honesty note | A |
| R16 | **Staged-looking kill** | Med | Med | D-09 real Ctrl+C with pace | A |
| R17 | **Deadline time-zone confusion** (Devpost is often US time) | Med | Critical | Q-02; submit Sun midday IST regardless | A |
| R18 | **Repo inaccessible or fails on fresh clone** | Med | Critical | Public repo, MIT; fresh-clone test Fri and Sun | A |
| R19 | **Confidence missing on some outputs** | Med | High | Schema requires `confidence` on every item; test | B |
| R20 | **Models, cost and speed not stated** | Low | High | F-22 logging; README plus slide | B |
| R21 | **API spend overrun** from testing and re-recording | Med | Med | $10 limit; prompt caching; check spend nightly | B |
| R22 | **Secrets committed** | Low | High | `.gitignore` from first commit; `.env.example` only | A |
| R23 | **Using unverified "real" facts** (spec numbers, lead times) | Med | High | Verify on source or label synthetic (07 §3) | C |
| R24 | **Video shows faked results** | Low | High | Record real runs; keep raw recordings | C |
