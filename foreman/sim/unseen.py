"""Unseen-job runner (P8.2, F-17): run jobs written by someone OUTSIDE the team, once each, unmodified.

    uv run foreman-unseen scenarios/unseen/jobs.json          # needs XAI_API_KEY; ~$0.05-0.15 per job
    -> writes scenarios/unseen/results.md (plan, report, outcome, cost per job) with empty grade columns

Protocol (docs/08 section 5): the jobs file is written by an outsider who has only seen the one-page project
brief and the tool list. Each job runs ONCE on a fresh database with the live model; the PM role is played by
auto-approval so irreversible steps complete. A person then grades each job pass / partial / fail in
results.md. Prompts are not tuned after seeing these jobs; if anything is fixed, say so and add new unseen jobs.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

from foreman.config import REPO_ROOT


def run_job(job: dict[str, Any], db: Path) -> dict[str, Any]:
    from foreman.engine import agent, llm as llm_mod
    from foreman.engine.executor import Engine
    from foreman.engine.report import build_report
    from foreman.promises.extract import RecordedExtractor
    from foreman.config import load_config

    eng = Engine.open(db, fresh=True)
    # The seed mailbox's promises come from the labelled stand-in so every job starts from the same, known state.
    eng.extractor = RecordedExtractor(load_config().data_dir / "recorded" / "promise_extractions.json")
    eng.scan_mailbox()
    out: dict[str, Any] = {"id": job["id"], "instruction": job["instruction"]}
    try:
        llm = llm_mod.make_llm()
        job_id = agent.run_instruction(eng, llm, job["instruction"])
    except Exception as e:   # a refused or failed plan is a valid (gradable) outcome, not a crash of the runner
        out.update(outcome="refused", error=f"{type(e).__name__}: {str(e)[:400]}", plan=[], report=None,
                   cost=llm_mod.cost_summary(eng.conn))
        return out
    for _ in range(job.get("approve_rounds", 3)):          # play the PM: approve what is waiting
        pending = eng.approvals_dicts(job_id)
        if not pending:
            break
        for a in pending:
            eng.decide_approval(a["approval_id"], "approve", by="unseen-runner")
    rep = build_report(eng, job_id, llm)   # the model may reword the facts and write the summary (it can't add facts)
    out.update(summary=rep["summary"], outcome=eng.job_dict(job_id)["status"], plan=[f"{s['seq']}. [{s['type']}] {s['title']}"
                                                              + (f" ({s['tool']})" if s["tool"] else "")
                                                              for s in eng.steps_dicts(job_id)],
               goal=eng.job_dict(job_id)["goal"], capabilities_missing=agent.capabilities_missing(eng.conn, job_id),
               report=[f"[{l['category']}] {l['text']}" for l in rep["lines"]],
               sent=[f"{m['to_json']} {m['subject']}" for m in eng.conn.execute(
                   "SELECT to_json, subject FROM mail_messages WHERE direction='out' AND action_key IS NOT NULL")],
               cost=rep["cost"])
    return out


def render(results: list[dict[str, Any]], source: str, label: str) -> str:
    total = sum(r["cost"]["usd"] for r in results)
    md = [f"# {label}", "", f"Jobs file: `{source}`. Each job ran once, unmodified, on a fresh database with the live "
          "model; approvals were auto-granted to let irreversible steps finish.", "",
          f"Total model cost: ${total:.3f} for {len(results)} job(s).", "",
          "| # | Job | Outcome | Grade (pass / partial / fail) | Notes |", "|---|---|---|---|---|"]
    for r in results:
        md.append(f"| {r['id']} | {r['instruction']} | {r['outcome']} |  |  |")
    for r in results:
        md += ["", f"## {r['id']}: {r['instruction']}", "", f"**Outcome:** {r['outcome']}  ·  **Cost:** ${r['cost']['usd']:.4f}, "
               f"{r['cost']['model_calls']} call(s), {r['cost']['wall_seconds']} s of model time"]
        if r.get("error"):
            md += ["", f"**Refused / failed:** {r['error']}"]
        if r.get("summary"):
            md += ["", f"**Foreman's summary:** {r['summary']}"]
        if r.get("goal"):
            md += ["", "**Assumptions:** " + ("; ".join(r["goal"].get("assumptions", [])) or "none"),
                   "", "**Open questions:** " + ("; ".join(r["goal"].get("open_questions", [])) or "none")]
        if r.get("capabilities_missing"):
            md += ["", "**Can't do:** " + "; ".join(r["capabilities_missing"])]
        md += ["", "**Plan:**", *[f"- {p}" for p in r.get("plan", [])]]
        if r.get("sent"):
            md += ["", "**Sent (after approval):**", *[f"- {s}" for s in r["sent"]]]
        md += ["", "**Report:**", *[f"- {line}" for line in (r.get("report") or [])]]
    return "\n".join(md) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run jobs written by someone outside the team, once each, with the live model.")
    ap.add_argument("jobs", type=Path, help='JSON: {"label": "...", "jobs": [{"id": "U1", "instruction": "..."}]}')
    ap.add_argument("--out", type=Path, help="markdown results file (default: next to the jobs file)")
    args = ap.parse_args(argv)
    if not args.jobs.exists():
        print(f"error: {args.jobs} not found. The outside writer copies scenarios/unseen/jobs.template.json to "
              f"jobs.json and fills it in (see scenarios/unseen/BRIEF.md).", file=sys.stderr)
        return 1
    from foreman.engine import llm as llm_mod
    try:   # without a model every job would be recorded as "refused": stop before running any
        llm_mod.make_llm()
    except llm_mod.LLMError as e:
        print(f"error: {e} Unseen jobs need the live model.", file=sys.stderr)
        return 1
    spec = json.loads(args.jobs.read_text(encoding="utf-8"))
    results = []
    with tempfile.TemporaryDirectory() as d:
        for job in spec["jobs"]:
            print(f"Running {job['id']}: {job['instruction']}", flush=True)
            r = run_job(job, Path(d) / f"{job['id']}.db")
            print(f"  -> {r['outcome']}  ${r['cost']['usd']:.4f}", flush=True)
            results.append(r)
    out = args.out or args.jobs.with_name(args.jobs.stem.replace("jobs", "results") + ".md")
    out.write_text(render(results, str(args.jobs.relative_to(REPO_ROOT) if args.jobs.is_absolute() else args.jobs),
                          spec.get("label", "Unseen jobs")), encoding="utf-8")
    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
