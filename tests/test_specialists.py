"""Specialists and the conductor's checks (F-20, Track 01 section 1.2, scenario S10)."""

from __future__ import annotations

from pathlib import Path

from foreman import specialists
from foreman.engine.executor import Engine
from foreman.engine.report import build_report
from foreman.impact.graph import build_graph
from foreman.impact.slip import expected_slip
from foreman.store import audit
from foreman.trust import citations


def _engine(tmp_path: Path) -> Engine:
    return Engine.open(tmp_path / "t.db", fresh=True)


def _ask(eng: Engine, tool: str, inputs: dict) -> tuple[str, dict]:
    job = eng.submit_job("check the switchgear", [{"type": "analyze", "title": f"Ask {tool}", "tool": tool, "inputs": inputs}])
    return job, eng.steps_dicts(job)[0]


def test_lead_time_disagreement_is_flagged_with_both_sides_cited(tmp_path) -> None:
    eng = _engine(tmp_path)
    job, step = _ask(eng, "lead_time_specialist", {"po_id": "PO-118"})
    assert step["status"] == "done"
    r = step["result"]
    assert r["answer"] == {"equipment": "480 V switchgear", "p10_weeks": 36, "p50_weeks": 44, "p90_weeks": 56}
    [flag] = r["flags"]
    assert flag["code"] == "conflict" and "quoted 32 weeks" in flag["message"]
    refs = {(s["type"], s["ref"]) for s in flag["sources"]}
    assert {("file_row", "pos.csv"), ("document", "docs/Q-4471.txt"),
            ("document", "specialists/lead_time_reference.md")} <= refs
    assert all(citations.check_source(eng.conn, s) == [] for s in flag["sources"])
    calls = [e for e in audit.entries(eng.conn, job) if e["type"] == "specialist_called"]
    assert len(calls) == 1 and calls[0]["data"]["flags"][0]["code"] == "conflict"
    lines = build_report(eng, job)["lines"]
    assert any(l["category"] == "needs_human" and l["text"].startswith("Specialist disagrees with the records") for l in lines)


def test_no_flag_when_the_quote_is_inside_the_specialists_range(tmp_path) -> None:
    eng = _engine(tmp_path)
    _, step = _ask(eng, "lead_time_specialist", {"po_id": "PO-120"})   # generator: quoted 40, range 30-52
    assert step["status"] == "done" and step["result"]["flags"] == []


def test_spec_check_leaves_open_items_to_a_person(tmp_path) -> None:
    eng = _engine(tmp_path)
    job, step = _ask(eng, "spec_check_specialist", {"po_id": "PO-118"})
    items = {i["item"]: i["status"] for i in step["result"]["answer"]["items"]}
    assert items == {"480 V rating": "meets", "4000 A main": "meets", "Short-circuit bracing confirmed": "open"}
    [flag] = step["result"]["flags"]
    assert "to be confirmed by the final power system study" in flag["message"]
    _, ok = _ask(eng, "spec_check_specialist", {"po_id": "PO-119"})
    assert ok["result"]["flags"] == []


def test_malformed_specialist_answer_is_rejected_not_used(tmp_path, monkeypatch) -> None:
    sp = specialists.SPECIALISTS["lead_time_specialist"]
    def wrong(conn, inputs, today):
        out = sp.run(conn, inputs, today)
        out["answer"] = {**out["answer"], "p10_weeks": 60}   # P10 above P50: nonsense
        return out
    monkeypatch.setitem(specialists.SPECIALISTS, "lead_time_specialist", specialists.Specialist(sp.name, wrong, sp.cross_check, sp.output_schema))
    eng = _engine(tmp_path)
    job, step = _ask(eng, "lead_time_specialist", {"po_id": "PO-118"})
    assert step["status"] == "failed" and "failed the checks" in step["result"]["error"]
    call = next(e for e in audit.entries(eng.conn, job) if e["type"] == "specialist_called")
    assert "REJECTED" in call["summary"]
    assert not any("Specialist lead_time_specialist" in l["text"] for l in build_report(eng, job)["lines"])


def test_specialist_citing_a_quote_that_isnt_there_is_rejected(tmp_path, monkeypatch) -> None:
    sp = specialists.SPECIALISTS["lead_time_specialist"]
    def invents(conn, inputs, today):
        out = sp.run(conn, inputs, today)
        out["sources"] = [{"type": "document", "ref": "docs/Q-4471.txt", "locator": {"quote": "Lead time: 20 weeks"}}]
        return out
    monkeypatch.setitem(specialists.SPECIALISTS, "lead_time_specialist", specialists.Specialist(sp.name, invents, sp.cross_check, sp.output_schema))
    eng = _engine(tmp_path)
    _, step = _ask(eng, "lead_time_specialist", {"po_id": "PO-118"})
    assert step["status"] == "failed" and "word for word" in step["result"]["error"]


