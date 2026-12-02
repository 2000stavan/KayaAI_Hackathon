# Foreman: Project Documentation Index

> **Foreman** (working name) is our entry for the **Kaya AI Hackathon, Track 01: Amber General Intelligence (AGI)**.
> One line: *the construction agent that never forgets a promise.* It reads every message for commitments, knows what each one holds up on the schedule, chases the ones that matter, asks before anything it can't undo, survives restarts without repeating itself, and cites a source for every claim.

**Status:** planning complete, no code written yet.
**Today:** Wed 2 Dec 2026. **Round 1 closes:** Sun 6 Dec 2026. Exact time and time zone still to be confirmed on Devpost. **We submit by Sunday midday IST regardless.**
**Team:** 3 people (roles A / B / C, see [09-DEVELOPMENT-PLAN.md](09-DEVELOPMENT-PLAN.md)).

---

## How to use these docs

These files hold **the full context of every decision made during planning**, so nobody (teammates, or Claude Code sessions) has to re-derive it. If something isn't written here, it hasn't been decided. Add it to [10-RISKS-AND-DECISIONS.md](10-RISKS-AND-DECISIONS.md) before building it.

| # | File | What it holds | Read it when |
|---|---|---|---|
| 01 | [01-PROBLEM-AND-TRACK.md](01-PROBLEM-AND-TRACK.md) | The hackathon brief, all 3 tracks evaluated, why we picked Track 01, eligibility | You need the "why" |
| 02 | [02-PRODUCT-VISION.md](02-PRODUCT-VISION.md) | The pitch, the story, what makes us different, what competitors will build | Before writing any pitch, deck or video |
| 03 | [03-REQUIREMENTS.md](03-REQUIREMENTS.md) | Every requirement (hackathon rules, functional, non-functional) with IDs | Before building anything; to check nothing is missed |
| 04 | [04-FEATURES.md](04-FEATURES.md) | Every feature, its priority tier, behaviour and acceptance criteria | When picking up a task |
| 05 | [05-ARCHITECTURE.md](05-ARCHITECTURE.md) | Components, data flow, durability design, approval gate, confidence model, MCP tools | Before writing code in any component |
| 06 | [06-DATA-MODEL.md](06-DATA-MODEL.md) | The **shared JSON formats** (job, step, action, promise, citation, event, impact, confidence) and database tables | Every time you produce or consume data |
| 07 | [07-MOCK-DATA.md](07-MOCK-DATA.md) | The Project Alpha dataset spec, sizes, sources, how we build it | Building or changing the dataset |
| 08 | [08-SCENARIOS-AND-TESTING.md](08-SCENARIOS-AND-TESTING.md) | Event scenarios, unseen-job tests, scorecard, test plan | Testing; recording the demo |
| 09 | [09-DEVELOPMENT-PLAN.md](09-DEVELOPMENT-PLAN.md) | The 4-day schedule, roles, daily checkpoints, integration rules | Every morning and evening |
| 10 | [10-RISKS-AND-DECISIONS.md](10-RISKS-AND-DECISIONS.md) | Risk register, decision log, open questions | When something changes or goes wrong |
| 11 | [11-DELIVERABLES.md](11-DELIVERABLES.md) | Video script, slide deck outline, README outline, submission checklist | Saturday (and whenever planning the demo) |

The repo root also has a [CLAUDE.md](../CLAUDE.md) that gives Claude Code sessions the short version and the hard rules.

---

## The plan on one page

**What we're building:** a general-purpose construction agent exposed as an **MCP server**. You give it a job in plain English. It plans the steps, acts through tools on a simulated project (mailbox, submittal log, schedule, purchase orders), waits across simulated days, and reports back with sources and confidence for every item.

**Our two differentiators (Must ship):**
1. **Promise Ledger:** pulls commitments out of every message ("we'll send it by Friday") with an exact quote, turns them into tracked obligations, and detects when one is broken.
2. **Impact Graph:** a deterministic critical-path calculation that shows what a slipped promise does downstream (submittal → fabrication → delivery → install → milestone), as a **range** with activity IDs cited.

**Our credibility features (Must ship):**
- Durable state in a local database. **A real kill (Ctrl+C) mid-step → restart → resumes its plan with no duplicate action.**
- Approval gate: anything irreversible (external email, purchase order) waits for a person.
- Citation checker that **blocks** any output citing something that doesn't exist.
- Confidence on **every** output item, calculated from checks the code actually ran rather than the model's opinion of itself.

**What we're NOT building for Round 1 (roadmap slide only):** what-if forks, Earned Autonomy, a public benchmark, a full dashboard, real email, live judge-as-vendor demo (saved for the Mumbai finale).

**Round 1 deliverables:** public repo (MIT license, one run command, README with models, cost and speed), video under 5 minutes, deck of 8–10 slides.

---

## Glossary

| Term | Meaning |
|---|---|
| **Amber** | Kaya's construction AI. Our agent is built to be called by Amber. |
| **Foreman** | Our agent (working name). |
| **Job** | A plain-English task given to Foreman, e.g. "chase every late submittal". |
| **Step** | One unit of a job's plan (e.g. "email vendor X about submittal 26-05"). |
| **Action** | One tool call that changes something (send email, update log row). Has an **action key**. |
| **Action key** | A deterministic ID for an action; the mail service refuses a second action with the same key. This is how we never send twice. |
| **Action tier** | T0 read / T1 reversible write / T2 irreversible. T2 always needs human approval. |
| **Promise** | A commitment extracted from a message: who promised what, to whom, by when, with an exact quote. |
| **Promise Ledger** | The table of all promises and their status (open, kept, broken, at risk…). |
| **Impact Graph** | Submittals, deliveries and schedule activities linked as a dependency graph; we run critical-path maths over it. |
| **CPM** | Critical Path Method: forward and backward pass over activity durations and dependencies to get dates and float. |
| **Float** | How many days an activity can slip before it delays the project milestone. |
| **Submittal** | Documents a vendor or subcontractor sends for approval (shop drawings, datasheets) before fabricating or installing. |
| **Simulated clock** | Foreman's "today". Scenarios move it forward to simulate weeks in minutes. |
| **Scenario** | A scripted timeline of events (late replies, tool failures, date slips) used to test and demo. |
| **Citation / source** | A pointer to where a claim came from: email message ID plus quote, file plus row, schedule activity ID. |
| **MCP** | Model Context Protocol, the standard way another agent (Amber, Claude Desktop) calls our tools. |
| **Project Alpha** | Our fictional data center project dataset. |
