# 06: Shared Data Model (the contract between A, B and C)

> **Status: DRAFT, to be agreed by all three on Wed morning, then frozen.** After freezing, any change needs a note in [10-RISKS-AND-DECISIONS.md](10-RISKS-AND-DECISIONS.md) and a message to the team.
> Each format below becomes a JSON Schema in `schemas/`. MCP inputs and outputs and model outputs are validated against them.

## 0. Conventions

- **IDs:** prefixed strings: `JOB-0001`, `STEP-0001-03`, `ACT-…`, `APR-…`, `PRM-…`, `EVT-…`, `IMP-…`, `AUD-…`. Project entities use the dataset's own IDs (`SUB-26-05`, `PO-118`, `A-2140`, `MS-ENERGIZE`, `VEN-07`, `MSG-0042`).
- **Dates:** sim dates are `YYYY-MM-DD` (ISO). Wall-clock timestamps are ISO 8601 UTC. Durations in **working days** unless named `_cd` (calendar days).
- **Money:** `{ "amount": 125000, "currency": "USD" }` (integers, whole units).
- **Every output item** that states a fact or decision carries `sources[]` and `confidence`.
- `null` is allowed only where marked `?`.

---

## 1. `Source` (citation)
```json
{
  "type": "email | file_row | activity | submittal | po | promise | spec | vendor | computation",
  "ref": "MSG-0042",
  "locator": { "quote": "we will have the revised shop drawings to you by Friday", "row_id": null, "field": null, "line": null },
  "label": "Email from Kestrel Switchgear, 2027-01-12"
}
```
- `ref` is the ID being cited. `locator` fields depend on type (see [05 §7](05-ARCHITECTURE.md)).
- `computation` sources: `{ "type":"computation", "ref":"cpm", "locator": { "inputs": [ <Source>, … ] } }`.

## 2. `Confidence`
```json
{
  "score": 0.75,
  "band": "high | medium | low",
  "needs_human": false,
  "basis": [
    { "check": "quote_verbatim", "result": "pass", "factor": 1.0 },
    { "check": "due_date", "result": "soft_range", "factor": 0.75 }
  ]
}
```

## 3. `Flag`
```json
{ "code": "citation_blocked | conflict | missing_input | unsupported | low_confidence | tool_failure", "message": "…", "related": ["PRM-0007"] }
```

## 4. `Job`
```json
{
  "job_id": "JOB-0001",
  "project_id": "ALPHA",
  "instruction": "Chase every submittal more than a week late, …",
  "status": "planning | active | done | cancelled | needs_human",
  "goal": {
    "objective": "…",
    "constraints": [ { "kind": "deadline | budget | scope | other", "text": "…", "value": "2027-03-15" } ],
    "success_criteria": [ "…" ],
    "assumptions": [ "…" ],
    "open_questions": [ "…" ]
  },
  "created_sim_date": "2027-01-11",
  "created_at": "2026-12-03T09:00:00Z",
  "plan_version": 3
}
```

## 5. `Step`
```json
{
  "step_id": "STEP-0001-04",
  "job_id": "JOB-0001",
  "seq": 4,
  "type": "query | act | wait | analyze | report",
  "title": "Chase Kestrel Switchgear for SUB-26-05 (round 1)",
  "tool": "send_email",
  "inputs": { "to_vendor": "VEN-07", "about": "SUB-26-05", "round": 1 },
  "depends_on": ["STEP-0001-02"],
  "tier": "T0 | T1 | T2",
  "status": "pending | ready | running | done | failed | blocked | waiting | waiting_approval | cancelled | missing_input | unsupported",
  "wait": {
    "condition": { "kind": "reply_from | document_received | days_elapsed", "vendor_id": "VEN-07", "entity": "SUB-26-05" },
    "deadline_sim_date": "2027-01-14",
    "on_timeout": { "action": "follow_up", "next_round": 2, "escalate_after_round": 2 }
  },
  "result": { },
  "reason": "SUB-26-05 is 12 days late and drives A-2140 (critical).",
  "sources": [ ],
  "confidence": { },
  "attempts": 0,
  "added_in_plan_version": 1
}
```
`wait` is only present for `type=wait`. `result` shape depends on the tool's output schema.
**D-18:** `wait.condition` comes from the planner; `wait.deadline_sim_date` and `wait.on_timeout` are **always set by code** from the follow-up policy ([05 §5a](05-ARCHITECTURE.md)). Model-supplied values are overwritten.

