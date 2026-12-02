# 09: Development Plan (4 days)

**Today:** Wed 2 Dec 2026 · **Feature freeze:** Fri 4 Dec night · **Deliverables day:** Sat 5 Dec · **Submit by:** Sun 6 Dec midday IST (confirm the official deadline time and zone on Devpost; write it here: `____`).

## 1. Ground rules

1. **MCP first.** A working MCP skeleton exists by Wed night. Never leave MCP to the end.
2. **Durable core before clever model work.** A reliable core with a simple planner beats a smart planner that crashes.
3. **Join up every evening** (≈ 9 pm): merge to `main`, run Job A plus the scenarios, fix the build before sleeping.
4. **Schemas are the contract.** Agreed Wed morning ([06-DATA-MODEL.md](06-DATA-MODEL.md)); changes need a team message plus a decision log entry.
5. **Scope is frozen.** New ideas go to the roadmap ([04-FEATURES.md](04-FEATURES.md) R-xx), not into the build.
6. **Saturday is for deliverables only.** No new features.
7. **Claude Code usage (Pro limits):** stagger heavy sessions (A morning, B afternoon, C evening, or similar); write the deck and video script by hand.
8. **API key:** one key with $5–10 prepaid credit and a **$10 spend limit**; check spend each evening.
9. **Never commit secrets:** `.env` in `.gitignore` from the first commit.

## 2. Roles

| Role | Person | Owns | Features |
|---|---|---|---|
| **A: Runtime** | `____` | MCP server, SQLite store, executor persistence, action keys and mail service, approval gate and tier policy, sim clock, scenario runner, pace, audit log, timeline view, setup and fresh-clone test | F-01, F-04, F-05, F-06, F-08, F-13, F-15, F-18, F-19, F-21 |
| **B: Agent** | `____` | Intake, planner, replanner, report, promise extraction and checks, citation checker, confidence model, cost logging, Job C, specialist scene | F-02, F-03, F-09, F-11, F-12, F-14, F-16, F-20, F-22 |
| **C: Data and story** | `____` | Project Alpha dataset, Impact Graph (CPM), expected answers, scenario files, unseen-job tests, mentor questions, deck, video script, README data section | F-07, F-10, F-17, deliverables |

With pair overlaps: A + B agree the executor ↔ planner interface; B + C agree the impact ↔ report interface.

## 3. Day by day

### Wed 2 Dec: foundations (today)
| Time | A | B | C |
|---|---|---|---|
| Morning (together, ~1.5 h) | **Agree schemas** (06), tool list, action tiers, action key formula, confidence factors · confirm division · check the Devpost deadline and form fields · API key with spend limit · create public repo (MIT, .gitignore, .env.example, docs/) | ← same | ← same |
| Day | MCP skeleton: all tools return **dummy JSON in agreed shapes**; connect to Claude Desktop; DB schema plus migrations | JSON Schemas in `schemas/`; prompt drafts for intake, plan and extract; date-parser test cases | Build Project Alpha (07): schedule, vendors, submittals, POs, mailbox seed; spec refs verified on wbdg.org |
| Evening | Join-up 1: Claude Desktop calls `submit_job` → dummy plan | Sample JSON for every schema validates | Hand-compute 3 CPM examples; **freeze dataset `data-v1`** |
| Also | | | Book Kaya office hours (Wed or Thu) |

**Wed exit check:** ☐ MCP skeleton works in Claude Desktop ☐ schemas agreed and committed ☐ dataset frozen ☐ API key working ☐ division and deadline confirmed

### Thu 3 Dec: the durable core and the promise pipeline
| A | B | C |
|---|---|---|
| Store: jobs, steps, actions, approvals, mail_messages, events, audit · executor loop with transactions · action keys plus mail service (UNIQUE) · approval gate and tier policy · sim clock plus `advance_clock` · scenario runner · pace · `resume()` · tool fault injection and retry | Intake and planner (model, structured output, schema validation) wired into the executor · promise extraction → quote check → date parse → entity link → confidence · citation checker · model call logging (tokens, latency, cost) | Data loader cross-reference check · **CPM engine** (forward and backward pass, float) · slip min/likely/max · chain extraction · ranking · tests against `expected/impact_examples.json` · scenario files S1, S5, S7, S8, S9, S11 |

**Thu evening join-up 2:** Job A runs from the runner through 3 sim days with real model calls; **Ctrl+C mid-send → restart → exactly one email**; at least one promise extracted with a verified quote.

**Thu exit check:** ☐ S7 passes ☐ S8 passes ☐ promise quote check blocks a paraphrase ☐ CPM matches hand answers ☐ spend so far `$____`

### Fri 4 Dec: end to end, generality, polish → FEATURE FREEZE
| A | B | C |
|---|---|---|
| Waits and follow-up rules · replan hook on events · timeline view (F-18) · remaining MCP tools fully real · **one-command run** · README setup section · **fresh-clone test (night)** | Replanner and plan diffs · report generation with Impact Graph ranking · confidence on every item (schema test) · **Job C** · F-20 specialist scene if on track · tune confidence factors | Impact Graph wired into the promise → broken → impact → report flow · scenarios S6, S12 (+S2/S4 if time) · **run the unseen jobs** (outsider wrote them Thu) · draft the video script and deck outline |

**Fri evening join-up 3 = feature freeze:** the full demo runs with one command; Job A from Claude Desktop end to end; scorecard for S1, S5–S9, S11, S12 all pass.

**Fri exit check:** ☐ one-command run on a fresh clone ☐ all MUST features ☐ unseen-job results recorded ☐ cost and latency numbers captured

### Sat 5 Dec: deliverables only
| A | B | C |
|---|---|---|
| README (setup, Claude Desktop config, run, architecture, honesty notes, licence) · repo cleanup · final fresh-clone test | Cost and latency table (models, per-run cost, per-step latency) · README sections on models, confidence and citations · bug fixes only | Deck (8–10 slides) · video script → **record real runs** (keep raw recordings) → edit to under 5 min |
| Everyone: review the video and deck together in the evening | | |

**Sat exit check:** ☐ video under 5:00 ☐ deck 8–10 slides ☐ README complete ☐ repo public, licensed ☐ all checklist items in [11-DELIVERABLES.md](11-DELIVERABLES.md)

### Sun 6 Dec: buffer and submit
- Morning: final fixes, re-record if needed, final fresh-clone test.
- **Submit by midday IST.** Screenshot the confirmation. Don't touch `main` after submitting (or tag `round1-submission`).

## 4. Cut list: what goes first if we slip

Cut in this order (top = first to cut):
1. F-20 specialist scene (S10)
2. S2, S3, S4 scenarios
3. F-18 timeline view (fall back to `get_audit_trail` JSON)
4. F-16 Job C (fall back to Job A plus unseen jobs)
5. F-17 unseen jobs reduced to 3

**Never cut:** MCP, durable core and action keys, approval gate, Promise Ledger with quote check, Impact Graph, citation checker, confidence on every item, README with cost, video, deck.

## 5. Git workflow

- `main` always runs. Work on short branches `a/…`, `b/…`, `c/…`; merge at least at each evening join-up.
- Commit messages: `[A] executor: persist step transitions`.
- Tags: `data-v1` (Wed), `freeze` (Fri night), `round1-submission` (Sun).

## 6. Daily stand-up (10 min, morning)

1. What got done yesterday (against the exit checks)?
2. What's today's join-up target?
3. Blockers or schema changes?
4. API spend so far?
