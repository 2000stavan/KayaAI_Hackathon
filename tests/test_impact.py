"""P6 tests: the Impact Graph must reproduce the hand-checked answers in expected/impact_examples.json."""

from __future__ import annotations

import json

import pytest

from foreman import schemas
from foreman.config import load_config
from foreman.engine.executor import Engine
from foreman.impact import cpm
from foreman.impact.graph import build_graph
from foreman.impact.slip import ImpactInputError, analyze, rank, record
from foreman.store.db import connect
from foreman.world.loader import load_into_db, read_dataset

CFG = load_config()
EXPECTED = json.loads((CFG.data_dir / "expected" / "impact_examples.json").read_text(encoding="utf-8"))


@pytest.fixture()
def conn():
    c = connect(":memory:")
    load_into_db(c, read_dataset(CFG.data_dir))
    return c


def test_baseline_matches(conn) -> None:
    g = build_graph(conn)
    p = cpm.forward(g)
    for m, exp in EXPECTED["baseline"].items():
        if m.startswith("MS-"):
            assert p.ef[m] == exp["ef"], m
            if "target_index" in exp:
                assert g.targets[m] == exp["target_index"]
                assert g.targets[m] - p.ef[m] == exp["float_to_target"]


@pytest.mark.parametrize("ex", EXPECTED["examples"], ids=lambda e: e["id"])
def test_worked_examples(conn, ex) -> None:
    g = build_graph(conn)
    entity = ex["slip"].get("po_id") or ex["slip"]["node"]
    slip = {k: ex["slip"][k] for k in ("min", "likely", "max")}
    got = {r["milestone"]: r for r in analyze(g, entity, slip)}
    for exp in ex["results"]:
        m = exp["milestone"]
        if exp["float_before_days"] is None:      # the slipped node doesn't lead to this milestone at all
            assert m not in got
            continue
        r = got[m]
        assert r["milestone_delay_days"] == exp["milestone_delay_days"], m
        assert r["float_before_days"] == exp["float_before_days"], m
        assert r["on_critical_path"] == exp["on_critical_path"], m
        assert r["_detail"]["ef_after"] == exp["ef_after"], m
        if exp["chain"] is not None:
            assert [c["node"] for c in r["chain"]] == exp["chain"], m
        else:
            assert r["milestone_delay_days"]["likely"] == 0   # route shown, but it doesn't move the milestone


def test_results_match_shared_schema_and_cite_real_records(conn) -> None:
    g = build_graph(conn)
    rows = record(conn, rank(analyze(g, "SUB-26-05", {"min": 3, "likely": 5, "max": 7})))
    for r in rows:
        assert schemas.errors("ImpactResult", r) == []
        inputs = r["sources"][0]["locator"]["inputs"]
        assert {"type": "submittal", "ref": "SUB-26-05"} in inputs and {"type": "po", "ref": "PO-118"} in inputs
        assert {"type": "activity", "ref": "MS-ENERGIZE"} in inputs
    assert conn.execute("SELECT COUNT(*) FROM impacts").fetchone()[0] == len(rows)


def test_ranking_puts_switchgear_above_lighting(conn) -> None:
    g = build_graph(conn)
    res = analyze(g, "SUB-26-09", 10, milestones=["MS-HALL1-RFS"]) + \
        analyze(g, "SUB-26-05", {"min": 3, "likely": 5, "max": 7}, milestones=["MS-HALL1-RFS"])
    ordered = rank(res)
    assert [r["trigger"]["ref"] for r in ordered] == ["SUB-26-05", "SUB-26-09"]
    assert [r["rank"] for r in ordered] == [1, 2]


def test_confidence_from_checks(conn) -> None:
    g = build_graph(conn)
    soft = analyze(g, "SUB-26-05", {"min": 3, "likely": 5, "max": 7})[0]["confidence"]
    exact = analyze(g, "SUB-26-05", 5)[0]["confidence"]
    assert soft["score"] == 0.85 and soft["band"] == "high"
    assert exact["score"] == 1.0
    assert {b["check"] for b in soft["basis"]} == {"chain_in_schedule_data", "lead_time_source", "slip_input"}


def test_schedule_change_is_reflected(conn) -> None:
    conn.execute("UPDATE activities SET duration_wd = 12 WHERE activity_id = 'A-2140'")
    p = cpm.forward(build_graph(conn))
    assert p.ef["MS-ENERGIZE"] == 78


def test_bad_inputs(conn) -> None:
    g = build_graph(conn)
    with pytest.raises(ImpactInputError, match="not on the schedule graph"):
        analyze(g, "SUB-99-99", 3)
    with pytest.raises(ImpactInputError, match="min <= likely <= max"):
        analyze(g, "SUB-26-05", {"min": 5, "likely": 3, "max": 7})
    with pytest.raises(ImpactInputError, match="not on the schedule graph"):
        analyze(g, "SUB-26-11", 3)   # approved submittal with no delivery to track


def test_loop_is_detected(conn) -> None:
    g = build_graph(conn)
    g.add_link("MS-HALL1-RFS", "A-1300")
    with pytest.raises(cpm.CycleError):
        cpm.forward(g)


def test_compute_impact_as_a_plan_step(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("FOREMAN_RETRY_SCALE", "0")
    eng = Engine.open(tmp_path / "i.db", fresh=True)
    job = eng.submit_job("rank late items", [
        {"type": "analyze", "title": "Rank late submittals by schedule impact", "tool": "compute_impact",
         "inputs": {"entity_ids": ["SUB-26-09", "SUB-26-05"], "slip_days": 5}},
        {"type": "analyze", "title": "Bad entity", "tool": "compute_impact", "inputs": {"entity_id": "NOPE"}},
    ])
    s1, s2 = eng.steps_dicts(job)
    assert s1["status"] == "done" and s1["tier"] == "T0"
    assert [r["trigger"]["ref"] for r in s1["result"]["rows"]] == ["SUB-26-05", "SUB-26-09"]
    assert s1["sources"] and s1["sources"][0]["type"] == "computation"
    assert s2["status"] == "failed"