## 6. `PlanDiff` (replanner output)
```json
{
  "plan_version_from": 2,
  "plan_version_to": 3,
  "trigger": { "event_id": "EVT-0019", "summary": "Kestrel says delivery moves to 2027-02-26" },
  "add": [ <Step without status> ],
  "cancel": [ { "step_id": "STEP-0001-07", "reason": "…" } ],
  "modify": [ { "step_id": "STEP-0001-08", "changes": { "inputs": { } }, "reason": "…" } ],
  "reason": "…"
}
```
Validation: may not cancel or modify `done` steps; added steps must reference registered tools.

## 7. `Action`
```json
{
  "action_id": "ACT-0012",
  "action_key": "9f2c1a7be03d4411",
  "job_id": "JOB-0001",
  "step_id": "STEP-0001-04",
  "action_type": "send_email | issue_po | notify_external | update_log_field | add_internal_note | create_draft",
  "tier": "T2",
  "payload": { "to": ["VEN-07"], "cc": [], "subject": "…", "body": "…", "in_reply_to": "MSG-0031" },
  "status": "proposed | awaiting_approval | intended | confirmed | rejected | failed",
  "approval_id": "APR-0005",
  "external_ref": "MSG-0050",
  "before": null,
  "after": null
}
```
`before`/`after` are used for T1 log updates (keeps the old value so the change can be undone).

## 8. `Approval`
```json
{
  "approval_id": "APR-0005",
  "job_id": "JOB-0001",
  "step_id": "STEP-0001-04",
  "action_id": "ACT-0012",
  "summary": "Send chase email to Kestrel Switchgear about SUB-26-05",
  "draft": { "subject": "…", "body": "…", "to": ["…"] },
  "reason": "…",
  "sources": [ ],
  "confidence": { },
  "status": "pending | approved | rejected | edited_approved",
  "decision": { "by": "pm", "note": "…", "edited_draft": null, "decided_sim_date": "2027-01-12" }
}
```

## 9. `Promise`
```json
{
  "promise_id": "PRM-0007",
  "source_message_id": "MSG-0042",
  "quote": "we will have the revised shop drawings to you by Friday",
  "promisor": { "kind": "vendor | us | sub | other", "id": "VEN-07", "name": "Kestrel Switchgear (fictional)" },
  "promisee": { "kind": "us", "id": "PM", "name": "Project Alpha PM" },
  "deliverable": "Revised shop drawings for 480 V switchgear",
  "entity": { "type": "submittal | po | rfi | other", "id": "SUB-26-05" },
  "due_text": "by Friday",
  "due": { "earliest": "2027-01-15", "latest": "2027-01-15", "soft": false },
  "status": "open | kept | at_risk | broken | superseded | cancelled",
  "supersedes": null,
  "superseded_by": null,
  "status_history": [ { "status": "open", "sim_date": "2027-01-12", "reason": "extracted" } ],
  "sources": [ { "type": "email", "ref": "MSG-0042", "locator": { "quote": "…" } } ],
  "confidence": { }
}
```

## 10. `PromiseCandidate` (model output, before checks)
```json
{ "quote": "…", "promisor_hint": "…", "promisee_hint": "…", "deliverable": "…", "due_text": "…", "entity_hint": "SUB-26-05 | null" }
```

## 11. `Event` (inbound / scenario)
```json
{
  "event_id": "EVT-0019",
  "sim_day": 4,
  "kind": "inbound_email | schedule_change | po_change | document_received | tool_failure | approver_unavailable",
  "data": { }
}
```
`data` by kind:
- `inbound_email`: `{ "message_id","from","to","subject","body","in_reply_to?","attachments":[{"name","doc_type"}] }`
- `schedule_change`: `{ "activity_id", "field": "duration|start_constraint", "old", "new", "reason" }`
- `po_change`: `{ "po_id", "field": "price|delivery_date|lead_time_weeks", "old", "new" }`
- `document_received`: `{ "entity_id", "doc_type", "file", "message_id?" }`
- `tool_failure`: `{ "tool", "fail_count": 3 }`
- `approver_unavailable`: `{ "approver", "until_sim_date", "delegate?" }`

## 12. `ImpactResult`
```json
{
  "impact_id": "IMP-0003",
  "trigger": { "type": "promise | po_change | schedule_change", "ref": "PRM-0007" },
  "slip_input_days": { "min": 3, "likely": 5, "max": 7 },
  "milestone": "MS-ENERGIZE",
  "milestone_delay_days": { "min": 0, "likely": 2, "max": 4 },
  "float_before_days": 3,
  "chain": [
    { "node": "SUB-26-05", "kind": "submittal" },
    { "node": "FAB-PO-118", "kind": "fabrication" },
    { "node": "DEL-PO-118", "kind": "delivery" },
    { "node": "A-2140", "kind": "activity", "name": "Install 480 V switchgear" },
    { "node": "MS-ENERGIZE", "kind": "milestone" }
  ],
  "on_critical_path": true,
  "rank": 1,
  "sources": [ { "type": "computation", "ref": "cpm", "locator": { "inputs": [ ] } } ],
  "confidence": { }
}
```

