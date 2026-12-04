# 11: Round 1 Deliverables

Required: **public repo** (working, README, licence) · **video under 5 minutes** · **deck of 8–10 slides** · models plus cost and speed per run (README **and** a slide).

## 0. As built (3 Dec): the recording plan with real commands and numbers

Use this section to record. Sections 1 and 2 below are the original plan, kept for reference.

**Before recording:** `uv sync`; `.env` has a working `XAI_API_KEY` (check with `uv run foreman-llm-check`);
terminal font large; no key, email or real name visible on screen; Claude Desktop connected to Foreman (README).
Do every take on a fresh database. Keep the raw recordings.

| Time | Scene | What to run / show | What the viewer sees (all real output) |
|---|---|---|---|
| 0:00–0:30 | The pain | Title card + the problem in one sentence (mentor quote if you got one) | "A vendor says 'Friday'. Friday passes. Nobody notices, and the switchgear install slips." |
| 0:30–1:10 | Hand-off over MCP | In Claude Desktop: *"Use Foreman to chase every submittal more than a week late, update the log as vendors reply, and tell me which ones put the schedule at risk."* | Grok plans it from the instruction: 5 late submittals, a chase + wait for each, impact ranking, report. Approvals appear: approve them |
| 1:10–1:50 | Promises | `inject_event` a messy Kestrel reply (or show `foreman-demo` output); `get_promises` | Kestrel's "by Friday" is **broken**; the new "early next week" becomes a range 18–20 Jan, confidence 0.75, superseding it. Show the planted paraphrase being **rejected** in the timeline |
| 1:50–2:30 | Consequence | `get_report` (or the demo report) | "Schedule risk #1: SUB-26-05 is on the critical path to MS-HALL1-RFS, with 2 working days of float…", lighting ranked far below (83 days float) |
| 2:30–3:10 | The real crash | `FOREMAN_PACE_SECONDS=3 uv run foreman-run scenarios/S7.json --fresh`, press **Ctrl+C** right after "about to send", then rerun without `--fresh` | Scorecard: 1 email sent, 0 duplicates, "resumed 1", "plans created 1"; the timeline shows "reconciled" or "retried after restart" |
| 3:10–3:40 | Days pass, judgment | `uv run foreman-demo` (or `advance_clock` in Claude Desktop) | Bluefin and Halcyon never answer: round 2 on day 3, **escalated to you** on day 8, no 3rd email. Approvals gate every send |
| 3:40–4:15 | Generality + honesty | Job C (`foreman-run scenarios/live/JOB-C.json --fresh`) or its report; unseen-job table; cost table | Chiller slip: data hall 1 lands **1 working day past target**; super, MEP coordinator and mechanical sub notified after approval. Unseen results incl. failures. Job A live: 21 calls, **$0.125**, 93 s |
| 4:15–4:45 | Close | Roadmap slide | "Foreman: the project engineer that never forgets a promise, ready for Amber to call." |

**Deck (9 slides), with the real content to put on them:**

1. **Title:** Foreman: the project engineer that never forgets a promise · Track 01 · team and division.
2. **Problem:** promises slip quietly; the slip's consequence is found too late. Example chain: SUB-26-05 drawings → fabrication → delivery → switchgear install → energization → data hall 1.
3. **What it does:** plain-English job → Grok plans → code checks every step → acts over simulated days → report; called by Amber over MCP (12 tools).
4. **Promise Ledger:** exact quotes, dates as ranges, lifecycle; live 9/10 exact on planted promises, 0/4 false promises, paraphrase rejected.
5. **Impact Graph:** deterministic critical path; switchgear = risk #1 (2 days float to ready-for-service); chiller slip = 1 day past target; matches 3 hand-checked examples.
6. **Built to be trusted:** approvals for everything irreversible; action keys + real kill test (1 email, 0 duplicates); citation checker; confidence from checks; D-18 follow-up policy; emails only to known contacts; impact notices written by code.
7. **Architecture:** the diagram from the README; "the model proposes, the code decides".
8. **Results and cost:** 13 scenarios pass on a fresh clone; Job C live; unseen-job grades; Job A live 21 calls / $0.125 / 93 s; grok-4.7, prices as of 2 Dec 2026.
9. **Roadmap:** forks, earned autonomy, ChaosBench, real email outbox, live judge-as-vendor at the finale, Track 03 specialists, Procore / P6.
(Optional 10: Data: synthetic Project Alpha; real UFGS section numbers; how it was built.)

## 1. Video script (target 4:45, hard limit under 5:00)

Recorded from **real runs**. Keep the raw recordings. Screen layout: Claude Desktop (left) + terminal or timeline (right).

