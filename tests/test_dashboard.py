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


# ---------- restart badge ----------

import os  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402

import pytest  # noqa: E402


def _s7(db, crash_at=None, fresh=False):
    env = {**os.environ, "FOREMAN_RETRY_SCALE": "0", "FOREMAN_PACE_SECONDS": "0"}
    env.pop("FOREMAN_CRASH_AT", None)
    if crash_at:
        env["FOREMAN_CRASH_AT"] = crash_at
    cmd = [sys.executable, "-m", "foreman.sim.runner", str(REPO_ROOT / "scenarios" / "S7.json"), "--db", str(db)]
    return subprocess.run(cmd + (["--fresh"] if fresh else []), env=env, capture_output=True, text=True, timeout=120)


@pytest.mark.parametrize("point,says", [("after_intended", "1 interrupted before sending: sent once with the same key"),
                                         ("after_send", "1 action(s) had already gone out: marked done, not sent again")])
def test_restart_badge_after_a_real_kill(tmp_path, point, says) -> None:
    db = tmp_path / "k.db"
    assert _s7(db, point, fresh=True).returncode == 137      # killed mid-send
    assert _s7(db).returncode == 0                           # restarted: resumes, finishes
    d = dashboard.collect(db)
    r = d["restarts"]
    assert r["count"] == 1 and r["plans"] == 1 and r["duplicates"] == 0 and r["external_actions"] == 1
    page = dashboard.render(d, dashboard.version(db))
    for s in ("Restarted", "Picked up where it left off.", says, "plan loaded from saved state, not regenerated",
              "1 external action(s) in this job, each exactly once"):
        assert s in page, s


def test_no_badge_without_a_restart(tmp_path) -> None:
    db = tmp_path / "n.db"
    assert _s7(db, fresh=True).returncode == 0
    d = dashboard.collect(db)
    assert d["restarts"] is None
    assert "class='restart" not in dashboard.render(d, dashboard.version(db))
