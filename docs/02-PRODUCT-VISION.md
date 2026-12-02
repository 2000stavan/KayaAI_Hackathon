# 02: Product Vision and Differentiation

## 1. The pitch

> **Foreman: the project engineer that never forgets a promise.**
> It reads every message for commitments, knows what each one holds up on the schedule, chases the ones that matter, and asks before anything it can't undo. Kill it mid-task and restart it: it picks up exactly where it left off, never does anything twice, and can show exactly why it did what it did.

## 2. The insight behind it

Construction projects don't fail because tasks are forgotten. **They fail because promises slip quietly, and nobody works out what the slip does downstream.**

> "We'll have the revised shop drawings to you by Friday." Friday passes. Nobody notices for 9 days. That submittal gated fabrication, which gated delivery, which gated a crane booking.

Every project engineer knows this. It's also exactly the territory of Kaya's Amber (procurement, submittals, deliveries, schedule). So Foreman is framed around **obligations and their consequences**, not "an agent that does tasks".

**Validation to do (Wed/Thu):** ask Kaya mentors in office hours:
1. *"Are missed vendor promises a real pain for your customers?"*
2. *"What would make you trust an agent to chase vendors on its own?"*
Their answer (paraphrased, with permission) becomes the opening line of the video.

## 3. What other Track 01 teams will build (and why we're different)

| Typical entry | Why it's weak | What Foreman does instead |
|---|---|---|
| Chat box with a planner built on an agent framework and mock tools | Looks like every other entry; judges see it 20 times | We never lead with chat. We lead with the Promise Ledger, the impact chain and the real restart |
| "Submittal chaser" that sends emails and prints a summary | Reacts to tasks, ignores what was promised | Tracks **promises** with exact quotes, detects broken ones, chases what matters |
| Model guesses "which items are at risk" | Unprovable; a hallucination risk | **Deterministic critical-path maths** with activity IDs and a range |
| JSON log called an "audit trail" | Not readable by a PM | Every step and decision logged with reason, sources and confidence, plus a "what Foreman knew on day N" view |
| Demo runs once in a straight line | Proves nothing about durability | A real Ctrl+C mid-step, restart, plan resumes, exactly one email |
| Confidence = model's self-rating | Judges won't trust it | Confidence **calculated from checks** (quote verified? date exact? chain complete?) |

## 4. Our differentiators

### Must ship (Round 1)
1. **Promise Ledger:** every incoming message is mined for commitments: promisor, promisee, deliverable, due date (or **range** for vague promises), and the **exact quote**, checked by code. Broken promises are detected on the simulated clock and trigger follow-ups. It tracks our side's promises too.
2. **Impact Graph:** submittal → approval → fabrication lead time → delivery → install activity → float → milestone. When a promise slips, it propagates the slip and outputs, e.g., *"Energization at risk 3–5 days (P50 4); chain: SUB-26-05 → PO-118 → A-2140 → MS-ENERGIZE."* All deterministic and cited.
3. **Real durability:** a kill and restart resumes the plan with no duplicate actions, enforced by **action keys at the mail boundary**.
4. **Approval gate:** irreversible actions (T2) always wait for a person, with the draft, the reasoning and the sources.
5. **Citation checker that blocks:** any output item that cites something nonexistent, or quotes text not in the source, is removed and flagged.
6. **Calculated confidence** on every output item.

### Should ship
7. **Generality evidence:** a second job type (chiller slip) plus 5 unseen jobs written by someone outside the team, with honest pass, partial and fail results published.
8. **Timeline view:** "what Foreman knew on day N" (read-only view of the audit log).

### Could ship
9. **Specialist disagreement scene (1.2):** a mock lead-time specialist says 20 weeks while the vendor quote says 32; Foreman flags the conflict instead of passing it on.

### Roadmap (slide only, not built for Round 1)
- **What-if forks:** fork a job at day N with a different event and replay.
- **Earned Autonomy:** track approvals per action type; offer to stop asking after N approvals with no edits; learn rules from PM edits ("always CC the site super on electrical").
- **ChaosBench:** publish our scenarios as an open benchmark.
- **Full PM dashboard.**
- **Real email** with a transactional outbox and a send that's safe to repeat.
- **Live judge-as-vendor demo** (for the Mumbai finale): a judge replies to Foreman from their own phone.
- More specialists (Track 03 style) and real integrations (Procore, Primavera P6, Outlook).

## 5. Story arc (used in video and deck)

1. **Pain:** a missed promise nobody noticed (mentor quote if possible).
2. **Hand-off:** Amber (Claude Desktop over MCP) gives Foreman a plain-English job.
3. **Understanding:** Foreman plans, chases, and pulls promises out of replies with exact quotes.
4. **Consequence:** Foreman shows the slip's impact chain with a range.
5. **Reliability:** a real kill and restart; it resumes, with no duplicates.
6. **Judgment:** it asks before anything irreversible; every claim cited; confidence on everything.
7. **Honesty:** results on unseen jobs, what it can't do yet, cost and speed per run.
8. **Vision:** roadmap toward Amber.

## 6. Principles we don't break

- **Never invent.** All vendors and projects are fictional *and labelled fictional*; real datasheets and specs are only cited as reference documents.
- **Deterministic where possible.** Dates, critical-path maths, deduplication, policy and citation checks are code, not model output.
- **The model proposes, the code decides.** The model can raise an action's tier ("needs approval") but can never lower it.
- **Honest claims.** README states the limits (simulated mailbox; real email needs an outbox, which is on the roadmap).
