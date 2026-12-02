# 01: The Problem Statement and Our Track Choice

## 1. The hackathon in short

Kaya runs a hackathon to build agents for construction, aimed at its product **Amber**. There are three tracks that together make up "superintelligence for construction":

| Track | Role in Amber | One line |
|---|---|---|
| **01: Amber General Intelligence (AGI)** | Breadth | One general agent that takes any job and carries it through to the end, over days |
| **02: Contextual Intelligence** | Awareness | Knowing what is physically happening on site (camera, voice), joined with what the systems know |
| **03: Vertical Agents** | Depth | World-class procurement specialists (bid leveling, compliance, lead times…) that Amber calls on |

**Divisions:** Students and Professionals, decided by team membership, not by track. Same tracks, same criteria, ranked separately, **$1,500 prize per division**.

**Rounds:**
- **Round 1:** submission of the repo plus a **video under 5 minutes** plus a **deck of 8–10 slides**. Closes **Sun 6 Dec 2026** (confirm the exact time and zone on Devpost). Mentors from Kaya hold office hours during Round 1.
- **Finale:** in **Mumbai** (live demo).

---

## 2. Rules for every entry (from the brief)

Every entry, in every track, must:

1. Return **structured output** (e.g. JSON), not only free text.
2. Be **callable by another agent**: run as an **MCP server**.
3. **Show its sources for every answer**: document, page, row, photo, recording or website.
4. Give a **confidence score** with each answer, and **hand off to a human when unsure** instead of guessing.
5. **Never make things up.** Invented vendors, products, model numbers or sources are heavily penalized.
6. Be **easy to run**, with a README and simple setup.
7. **Name the AI models used**, with rough **cost and response time per run**.

Data rules: use public sources or sample data you create yourselves; cite where it came from; **no confidential client data**; explain how any dataset was built.

"Go deeper than an API call" (what wins): long-running plans and memory · tool use with every step logged · multimodal understanding · document understanding · forecasting with honest ranges · linking records across systems.

---

## 3. Track 01 in detail (our track)

**Challenge:** build *Amber Computer*, a general-purpose agent for construction ("Devin, but for construction"). Give it a job in plain English; it plans, pulls context, uses tools, and carries the work through over many steps and days. It should handle jobs it was never built for.

**Extra rules for Track 01 (the agent takes actions, not just answers):**
- **Asks a human before anything that can't be undone.**
- **Logs every action it takes and every specialist it calls.**
- **Keeps its own record of where each job stands**, so it can pick up after a restart.

**Directions listed in the brief:** handling the unexpected job · finding the right context (and noticing what's missing) · planning and adapting over weeks · working with specialists (and when they're wrong or disagree) · staying with the job across days, failures and restarts · knowing when to ask.

**What they're looking for:** *an agent that handles more than one kind of job, grounded in real construction work, with good judgment and a clear trail a project manager can follow.*

### The three sub-challenges

| Sub-challenge | Input | Output | "Good looks like" | Our coverage |
|---|---|---|---|---|
| **1.1 Any job, end to end** | Plain-English job (e.g. *"Chase every submittal more than a week late, update the log as vendors reply, and tell me which ones put the schedule at risk"*) plus access to mailbox, files, schedule, tools | Job done: emails sent (with approval), records updated, short report, log of every step | Hand it a new kind of job without rebuilding; works out the steps; asks before anything irreversible; shows where every decision came from | **Main framing.** Job A is exactly this example. Job C plus unseen jobs show generality |
| **1.2 The conductor** | A big goal (e.g. *"Get the 480 V switchgear package ordered by 2027-03-15 within budget X"*) plus specialist agents | Plan, which specialist did each step, how outputs were checked and combined, final result | Right work to the right specialist; disagreements caught, not passed on; traceable result | **Reduced to one scene** (Could tier): a mock specialist contradicts a vendor quote and Foreman catches it |
| **1.3 Work that takes days** | Multi-step job plus a stream of events over simulated days: late replies, slipping dates, missing docs, failing tools, stop and restart | Updated plan and actions at each point, plus saved state | Recovers on its own where it can; **never does the same thing twice**; resumes correctly after restart; trail a PM can follow | **Core engine.** Simulated clock, scenarios, durable state, action keys, real kill on camera |

---

## 4. How we evaluated the three tracks

| | Track 01 (AGI) | Track 02 (Site context) | Track 03 (Specialists) |
|---|---|---|---|
| Scope clarity | Medium (1.3 very clear) | Low (open-ended) | High |
| Mock data burden | Low–medium | **High** (photos, drawings, recordings, POs) | Medium |
| Demo impact | Medium–high | **Highest** | Medium |
| Hallucination-penalty exposure | **Low** (mostly engineering) | Medium–high (vision misreads) | **High** (vendor and product discovery) |
| Expected crowding | **Highest** ("Devin for X" is obvious) | Lowest | Medium |
| Domain knowledge needed | Low | Medium | **High** (procurement and MEP) |
| Skills needed | Backend, systems | CV, speech, mobile, backend | Document parsing, LLM evaluation, domain |

### Why Track 01

1. **Engineering quality shows most and depends least on the model.** A restart that resumes with no duplicate email is concrete proof that judges can see.
2. It maps onto nearly every "go deeper" criterion: long-running plans and memory, logged tool use, forecasting with ranges (Impact Graph), linking records (submittal ↔ PO ↔ schedule).
3. It avoids the two biggest traps: a large mock-data build (Track 02) and the hallucination penalty on discovery agents (Track 03).
4. **The crowding risk** is real but beatable: most teams will build a chatbot with a planner. Few will build a durable runtime, and nobody else will have the Promise Ledger and the Impact Graph. See [02-PRODUCT-VISION.md](02-PRODUCT-VISION.md).

**When we'd have picked differently:** Track 02 if the team had strong CV and mobile skills; Track 03 if someone had procurement domain knowledge or a GPU for the private-deployment option.

---

## 5. Eligibility checklist

- [x] Not a solo entry (team of 3).
- [ ] **Division confirmed:** if *any* member is a working professional → Professionals division; otherwise Students. **Confirm today.**
- [ ] Only original work built during the hackathon (fresh repo created during the event).
- [ ] No confidential client data; all project data synthetic or public and cited.
- [ ] Repo public (or judges confirmed to have access), with a license.
- [ ] Working repo at submission. **A submission without a working repo is ineligible.**