- `float_before_days`: how many working days this item can slip before the milestone misses its **target** date (path float plus the milestone's buffer). `milestone_delay_days = max(0, slip - float_before_days)` for each of min/likely/max.
- When no `slip_days` is given, the slip is the **expected slip**: how much later than the schedule assumes the item now arrives, taken from the latest live promise window, or "not here today" when the promise is broken or missing.

## 13. `Report`
```json
{
  "job_id": "JOB-0001",
  "as_of_sim_date": "2027-01-20",
  "status": "done | interim",
  "summary": "…",
  "lines": [
    { "text": "SUB-26-05 (Kestrel) puts energization at risk by 2–4 days (likely 2).",
      "category": "at_risk | done | waiting | needs_human | unsupported | info",
      "sources": [ ], "confidence": { } }
  ],
  "actions_taken": [ "ACT-0012" ],
  "pending_approvals": [ "APR-0009" ],
  "open_promises": [ "PRM-0011" ],
  "flags": [ ],
  "cost": { "model_calls": 14, "input_tokens": 0, "output_tokens": 0, "usd": 0.0, "wall_seconds": 0 }
}
```

## 14. `AuditEntry`
```json
{
  "audit_id": "AUD-000231",
  "job_id": "JOB-0001",
  "step_id": "STEP-0001-04",
  "sim_date": "2027-01-12",
  "wall_time": "2026-12-03T09:14:22Z",
  "type": "job_submitted | plan_created | plan_revised | step_started | step_finished | tool_called | model_called | specialist_called | action_intended | action_confirmed | reconciled | retried_after_restart | approval_requested | approval_decided | event_received | duplicate_event_ignored | promise_extracted | promise_rejected | promise_status_changed | promise_extraction_failed | impact_computed | citation_blocked | retry | step_blocked | resumed | clock_advanced",
  "summary": "Sent chase email (round 1) to Kestrel Switchgear about SUB-26-05 after PM approval.",
  "data": { }
}
```
For `model_called`, `data` = `{ model, purpose, input_tokens, output_tokens, latency_ms, usd }`.

## 15. `ToolSpec` (tool registry entry)
```json
{ "name": "send_email", "description": "…", "tier": "T2", "input_schema": { }, "output_schema": { } }
```
**Tool list (single source of truth; the tier policy in [05 §5](05-ARCHITECTURE.md) must match it):**

| Tier | Tools |
|---|---|
| T0 (read or compute) | `read_mailbox, read_submittal_log, read_schedule, read_pos, read_vendors, read_spec_index, list_promises, compute_impact, lead_time_specialist, spec_check_specialist` (the last two are mock specialists, F-20) |
| T1 (reversible write) | `update_log_field, add_internal_note, create_draft` |
| T2 (irreversible, always approval) | `send_email, notify_external, issue_po (demo only)` |

The `action_type` values in §7 are the T1 and T2 tool names.

---

## 16. Database tables (SQLite)

| Table | Key columns | Notes |
|---|---|---|
| `sim_clock` | `id=1`, `today` | single row |
| `jobs` | `job_id` PK, status, instruction, goal_json, plan_version | |
| `steps` | `step_id` PK, job_id, seq, type, tool, inputs_json, depends_on_json, tier, status, wait_json, result_json, reason, sources_json, confidence_json, attempts | |
| `plan_revisions` | job_id, version, diff_json, created_sim_date | history of plan diffs |
| `actions` | `action_id` PK, **`action_key` UNIQUE**, job_id, step_id, type, tier, payload_json, status, approval_id, external_ref, before_json, after_json | |
| `approvals` | `approval_id` PK, action_id, status, draft_json, decision_json, … | |
| `mail_messages` | `message_id` PK, **`action_key` UNIQUE NULL**, direction (in/out), from, to, subject, body, in_reply_to, sim_date | **the mail service boundary**; inbound rows have null action_key |
| `events` | **`event_id` PK**, sim_day, kind, data_json, processed | duplicates rejected by PK |
| `scheduled_events` | scenario_id, sim_day, event_json | loaded from scenario file |
| `promises` | `promise_id` PK, source_message_id, entity_id, due_earliest, due_latest, soft, status, json | |
| `impacts` | `impact_id` PK, trigger_ref, json | |
| `audit_log` | `audit_id` PK autoincrement, job_id, step_id, sim_date, wall_time, type, summary, data_json | append-only |
| World tables | `submittals`, `activities`, `activity_links`, `pos`, `po_lines`, `vendors`, `contacts`, `spec_index` | loaded from `data/project_alpha/` (see 07) |
| `tool_faults` | tool, remaining_failures | for scenario S6 |