| Time | Scene | On screen | Voice-over (gist) | Proves |
|---|---|---|---|---|
| 0:00–0:35 | **The pain** | Title card plus a mentor or PM quote | "A vendor says 'Friday'. Friday passes. Nobody notices for 9 days, and the switchgear install slips." | Grounding |
| 0:35–1:05 | **The hand-off** | Claude Desktop (as Amber) calls `submit_job` with Job A; plan appears as JSON or a rendered table | "Amber hands Foreman a job in plain English, over MCP. Foreman plans its own steps." | HR-02, 1.1 |
| 1:05–1:50 | **Promises** | Sim days advance; a teammate types a **messy vendor reply** live (`inject_event`); the Promise Ledger shows the extracted promise with the **exact quote highlighted**, date range, confidence | "Foreman doesn't just log replies. It tracks promises, and every one is tied to the exact words." | F-09, HR-03, HR-04 |
| 1:50–2:30 | **Consequence** | Promise breaks → Impact Graph chain `SUB-26-05 → FAB → DEL → A-2140 → MS-ENERGIZE`, "2–4 days, likely 2", activity IDs; ranking shows a later-but-harmless submittal ranked lower | "It works out what the slip does to the schedule: maths, not guesses, with a range." | F-10, forecasting |
| 2:30–3:10 | **The real crash** | Terminal with pace on; **Ctrl+C mid-send**; restart; audit shows `resumed`, `reconciled`; mailbox shows **exactly one** email; plan not regenerated | "We kill it mid-send. For real. It comes back, resumes the same plan, and the vendor gets one email, not two." | 1.3, T1-03, T1-05 |
| 3:10–3:40 | **Judgment** | Approval request with the draft, reason, sources, confidence; PM approves; S12 shows an invented citation being **blocked** | "Nothing irreversible happens without a person. And if the model ever cites something that doesn't exist, the output is blocked." | T1-01, HR-06 |
| 3:40–4:15 | **Honesty** | Unseen-job results table (pass/partial/fail); Job C clip; scorecard; cost and latency per run; models named | "Jobs it's never seen: here's what it got right, and what it didn't." | T1-04, HR-08 |
| 4:15–4:45 | **Vision** | Roadmap slide; closing line | "Foreman: the project engineer that never forgets a promise, ready for Amber to call." | Story |

**Recording checklist:** ☐ clean DB before each take ☐ pace set ☐ fonts readable (zoom terminal) ☐ no API key visible ☐ no real names, emails or addresses on screen ☐ captions for key moments ☐ final length under 5:00.

## 2. Deck outline (9 slides)

1. **Title:** Foreman: the project engineer that never forgets a promise. Team, division, Track 01.
2. **The problem:** missed promises and unseen consequences; mentor or PM quote; the example chain.
3. **What Foreman does:** a job in plain English → plan → act → wait days → report; called by Amber over MCP.
4. **Promise Ledger:** extraction → quote check → date range → lifecycle; example card.
5. **Impact Graph:** CPM chain plus range; ranking by impact, not lateness.
6. **Built to be trusted:** durable restart (real kill), action keys, approval gate, citation blocking, calculated confidence. Show the scorecard.
7. **Architecture:** the diagram from 05; what is model vs code.
8. **Results and cost:** scenario scorecard, unseen-job results (honest), models used, cost and latency per run.
9. **Roadmap:** forks, Earned Autonomy, ChaosBench, real email outbox, live vendor demo at the finale, Track 03 specialists, Procore and P6.
*(Optional 10: Data and sources: synthetic Project Alpha, UFGS references, how it was built.)*

## 3. README outline

1. **Foreman**: one-line pitch, 30-second GIF or screenshot, link to the video.
2. **What it does**: jobs, Promise Ledger, Impact Graph, durability, approvals.
3. **Quick start**: prerequisites; clone; install; `cp .env.example .env` (add API key); **one run command**; expected output.
4. **Use from Claude Desktop (MCP)**: config snippet; example prompts.
5. **MCP tools reference**: table of tools, inputs and outputs (link to `schemas/`).
6. **How it stays trustworthy**: action tiers and approval gate; action keys and restart; citation checker; confidence model (factors and bands).
7. **Architecture**: diagram; model vs code split.
8. **Models, cost and speed**: model name and ID, cost per Job A run, per-step latency, how measured, date measured.
9. **Results**: scenario scorecard; unseen-job table (pass/partial/fail, notes).
10. **Data**: synthetic Project Alpha statement; sources (UFGS, cited articles); how it was built.
11. **Limitations and honesty notes**: simulated mailbox (real email needs an outbox); working-day calendar simplification; FS links only; what unseen jobs failed.
12. **Roadmap.**
13. **Team and licence** (MIT).

## 4. Final submission checklist

**Eligibility**
- ☐ Division correct (Q-01) ☐ Team of 3 registered ☐ Original work; fresh repo ☐ No confidential data

**Repo**
- ☐ Public (or judges confirmed to have access) ☐ MIT `LICENSE` ☐ `.env.example`, no secrets in history ☐ Fresh-clone test passed (Fri + Sun) ☐ One run command works ☐ MCP server works in Claude Desktop ☐ Tag `round1-submission`

**Requirements evidence** (each shown in README, and ideally in the video)
- ☐ HR-01 JSON output ☐ HR-02 MCP ☐ HR-03 sources on every item ☐ HR-04/05 confidence on every item, human hand-off ☐ HR-06 no invention (citation blocking) ☐ HR-07 README ☐ HR-08 models, cost, speed ☐ HR-09 data sources explained
- ☐ T1-01 approval gate ☐ T1-02 every action and specialist logged ☐ T1-03 restart and resume

**Media**
- ☐ Video under 5:00, uploaded, link works when logged out ☐ Deck 8–10 slides, exported as PDF too ☐ Models and cost slide present

**Submit**
- ☐ Submitted by **Sun 6 Dec midday IST** ☐ Confirmation screenshot saved
