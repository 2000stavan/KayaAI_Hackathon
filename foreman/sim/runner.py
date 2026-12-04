"""Scenario runner (P3.11, F-08): replays weeks of project life in seconds and prints a scorecard.

    uv run foreman-run scenarios/S7.json --fresh        # start a scenario from scratch
    uv run foreman-run scenarios/S7.json                # continue it after a kill (resumes from the DB)
    FOREMAN_PACE_SECONDS=3 uv run foreman-run ...       # slow it down to press Ctrl+C on camera

The runner plays the project manager when the scenario says `auto_approve` (and the approver
is available). Everything else is the real engine. Running it again on the same database
resumes the scenario instead of starting over: no job is ever submitted twice.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

from foreman.config import load_config
from foreman.engine.executor import Engine
from foreman.sim import clock
from foreman.store.db import tx


def load_scenario(path: Path | str) -> dict[str, Any]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _deliver_scheduled(eng: Engine, scenario_id: str) -> list[dict[str, Any]]:
    day = clock.sim_day(eng.conn)
    rows = eng.conn.execute("SELECT event_id, event_json FROM scheduled_events WHERE scenario_id=? AND sim_day=? "
                            "AND delivered=0 ORDER BY rowid", (scenario_id, day)).fetchall()
    out = []
    for r in rows:
        out.append(json.loads(r["event_json"]))
        with tx(eng.conn):
            eng.conn.execute("UPDATE scheduled_events SET delivered=1 WHERE scenario_id=? AND sim_day=? AND event_id=?",
                             (scenario_id, day, r["event_id"]))
    return out


def _auto_approve(eng: Engine) -> int:
    n = 0
    while eng.approver_available():
        pending = eng.approvals_dicts(status="pending")
        if not pending:
            break
        eng.decide_approval(pending[0]["approval_id"], "approve", by="scenario-pm", note="auto-approved by scenario")
        n += 1
    return n


def run(scenario: dict[str, Any], db: Path | str, *, fresh: bool = False) -> dict[str, Any]:
    eng = Engine.open(db, fresh=fresh)
    sid = scenario["id"]
    if scenario.get("promise_extractor") == "recorded":
        from foreman.config import load_config
        from foreman.promises.extract import RecordedExtractor

        eng.extractor = RecordedExtractor(load_config().data_dir / "recorded" / "promise_extractions.json")
        eng.scan_mailbox()  # only scans messages not scanned yet, so safe on resume
    elif scenario.get("promise_extractor") == "model":
        from foreman.engine import agent, llm as llm_mod
        from foreman.promises.extract import ModelExtractor

        live = llm_mod.make_llm()
        eng.extractor = ModelExtractor(live, eng.conn)
        agent.install_replan_hook(eng, live)
        eng.scan_mailbox()
    run_row = eng.conn.execute("SELECT job_id FROM scenario_runs WHERE scenario_id=?", (sid,)).fetchone()
    if run_row is None:
        # Things that already happened before the job is given (e.g. Job C: the chiller delivery has slipped).
        for ev in scenario.get("setup_events", []):
            eng.ingest_event({"sim_day": 0, **ev})
        def record(conn: sqlite3.Connection, job_id: str) -> None:
            conn.execute("INSERT INTO scenario_runs VALUES (?,?,0)", (sid, job_id))
            for e in scenario.get("events", []):
                ev = {**e["event"], "sim_day": e["sim_day"]}
                conn.execute("INSERT INTO scheduled_events (scenario_id, sim_day, event_id, event_json) VALUES (?,?,?,?)",
                             (sid, e["sim_day"], ev["event_id"], json.dumps(ev)))
        plan = scenario["job"].get("plan")
        if plan:
            job_id = eng.submit_job(scenario["job"]["instruction"], plan, on_create=record)
        else:  # plan with the model (needs XAI_API_KEY)
            from foreman.engine import agent, llm as llm_mod
            llm = llm_mod.make_llm()
            job_id = agent.run_instruction(eng, llm, scenario["job"]["instruction"], extra_on_create=record)
    else:
        job_id = run_row[0]

    last_day = int(scenario.get("days", 10))
    while True:
        if clock.processed_through(eng.conn) != eng.today:
            eng.process_today(_deliver_scheduled(eng, sid))
        if scenario.get("auto_approve", True):
            _auto_approve(eng)
        if clock.sim_day(eng.conn) >= last_day:
            break
        eng.next_day()
    return scorecard(eng, job_id, scenario)


def scorecard(eng: Engine, job_id: str, scenario: dict[str, Any] | None = None) -> dict[str, Any]:
    c = eng.conn
    out_msgs = c.execute("SELECT to_json, subject, body FROM mail_messages WHERE direction='out' AND action_key IS NOT NULL").fetchall()
    seen: dict[tuple, int] = {}
    for m in out_msgs:
        seen[tuple(m)] = seen.get(tuple(m), 0) + 1
    dup = sum(n - 1 for n in seen.values() if n > 1)
    unapproved = c.execute(
        "SELECT COUNT(*) FROM actions a LEFT JOIN approvals p ON p.approval_id = a.approval_id "
        "WHERE a.tier='T2' AND a.status='confirmed' AND (p.status IS NULL OR p.status NOT IN ('approved','edited_approved'))"
    ).fetchone()[0]
    types = [r[0] for r in c.execute("SELECT type FROM audit_log")]
    card = {
        "scenario": (scenario or {}).get("id"),
        "job_id": job_id,
        "job_status": eng.job_dict(job_id)["status"],
        "sim_date": eng.today,
        "outbound_messages": len(out_msgs),
        "duplicate_external_actions": dup,
        "t2_without_approval": unapproved,
        "inbound_messages_from_events": c.execute(
            "SELECT COUNT(*) FROM mail_messages WHERE direction='in' AND message_id IN "
            "(SELECT json_extract(data_json, '$.message_id') FROM events WHERE kind='inbound_email')").fetchone()[0],
        "resumed": types.count("resumed"),
        "plans_created": types.count("plan_created"),
        "retries": types.count("retry"),
        "duplicate_events_ignored": types.count("duplicate_event_ignored"),
        "follow_ups_added": types.count("plan_revised"),
        "escalations": sum(1 for s in eng.steps_dicts(job_id) if s["status"] == "blocked"),
        "audit_types": sorted(set(types)),
        "steps": {s["step_id"]: s["status"] for s in eng.steps_dicts(job_id)},
    }
    from foreman.engine.report import build_report
    from foreman.promises.ledger import list_promises

    report = build_report(eng, job_id)
    card["report_lines"] = [l["text"] for l in report["lines"]]
    from foreman.engine.llm import cost_summary
    card["model"] = cost_summary(c)
    card["outbound"] = [{"date": m["sim_date"], "to": json.loads(m["to_json"]), "subject": m["subject"]} for m in c.execute(
        "SELECT sim_date, to_json, subject FROM mail_messages WHERE direction='out' AND action_key IS NOT NULL ORDER BY sim_date, message_id")]
    card["promise_status_counts"] = {}
    for p in list_promises(c):
        card["promise_status_counts"][p["status"]] = card["promise_status_counts"].get(p["status"], 0) + 1
    expected = (scenario or {}).get("expected", {})
    failures = []
    for k, v in expected.items():
        if k == "audit_types_include":
            missing = [t for t in v if t not in card["audit_types"]]
            if missing:
                failures.append(f"audit_types missing {missing}")
        elif k == "report_contains":
            for s in v:
                if not any(s in line for line in card["report_lines"]):
                    failures.append(f"no report line contains {s!r}")
        elif k == "outbound_to_include":
            sent_to = {a for m in card["outbound"] for a in m["to"]}
            if not set(v) <= sent_to:
                failures.append(f"expected emails to {sorted(set(v) - sent_to)}, sent to {sorted(sent_to)}")
        elif k == "first_outbound_date":
            got = card["outbound"][0]["date"] if card["outbound"] else None
            if got != v:
                failures.append(f"first email sent {got}, expected {v}")
        elif k == "promise_status_counts_include":
            for st, n in v.items():
                if card["promise_status_counts"].get(st, 0) != n:
                    failures.append(f"promises {st}: expected {n}, got {card['promise_status_counts'].get(st, 0)}")
        elif card.get(k) != v:
            failures.append(f"{k}: expected {v!r}, got {card.get(k)!r}")
    card["passed"] = not failures
    card["failures"] = failures
    return card


def print_scorecard(card: dict[str, Any], title: str = "") -> None:
    status = "PASS" if card["passed"] else "FAIL"
    print(f"Scenario {card['scenario']}  {title}".rstrip() + f"   {status}")
    rows = [
        ("job status", card["job_status"]), ("sim date", card["sim_date"]),
        ("external messages sent", card["outbound_messages"]),
        ("duplicate external actions (target 0)", card["duplicate_external_actions"]),
        ("T2 actions without approval (target 0)", card["t2_without_approval"]),
        ("restarts resumed", card["resumed"]), ("plans created", card["plans_created"]),
        ("tool retries", card["retries"]), ("duplicate events ignored", card["duplicate_events_ignored"]),
        ("follow-ups added (D-18)", card["follow_ups_added"]), ("escalated / blocked steps", card["escalations"]),
    ]
    m = card.get("model") or {}
    if m.get("model_calls"):
        rows.append(("model calls / tokens in (cached) / out",
                     f"{m['model_calls']} / {m['input_tokens']:,} ({m.get('cached_tokens', 0):,}) / {m['output_tokens']:,}"))
        rows.append(("model cost (USD)", f"${m['usd']:.4f} ({m['wall_seconds']} s in model calls)"))
    for label, val in rows:
        print(f"  {label:.<44} {val}")
    for f in card["failures"]:
        print(f"  ! {f}")


def main(argv: list[str] | None = None) -> int:
    cfg = load_config()
    ap = argparse.ArgumentParser(description="Run a Foreman scenario and print its scorecard.")
    ap.add_argument("scenario", type=Path)
    ap.add_argument("--db", type=Path, default=cfg.db_path)
    ap.add_argument("--fresh", action="store_true", help="delete the database first and start the scenario over")
    ap.add_argument("--json", action="store_true", help="print the scorecard as JSON")
    args = ap.parse_args(argv)
    if not args.scenario.exists():
        print(f"error: no scenario file at {args.scenario} (see the scenarios/ folder)", file=sys.stderr)
        return 1
    sc = load_scenario(args.scenario)
    from foreman.engine.executor import EngineError
    from foreman.engine.llm import LLMError
    try:
        card = run(sc, args.db, fresh=args.fresh)
    except (EngineError, LLMError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(card, indent=2))
    else:
        print_scorecard(card, sc.get("title", ""))
    return 0 if card["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