def test_document_sources_cannot_leave_the_data_folder(tmp_path) -> None:
    eng = _engine(tmp_path)
    assert citations.check_source(eng.conn, {"type": "document", "ref": "../../pyproject.toml"}) != []
    assert citations.check_source(eng.conn, {"type": "document", "ref": "docs/Q-4471.txt"}) == []


def test_unknown_po_or_equipment_fails_the_step(tmp_path) -> None:
    eng = _engine(tmp_path)
    assert _ask(eng, "lead_time_specialist", {"po_id": "PO-999"})[1]["status"] == "failed"
    assert _ask(eng, "lead_time_specialist", {"equipment_type": "elevator"})[1]["status"] == "failed"


def test_a_po_that_isnt_due_yet_is_not_late(tmp_path) -> None:
    """PO-118 has no promised date: it is due after drawing approval and fabrication, not on the data date."""
    eng = _engine(tmp_path)
    exp = expected_slip(eng.conn, build_graph(eng.conn), "PO-118", eng.today)
    assert exp["slip"] == {"min": 0, "likely": 0, "max": 0}
    assert "isn't due until" in exp["why"]


def test_a_search_that_finds_nothing_is_still_reported_with_what_it_searched(tmp_path) -> None:
    eng = _engine(tmp_path)
    job = eng.submit_job("any mail about PO-118?", [{"type": "query", "title": "Read mailbox for PO-118 and Kestrel",
                                                     "tool": "read_mailbox", "inputs": {"vendor_id": "VEN-07", "entity_id": "PO-118"}}])
    rep = build_report(eng, job)
    line = next(l for l in rep["lines"] if l["text"].startswith("Read mailbox for PO-118 and Kestrel"))
    assert "no matching emails" in line["text"]
    assert {(s["type"], s["ref"]) for s in line["sources"]} == {("vendor", "VEN-07"), ("po", "PO-118")}
    assert not any(f["code"] == "citation_blocked" for f in rep.get("flags", []))


def test_spec_item_with_no_evidence_is_missing_and_cites_its_own_checklist_row(tmp_path) -> None:
    eng = _engine(tmp_path)
    _, step = _ask(eng, "spec_check_specialist", {"po_id": "PO-121"})   # UPS: nothing on the PO shows N+1
    [flag] = step["result"]["flags"]
    assert '"N+1 redundancy shown" is missing' in flag["message"]
    quotes = [(s.get("locator") or {}).get("quote", "") for s in flag["sources"]]
    assert any("N+1 redundancy shown" in q for q in quotes)
    assert all(citations.check_source(eng.conn, s) == [] for s in flag["sources"])


def test_every_po_gets_an_answer_from_both_specialists(tmp_path) -> None:
    eng = _engine(tmp_path)
    for po in ("PO-118", "PO-119", "PO-120", "PO-121", "PO-122", "PO-123"):
        for tool in specialists.SPECIALISTS:
            assert _ask(eng, tool, {"po_id": po})[1]["status"] == "done", (po, tool)


def test_building_the_same_report_twice_reuses_impact_ids(tmp_path) -> None:
    """Reports are read many times (get_report); that must not mint new IMP ids or grow the impacts table."""
    from foreman.sim import runner
    from foreman.config import REPO_ROOT

    card = runner.run(runner.load_scenario(REPO_ROOT / "scenarios" / "DEMO-A.json"), tmp_path / "d.db", fresh=True)
    eng = Engine.open(tmp_path / "d.db")
    first = [l["text"] for l in build_report(eng, card["job_id"])["lines"]]
    n = eng.conn.execute("SELECT COUNT(*) FROM impacts").fetchone()[0]
    second = [l["text"] for l in build_report(eng, card["job_id"])["lines"]]
    assert first == second
    assert eng.conn.execute("SELECT COUNT(*) FROM impacts").fetchone()[0] == n


def test_lead_time_matching_is_by_whole_words_and_voltage() -> None:
    row = specialists._lead_time_row
    assert row("480 V switchgear lineup")[1][0] == "480 V switchgear"
    assert row("Pad-mounted transformers (2)")[1][0] == "pad-mounted transformer"
    assert row("Modular UPS system")[1][0] == "UPS"
    assert row("Computer room air conditioning units (8)")[1][0] == "computer room air conditioning unit"
    assert row("15 kV switchgear") is None            # medium voltage: not the 480 V reference
    assert row("Startups and field testing") is None  # 'ups' inside a word is not a UPS
