# 11: Round 1 Deliverables

Required: **public repo** (working, README, licence) · **video under 5 minutes** · **deck of 8–10 slides** · models plus cost and speed per run (README **and** a slide).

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
