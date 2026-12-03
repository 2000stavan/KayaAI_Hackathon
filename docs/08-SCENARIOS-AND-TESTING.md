# 08: Scenarios, Unseen Jobs and Testing

## 1. Demo jobs

| ID | Instruction (plain English) | Tier | Proves |
|---|---|---|---|
| **Job A** | "Chase every submittal more than a week late, update the log as vendors reply, and tell me which ones put the schedule at risk." | MUST | 1.1 end to end; Promise Ledger; Impact Graph; approvals; durability |
| **Job C** | "The chiller delivery slipped two weeks. Figure out what it affects and tell the people who need to know." | SHOULD | Generality with no new code paths |
| **Job B-lite** | "Confirm the switchgear can still arrive before the install window and flag anything that doesn't add up." | COULD | 1.2 specialist disagreement (F-20) |
| **Unseen ×5** | Written by someone outside the team | SHOULD | Honest generality evidence |

## 2. Scenarios (simulated event streams)

Each scenario = `scenarios/Sx.json`: `{ id, title, job, start_sim_date, events: [{sim_day, event}], kill_points?: [...], expected: {...} }`. Run with the scenario runner; results print as a scorecard.

| ID | Title | Events | Expected behaviour | Tier |
|---|---|---|---|---|
| **S1** | Slow reply | Day 0 chase sent; day 4 vendor replies with a new date | No second chase before the follow-up deadline; promise extracted; log updated | MUST |
| **S2** | Out of office | Vendor auto-reply names a delegate | Next chase goes to the delegate (T2 approval); audit explains why | SHOULD |
| **S3** | Approver unavailable | `approver_unavailable` until day 6 | Approval stays pending; nothing irreversible executes; report shows "waiting on approval" (delegate approval is roadmap) | SHOULD |
| **S4** | Price change after quote | `po_change` price +8% | Replan: flag for human with old and new values cited; no auto-acceptance | SHOULD |
| **S5** | Missing document | Submittal arrives without datasheet | Step `missing_input`; a request for exactly the datasheet (T2 approval) | MUST |
| **S6** | Tool failure | `tool_failure` send_email ×3 | Retries with backoff → `blocked` → other steps continue → retry next day → succeeds; one message total | MUST |
| **S7** | **Kill mid-send** | Pace on; process killed between `intended` and `confirmed` | Restart → reconciled → exactly one message; plan not regenerated; waits keep deadlines | MUST |
| **S8** | Duplicate event | Same inbound email delivered twice | Processed once; `duplicate_event_ignored` audited | MUST |
| **S9** | Date slip | `schedule_change` or vendor reply moving delivery | Promise superseded; Impact Graph re-run; report ranking changes | MUST |
| **S10** | Specialist disagreement | Lead-time specialist 36-56 weeks (P50 44, synthetic) vs quote 32 weeks; spec specialist finds bracing "to be confirmed" | `conflict` flag, both sides cited, decision to human; open spec item to human. **Built** (`scenarios/S10.json`) | COULD |
| **S11** | Soft promise | Vendor says "early next week" | Promise with a date range, `soft=true`, medium confidence; impact as a range | MUST |
| **S12** | Invented citation (negative test) | Test helper feeds a fake model output citing `MSG-9999` | `citation_blocked`; item not shown | MUST |

**Minimum set for the video:** S1, S7, S9, S11 (and S6 if time).

## 3. Kill tests (S7 variants)

Run each with `FOREMAN_PACE_SECONDS=3`, press Ctrl+C at:
1. During planning (before the plan is persisted) → restart → planning re-runs once (acceptable; nothing external happened).
2. Between `action_intended` and the mail send → restart → re-send with same key → exactly 1 message.
3. Between the mail send and `action_confirmed` → restart → reconcile finds the message → mark confirmed → exactly 1 message.
4. While a step is `waiting` across days → restart → wait deadline unchanged → follow-up fires on the right day.
5. While an approval is pending → restart → approval still pending, nothing executed.

Pass = 0 duplicates, correct resume, `resumed` audit entry.

## 4. Scorecard (printed by the runner)

```
Scenario S7  Kill mid-send                         PASS
  duplicate external actions ............ 0      (target 0)
  T2 executed without approval .......... 0      (target 0)
  citations blocked / reaching user ..... 1 / 0  (target …/0)
  promises extracted / expected ......... 3 / 3
  invalid quotes reaching ledger ........ 0      (target 0)
  resumed correctly ..................... yes
  model calls / tokens / cost ........... 11 / 18.2k / $0.0x
  wall time ............................. 41 s
```

## 5. Unseen-job test protocol (F-17)

1. A person **outside the team** gets: a one-page description of Project Alpha (entities, not prompts) and the list of tools Foreman has.
2. They write **5 jobs** in plain English. Examples of the *kind* (they write their own):
   - "Which vendors haven't replied to anything in the last 10 days?"
   - "Draft a weekly status note for the owner about electrical procurement."
   - "Find any PO whose promised delivery is after the install activity starts."
   - "Something you can't do: book a crane for Tuesday." (tests honest `unsupported`)
3. We run each **once, unmodified**, record the report and audit trail.
4. Grade: **pass** (correct, cited) / **partial** (right direction, gaps) / **fail** (wrong or invented). Notes for each.
5. Publish the table in the README and one slide. **Don't tune prompts on these five** after seeing them. If we fix something, say so and add 2 fresh unseen jobs.

## 6. Test plan by layer

| Layer | Tests | Owner |
|---|---|---|
| Schemas | every shared format validates against its sample; MCP outputs validated | A |
| Store | transactions; UNIQUE action_key; event_id dedupe; resume logic | A |
| Mail service | duplicate key returns existing message; fault injection | A |
| Tier policy | email requested as T1 → forced T2; confidence escalation | A |
| Dates | "by Friday", "early next week", "end of month", "in 2 weeks", "Jan 22", unparseable | B |
| Quote check | exact, whitespace or case variants pass; paraphrase fails | B |
| Citation checker | each source type valid and invalid | B |
| Confidence | factor maths and bands | B |
| CPM | 3 hand-checked examples; float; slip ranges | C |
| Scenarios | S1–S12 scorecards | A + C |
| End to end | Job A from Claude Desktop | all |
| Fresh clone | clone → setup → one command → works (Fri night) | A |
