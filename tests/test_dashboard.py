"""PM dashboard (foreman/sim/dashboard.py): read-only, never resumes work, no refresh loop."""

from __future__ import annotations

import threading
import urllib.request
from http.server import ThreadingHTTPServer

from foreman.config import REPO_ROOT
from foreman.engine.executor import Engine
from foreman.sim import dashboard, runner


def _demo(tmp_path):
    db = tmp_path / "d.db"
    card = runner.run(runner.load_scenario(REPO_ROOT / "scenarios" / "S10.json"), db, fresh=True)
    return db, card["job_id"]


def test_page_shows_what_needs_the_pm_and_the_specialists(tmp_path) -> None:
    db, job = _demo(tmp_path)
    page = dashboard.render(dashboard.collect(db, job), dashboard.version(db))
    for s in ("Needs you", "Specialist disagrees with the records", "Open item from spec_check_specialist",
              "lead_time_specialist", "Schedule risk", job):
        assert s in page, s


def test_building_the_page_changes_nothing_it_watches(tmp_path) -> None:
    """If rendering changed the version, the page would reload itself forever."""
    db, job = _demo(tmp_path)
    v = dashboard.version(db)
    for _ in range(3):
        dashboard.collect(db, job)
    assert dashboard.version(db) == v


def test_it_never_resumes_or_runs_steps(tmp_path) -> None:
    db = tmp_path / "w.db"
    eng = Engine.open(db, fresh=True)
    job = eng.submit_job("chase", [{"type": "act", "title": "Chase Kestrel", "tool": "send_email",
                                    "inputs": {"to_vendor": "VEN-07", "about": "SUB-26-05", "round": 1}}])
    eng.conn.execute("UPDATE steps SET status='ready' WHERE job_id=?", (job,))   # something a resume WOULD run
    before = eng.conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]
    dashboard.collect(db, job)
    assert eng.conn.execute("SELECT status FROM steps WHERE job_id=?", (job,)).fetchone()[0] == "ready"
    assert eng.conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == before


def test_empty_database_and_http_server(tmp_path) -> None:
    db = tmp_path / "e.db"
    Engine.open(db, fresh=True)
    assert "No jobs yet" in dashboard.render(dashboard.collect(db), dashboard.version(db))
    srv = ThreadingHTTPServer(("127.0.0.1", 0), dashboard.make_handler(db))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        base = f"http://127.0.0.1:{srv.server_address[1]}"
        assert "No jobs yet" in urllib.request.urlopen(base + "/").read().decode()
        assert urllib.request.urlopen(base + "/version").read().decode()
    finally:
        srv.shutdown()


def test_promises_panel_shows_only_this_jobs_items(tmp_path) -> None:
    db, job = _demo(tmp_path)   # S10 is about PO-118; the lighting vendor's promise must not appear
    d = dashboard.collect(db, job)
    assert all(p["entity"]["id"] in ("PO-118", "SUB-26-05") for p in d["promises"])
    assert "cut sheets" not in dashboard.render(d, "v")
