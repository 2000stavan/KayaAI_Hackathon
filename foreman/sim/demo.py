"""One-command demo (P7.7):  uv run foreman-demo   (add --pace 2 to slow it down on camera, --live to let Grok plan)

Runs the Job A scenario from scratch on demo.db, prints the scorecard and the PM report, and writes a
timeline page (demo_timeline.html). Offline by default: the plan is scripted and promises in emails are
read with the hand-written stand-in, so no API key is needed.
"""

from __future__ import annotations

import argparse
import os
import sys

from foreman.config import REPO_ROOT


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Run the Foreman Job A demo end to end.")
    ap.add_argument("--pace", type=float, default=0.0, help="seconds to pause between steps (for a real Ctrl+C on camera)")
    ap.add_argument("--live", action="store_true", help="let the live model (key in .env) plan and read emails instead of the scripted stand-ins")
    ap.add_argument("--db", default=str(REPO_ROOT / "demo.db"))
    ap.add_argument("--resume", action="store_true", help="continue a demo that was killed instead of starting over")
    args = ap.parse_args(argv)
    os.environ["FOREMAN_PACE_SECONDS"] = str(args.pace)

    from foreman.engine.executor import Engine
    from foreman.engine.report import build_report
    from foreman.sim import runner, timeline

    sc = runner.load_scenario(REPO_ROOT / "scenarios" / "DEMO-A.json")
    if args.live:
        sc["job"].pop("plan", None)
        sc["promise_extractor"] = "model"
        sc.pop("expected", None)
    from foreman.engine.executor import EngineError
    from foreman.engine.llm import LLMError
    try:
        card = runner.run(sc, args.db, fresh=not args.resume)
    except (EngineError, LLMError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    runner.print_scorecard(card, sc["title"])
    # Read the result WITHOUT Engine.open: opening resumes the job, which would log a restart that never happened.
    from foreman.config import load_config
    from foreman.store.db import connect
    eng = Engine(connect(args.db), load_config())
    rep = build_report(eng, card["job_id"])
    print(f"\nReport for {card['job_id']} ({rep['status']}, as of {rep['as_of_sim_date']}): {rep['summary']}")
    for line in rep["lines"]:
        print(f"  [{line['category']:<11}] {line['text']}  (confidence {line['confidence']['score']})")
    page = REPO_ROOT / "demo_timeline.html"
    page.write_text(timeline.render_html(timeline.collect(eng.conn, card["job_id"])), encoding="utf-8")
    print(f"\nTimeline: {page}\nAudit trail and everything else: uv run foreman-mcp (connect Claude Desktop) with FOREMAN_DB={args.db}")
    return 0 if card["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
