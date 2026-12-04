# Foreman

**The construction agent that never forgets a promise.**
Kaya AI Hackathon · Track 01: Amber General Intelligence · an MCP server that Amber (or Claude Desktop) can call.

Construction jobs rarely fail because a task was forgotten. They fail because a promise slips quietly
("we'll have the drawings to you by Friday"), and nobody works out what that slip does downstream until the
switchgear install, then energization, then the data hall moves. Foreman takes a job in plain English,
plans it, works it over simulated days, tracks every promise vendors make, calculates what each slip does to
the schedule, asks a person before anything that can't be undone, and survives being killed mid-task without
ever doing the same thing twice. Every answer cites its source and carries a confidence score.

> All companies, people, emails, prices and model numbers in this repo are **fictional** (see [Data](#data)).

---

## What it does

| | |
|---|---|
| **Any job, in plain English** | "Chase every submittal more than a week late, update the log as vendors reply, and tell me which ones put the schedule at risk." Grok plans the steps from a snapshot of real project records; the code checks every step (registered tools only, real IDs only, real contacts only) before anything runs. |
| **Promise Ledger** | Every email is read for commitments: who promised what, to whom, by when, as an **exact quote**. Vague dates become ranges ("early next week" → Mon–Wed). Promises are tracked every day: open → at risk → broken, or kept, and a newer promise supersedes the old one. A quote that isn't in the email word for word is rejected. |
| **Impact Graph** | A deterministic critical-path calculation over the schedule plus each submittal's review → fabrication → delivery chain. It answers "what does this slip do to energization?" as a **range** (min / likely / max) against the milestone's target, with the driving path cited activity by activity. No model involved. |
| **Works over days** | Waits for replies on a simulated clock. If nobody replies, a fixed company policy (D-18) chases again after 3 working days, and after 2 chases escalates to a person instead of nagging. Broken promises, incomplete documents, price changes and schedule changes all change what happens next. |
| **Conductor for specialists** | When a step needs expertise Foreman doesn't have, it hands it to a specialist (described by what it takes in and returns): a lead-time specialist and a spec-compliance specialist (both mocks on labelled synthetic reference data, swappable for real vertical agents). Every answer is schema-checked, citation-checked and cross-checked against the records; a disagreement is flagged with both sides cited and goes to a person instead of being passed on. Every call is logged. |
| **Asks before the irreversible** | Emails, notifications and purchase orders always wait for approval (approve / reject / edit). The model can ask for more caution, never less. |
| **Never does it twice** | Each external action has a deterministic key; a real `kill -9` between "about to send" and "sent" resumes with exactly one email. The plan is reloaded, never re-planned, after a restart. |
| **Shows its work** | Every report line has sources (email + quote, record, activity, calculation) that a checker verifies before you see it, a confidence score from checks the code actually ran, and an audit trail you can replay day by day. |

---

## Quick start

Needs **Python 3.11+** and **[uv](https://docs.astral.sh/uv/)** (`pip install uv` also works).

```bash
git clone https://github.com/2000stavan/KayaAI_Hackathon.git
cd KayaAI_Hackathon
uv sync
```

**1. See it work, offline (no API key, under a second):**

```bash
uv run foreman-demo
```

Runs Job A end to end over 8 simulated days: 5 late submittals chased (one rerouted to an out-of-office
contact's delegate), a soft promise from Kestrel, two vendors who deliver (their log entries update), two who
never answer (chased again, then escalated to you), and the switchgear ranked schedule risk #1. It prints the
scorecard and the report, and writes `demo_timeline.html`. Offline, the plan is scripted and the seed mailbox's
promises come from a clearly labelled hand-written stand-in, so no model is needed.

**2. Run the tests (192, all offline with a fake model):**

```bash
uv run pytest
```

**3. Use the live model (xAI Grok).** Copy the template and put your key after `XAI_API_KEY=` in `.env`
(the file is git-ignored):

```bash
cp .env.example .env
```

```bash
uv run foreman-llm-check
```

```bash
uv run foreman-demo --live
```

`foreman-llm-check` makes one small call (about $0.004). `--live` lets Grok plan Job A from the instruction
alone and read every email for promises (about $0.13, about 90 s).

**Same model through OpenRouter:** instead of an xAI key, set `FOREMAN_PROVIDER=openai_compatible`,
`FOREMAN_BASE_URL=https://openrouter.ai/api/v1`, `FOREMAN_MODEL=x-ai/grok-4.7` and `FOREMAN_API_KEY=<OpenRouter key>`
(see `.env.example`). Same model and price; verified on 3 Dec 2026 with live Job A ($0.13, 21 calls, same result).

### Other commands

| Command | What it does |
|---|---|
| `uv run foreman-run scenarios/S7.json --fresh` | Run one scenario and print its scorecard. Run it again without `--fresh` to resume after a kill |
| `FOREMAN_PACE_SECONDS=3 uv run foreman-run scenarios/S7.json --fresh` | Slow it down so you can press Ctrl+C mid-send, then rerun without `--fresh` |
| `uv run foreman-demo --pace 2` / `--resume` | Same for the demo |
| `uv run foreman-timeline --db demo.db --job JOB-0001 [--until 2027-01-14] [--html t.html]` | What Foreman knew, day by day |
| `uv run foreman-unseen scenarios/unseen/jobs.json` | Run jobs written by someone outside the team, once each (live model) |
| `uv run foreman-dashboard [--db demo.db]` | **Live PM dashboard** at http://127.0.0.1:8765: what needs you, schedule risk, the plan, promises with their quotes, specialists, mail and activity. After a restart a **Restarted** badge shows what was recovered (already sent: not sent again; interrupted: sent once with the same key) and recounts every external action from the records. Read-only (never runs a step), refreshes itself as things happen. `--html page.html` writes a snapshot instead |
| `uv run foreman-mail test` / `status` / `poll` | **Real email round trip** (optional): send a test email, show the outbox, read replies. See below |
| `uv run foreman-load --check` | Validate the dataset's cross-references |
| `uv run foreman-mcp` | Start the MCP server (stdio) |

---

## Use from Claude Desktop (MCP)

Add this to Claude Desktop's config file, with your clone's absolute path, then fully restart Claude Desktop.

| OS | Config file |
|---|---|
| macOS | `~/Library/Application Support/Claude/claude_desktop_config.json` |
| Windows | `%APPDATA%\Claude\claude_desktop_config.json` |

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

- If Claude Desktop can't find `uv`, use its full path as `"command"` (`which uv` on macOS, `where uv` on Windows).
  On Windows write paths with forward slashes or escaped backslashes.
- The key is read from the repo's `.env`; it doesn't go in this config. Without a key, `submit_job` needs a `plan`.
- State is kept in `foreman.db` in the repo (set `FOREMAN_DB` to change it), so jobs survive restarts.
- Backup client: `npx @modelcontextprotocol/inspector uv --directory /ABSOLUTE/PATH/TO/KayaAI_Hackathon run foreman-mcp`

Try: *"Use Foreman to chase every submittal more than a week late and tell me which ones put the schedule at
risk."* Then: list pending approvals, approve them, advance the clock 3 days, and get the report.

### MCP tools

| Tool | Does |
|---|---|
| `submit_job(instruction, plan?)` | Plan (model) or accept a scripted plan; returns the job and its steps |
| `get_job_status(job_id)` | Steps, waits, pending approvals, simulated date |
| `list_pending_approvals(job_id?)` | Irreversible actions waiting for a person, with the full draft, reason, sources, confidence |
| `decide_approval(approval_id, approve \| reject \| edit, edited_payload?, note?)` | Only way anything irreversible happens |
| `get_report(job_id, reword_with_model?)` | Lines with sources and confidence, actions, approvals, promises, flags, model cost |
| `get_promises(job_id?, status?)` | Promise Ledger entries with their exact quotes |
| `get_impact(entity_id? \| promise_id?, slip_days?)` | Critical-path impact against each milestone target, with the chain |
| `get_audit_trail(job_id, since_day?, until_day?)` | Everything that happened, in order; `until_day` = what it knew then |
| `advance_clock(days)` | Move simulated time; waits, promises, follow-ups and retries are processed each day |
| `inject_event(event)` | Feed in your own vendor reply, schedule change, PO change, document, outage |
| `get_world_state(what)` | Read submittals, schedule, mailbox, POs, vendors, promises, or `specialists` (what each specialist takes in, returns, and how its answers are checked) |
| `cancel_job(job_id)` | Withdraw pending approvals; nothing already sent is undone |

Every response is JSON validated against [`schemas/foreman.schema.json`](schemas/foreman.schema.json) before it's
returned. Mistakes a caller can fix (unknown ID, bad argument) come back as clear errors.

---

## How it stays trustworthy

**The model proposes; the code decides.** Grok writes goals, plans, plan changes, promise candidates and report
wording. Code decides everything that has to be right every time:

| Guarantee | How |
|---|---|
| Nothing irreversible without a person | Tier policy in code: T0 read, T1 reversible (old value kept), T2 irreversible (email, notification, PO) always needs approval. The model can raise a tier, never lower it. A T1 change with confidence below 0.5 also needs approval |
| No invented IDs, people or tools | Every plan step is checked: registered tools only, earlier dependencies only, every ID must exist, every email address must be in the contact list. Failing plans go back to the model once with the errors, then the job is refused rather than guessed |
| No invented quotes | A promise is stored only if its quote is in the email word for word (case and spacing aside) |
| No invented citations | Every report line's sources are checked (10 source types, including word-for-word quotes from documents) before it's shown; failures are removed and flagged. The model can reword facts by ID but can't add any |
| No invented numbers in messages | Impact notices are written by code from the Impact Graph at send time (D-21) |
| Exactly-once actions | `intended` → send with a deterministic action key → `confirmed`, each its own commit; the mail service refuses a repeated key; `resume()` reconciles anything half-done |
| Predictable follow-ups | Timings come from one policy table (D-18): chase round 2 after 3 working days, escalate after round 2; an open promise moves the deadline, a broken one ends the wait early |
| Specialists checked, not trusted | A specialist's answer is rejected if it breaks its output schema (e.g. P10 > P50) or cites anything that isn't there word for word. Its answer is then compared with the records: Kestrel quoted 32 weeks, the lead-time specialist says 36-56, so both are shown and a person decides |
| Honest confidence | Calculated from checks, with a `basis` you can read. Promises: quote verbatim (required), exact date 1.0 / range 0.75 / no date 0.4, linked by ID 1.0 / by vendor and description 0.8 / unlinked 0.4, known sender 1.0 / unknown 0.7. Score = product. ≥ 0.80 high, 0.50–0.79 medium (flagged), < 0.50 goes to a person |

**Honesty note:** the mailbox is simulated inside the same database, and duplicates are blocked by action keys at
that boundary. **Real email is optional** (below): approved emails are also sent for real through an outbox row that
commits with the send. A crash between SMTP accepting a message and the outbox being marked sent can send it twice;
both copies carry the same Message-ID (from the action key), so the mailbox can drop the copy. That is at-least-once
with a dedupe key, not exactly-once.

### Real email round trip (optional)

Off unless `FOREMAN_REAL_EMAIL_TO`, `FOREMAN_SMTP_USER` and `FOREMAN_SMTP_PASSWORD` are set in `.env` (a test Gmail
with an app password works). Then every approved email is **also** sent for real, but **only ever to
`FOREMAN_REAL_EMAIL_TO`**, never to the fictional vendor address; the body says who it was meant for. Reply to it
from your phone as the vendor: `advance_clock` (or `uv run foreman-mail poll`) reads replies that answer one of
Foreman's own emails, ignores everything else in the inbox, and feeds each in as that vendor's email, so its promise
is extracted and the plan carries on. `uv run foreman-mail test` checks the settings. Real email only ever goes out from the MCP server
(the live demo) and `foreman-mail`: tests, scenario runs and `foreman-demo` stay offline even with these settings in `.env`.

---

## Architecture

```
 Amber / Claude Desktop ──MCP──▶  MCP server (12 tools, schema-checked, one call at a time)
                                        │
            ┌───────────────────────────┼────────────────────────────────┐
            ▼                           ▼                                ▼
   Agent layer (model)          Durable engine (code)              Trust layer (code)
   intake · planner ·           step state machine · approval      citation checker ·
   replanner · report wording   gate · action keys · waits +       confidence · tier policy
   · promise extraction         D-18 policy · retries · events ·
        │  proposes             simulated days · resume()
        ▼                               │
   code checks every step               ▼
                         Promise Ledger · Impact Graph (CPM) · simulated world
                         (mail service, submittal log, schedule, POs, vendors)
                                        │
                                  SQLite (state + append-only audit log)
```

Code lives in [`foreman/`](foreman): `engine/` (executor, agent, report, model layer), `promises/`, `impact/`,
`trust/`, `world/`, `sim/` (clock, runner, demo, timeline, unseen runner), `store/`. The full design is in
[`docs/`](docs) (start at [`docs/00-INDEX.md`](docs/00-INDEX.md)); the build log is [`TASKS.md`](TASKS.md).

---

## Models, cost and speed

| | |
|---|---|
| Provider | xAI Grok (decision D-20), via the official `openai` SDK's Responses API at `https://api.x.ai/v1`, strict JSON-schema output |
| Model | `grok-4.7`, reasoning effort `low` (configurable: `FOREMAN_MODEL`, `FOREMAN_REASONING_EFFORT`) |
| Prices used | $2.00 per 1M input tokens, $0.50 cached, $6.00 output (prompts under 200k tokens), from docs.grok.com/docs/models, read 2 Dec 2026 |

Measured on 3 Dec 2026 (every call is logged with tokens, latency and cost; see `model_called` in the audit log):

| Run | Model calls | Tokens (in / out) | Cost | Time |
|---|---|---|---|---|
| `foreman-llm-check` (one email) | 1 | 1,761 / 287 | $0.0035 | 2.9 s |
| **Job A live** (plan + read 19 emails over 8 days) | 21 | 55,059 / 10,394 | **$0.125** | 93 s total |
|  ↳ intake | 1 | 9,315 / 939 | $0.023 | 8.8 s |
|  ↳ planning | 1 | 10,550 / 3,456 | $0.040 | 27.2 s |
|  ↳ promise extraction, per email | 19 | ~1,850 / ~315 each | ~$0.0033 each | 2.9 s avg (6.6 s max) |
| Job C live: intake + plan | 2 | 19,918 / 4,290 | $0.062 | 44 s |
| Other jobs (practice set): intake + plan + report wording | 3 each | | $0.04–$0.075 each | 22–51 s |
| Offline demo, tests | 0 | | $0 | < 1 s demo, ~10 s for 192 tests |

Output tokens include Grok's reasoning tokens (7,644 of the 10,394 in Job A). The deterministic parts (CPM,
policy, checks, the durable engine) cost nothing and take milliseconds.

---

## Results

**Scenarios** (each a scripted stream of events over simulated days; `uv run foreman-run scenarios/<name>.json --fresh`).
All pass on a fresh clone: 0 duplicate external actions and 0 irreversible actions without approval in every one.

| Scenario | What it shows |
|---|---|
| S1 Slow reply | Reply before the deadline: one chase, no second |
| S1-escalate | No reply: chase Mon, round 2 Thu, escalate to a person the next Tue, never a 3rd email |
| S2 Out of office | Chase goes to the out-of-office contact's named delegate |
| S3 Approver unavailable | Nothing irreversible leaves until the PM is back |
| S4 Price change | An 8% price rise is flagged for review, never accepted automatically |
| S5 Missing document | Drawings arrive without the bus bracing calculation; Foreman asks for exactly that, then waits again |
| S6 Tool failure | Mail server fails 3 times: blocked, retried the next working day, one email in total |
| S7 Kill mid-send | Process killed between "about to send" and "sent" (also tested with a real external `kill -9`): exactly one email after restart, plan not regenerated |
| S8 Duplicate event | Same vendor reply delivered twice, processed once |
| S9 Date slip | Switchgear install grows 4 days: the report now says the switchgear is 2 working days *behind* the target |
| S10 Conductor | "Before we rely on the switchgear package…": the lead-time and spec-compliance specialists are called and checked. Kestrel's 32-week quote is faster than the specialist's 36-56 weeks: flagged as a conflict with both sides cited. The quote leaves short-circuit bracing "to be confirmed": an open item for a person. The Impact Graph shows PO-118 still has 2 days of float |
| S11 Soft promise | "Early next week" becomes a date range with medium confidence and supersedes the broken "by Friday" |
| DEMO-A | Job A end to end (above) |
| JOB-C (live) | "The chiller delivery slipped two weeks…": Grok plans it with no job-specific code; data hall 1 lands 1 working day past target (matches the hand-checked answer); the PM, superintendent, MEP coordinator and mechanical subcontractor are notified after approval |

**Promise extraction, live on Grok** against 10 planted promises in the seed mailbox: **9/10 exact** (quote,
date or range, linked item), **0/4** must-not-extract sentences picked up, 0 quotes rejected. The miss is our own
promise with no item ID in the email: it's left unlinked with low confidence and goes to a person.

**Impact Graph** reproduces all 3 hand-checked worked examples exactly
([`data/project_alpha/expected/impact_examples.json`](data/project_alpha/expected/impact_examples.json)).

**Unseen jobs:** run once, unmodified, from a file written by someone outside the team
([`scenarios/unseen/`](scenarios/unseen)). *Results and grades (pass / partial / fail) go here when run.*
A team-written practice set (labelled as such) is in `scenarios/unseen/practice_results.md`.

---

## Data

**Project Alpha is a fully synthetic dataset** created by the team for this hackathon: a fictional 12 MW data
center with 25 schedule activities, 15 submittals, 6 purchase orders, 8 vendors, 14 contacts and 16 seed emails.
Vendors, people, emails, prices, model numbers and the quote are fictional, and every vendor name says so.
**Specification section numbers and titles are real**, from the public UFGS library on WBDG
(https://www.wbdg.org/dod/ufgs), checked on 2 Dec 2026; the requirement summaries beside them are our own and
labelled synthetic. Lead times and prices are synthetic and not market data, and so is the specialists' reference data
(`data/project_alpha/specialists/`). No confidential or client data is
used. Details: [`data/project_alpha/docs/sources.md`](data/project_alpha/docs/sources.md) and
[`docs/07-MOCK-DATA.md`](docs/07-MOCK-DATA.md). `foreman-load --check` validates every cross-reference.

`data/project_alpha/recorded/promise_extractions.json` is a **hand-written stand-in for model output**, used for
offline runs and tests. It is not a recording of a real model run, and says so.

---

## Limitations

- The mailbox, portal and PO system are simulated (exactly-once is enforced at a simulated mail boundary). Real
  email is optional and goes to one test inbox only; it is at-least-once with a dedupe Message-ID.
- The schedule uses working days (Mon–Fri, no holidays) and finish-to-start links only. Activity progress isn't
  re-statused as the simulation runs; instead each report works out, in code, how late every item still waiting to
  arrive now is (from the vendor's latest live promise window, or "still not here today" when the promise broke) and
  pushes that slip through the critical path, saying how far each milestone moves because of that item.
- A vendor reply only updates the submittal log when it arrives as a document; reading status out of free-text
  replies is not built.
- Only running jobs get automatic follow-ups for a broken promise; a finished job reports it instead.
- Live model runs are not perfectly repeatable; the offline demo and all tests are.
- The two specialists are mocks that answer from small reference files labelled SYNTHETIC (not market data). They
  show the hand-off and the checks; a real vertical agent would replace `run` in `foreman/specialists.py`.

## Roadmap

What-if forks ("what if the vendor had said 6 weeks?") · Earned autonomy (stop asking about actions the PM always
approves; never for purchase orders) · ChaosBench (publish the scenarios as an open benchmark) · exactly-once
real email (today it is at-least-once with a dedupe Message-ID) and real vendor addresses · Track 03 specialists
over MCP · Procore, Primavera P6 and Outlook connectors.

---

Built for the Kaya AI Hackathon. Licence: [MIT](LICENSE).
