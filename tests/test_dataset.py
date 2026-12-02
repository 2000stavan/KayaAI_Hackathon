"""P2 tests: the Project Alpha dataset is consistent, loads into SQLite, and the loader catches breakage."""

from __future__ import annotations

import copy
import sqlite3
from datetime import date, timedelta

import pytest

from foreman.config import load_config
from foreman.world.loader import DatasetError, check_dataset, load_into_db, read_dataset

DATA = load_config().data_dir


@pytest.fixture(scope="module")
def ds():
    return read_dataset(DATA)


def test_dataset_is_consistent(ds) -> None:
    assert check_dataset(ds) == []


def test_sizes_match_the_plan(ds) -> None:
    assert len(ds.activities) == 25
    assert len(ds.vendors) == 8
    assert len(ds.submittals) == 15
    assert len(ds.pos) == 6
    assert len(ds.spec_index) >= 6


def _working_days_late(required: str, today: str) -> int:
    d, t, n = date.fromisoformat(required), date.fromisoformat(today), 0
    while d < t:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n += 1
    return n


def test_planted_late_submittals(ds) -> None:
    today = ds.project["data_date"]
    late = sorted(
        s["submittal_id"] for s in ds.submittals
        if s["status"] == "not_submitted" and _working_days_late(s["required_by_sim_date"], today) > 7
    )
    assert late == sorted(ds.expected_impacts["baseline"]["late_submittals_over_7_working_days"])


def test_load_into_sqlite_and_reload_is_idempotent(ds) -> None:
    conn = sqlite3.connect(":memory:")
    first = load_into_db(conn, ds)
    second = load_into_db(conn, ds)
    assert first == second
    assert conn.execute("SELECT COUNT(*) FROM mail_messages").fetchone()[0] == len(ds.messages)
    row = conn.execute("SELECT status, linked_po_id FROM submittals WHERE submittal_id='SUB-26-05'").fetchone()
    assert row == ("not_submitted", "PO-118")
    assert conn.execute("SELECT is_milestone FROM activities WHERE activity_id='MS-ENERGIZE'").fetchone()[0] == 1


def test_reload_keeps_non_seed_mail(ds) -> None:
    """Messages Foreman sends later (with an action key) must survive a dataset reload."""
    conn = sqlite3.connect(":memory:")
    load_into_db(conn, ds)
    conn.execute(
        "INSERT INTO mail_messages VALUES ('MSG-9000','abcd1234abcd1234','THR-01','out','2027-01-12',"
        "'sam.rivera@alpha-gc.example.com','[]','[]','chase','body',NULL,'[]')"
    )
    load_into_db(conn, ds)
    assert conn.execute("SELECT COUNT(*) FROM mail_messages WHERE message_id='MSG-9000'").fetchone()[0] == 1


# ---------- the loader must catch broken data ----------

def _broken(ds, mutate):
    bad = copy.deepcopy(ds)
    mutate(bad)
    return check_dataset(bad)


@pytest.mark.parametrize("mutate,expect", [
    (lambda d: d.submittals[0].update(linked_activity_id="A-9999"), "A-9999 not in activities.csv"),
    (lambda d: d.submittals[0].update(vendor_id="VEN-99"), "VEN-99 not in vendors.csv"),
    (lambda d: d.submittals[0].update(spec_ref="UFGS 99 99 99"), "not in spec_index.csv"),
    (lambda d: d.pos[0].update(vendor_id="VEN-99"), "VEN-99 not in vendors.csv"),
    (lambda d: d.links.append({"pred_id": "MS-HALL1-RFS", "succ_id": "A-1300", "type": "FS", "lag_wd": "0"}),
     "dependency loop"),
    (lambda d: d.vendors[0].update(name="Real Sounding Corp"), "labelled '(fictional)'"),
    (lambda d: d.contacts[4].update(email="someone@gmail.com"), "must use example.com"),
    (lambda d: d.messages[1].update(in_reply_to="MSG-7777"), "MSG-7777 not found"),
    (lambda d: d.expected_promises["promises"][0].update(quote="a paraphrase that is not in the email"),
     "not found word for word"),
    (lambda d: d.submittals.append(dict(d.submittals[0])), "duplicate submittal_id"),
])
def test_loader_catches_broken_references(ds, mutate, expect) -> None:
    errs = _broken(ds, mutate)
    assert any(expect in e for e in errs), errs


def test_load_refuses_a_broken_dataset(ds) -> None:
    bad = copy.deepcopy(ds)
    bad.submittals[0]["linked_activity_id"] = "A-9999"
    with pytest.raises(DatasetError, match="A-9999"):
        load_into_db(sqlite3.connect(":memory:"), bad)


def test_reads_utf8_on_any_platform(tmp_path) -> None:
    """Data containing § and – must load regardless of the OS default encoding."""
    import shutil

    from foreman.world.loader import _csv

    p = tmp_path / "x.csv"
    p.write_bytes("spec_ref,title\nUFGS 26 23 00,Switchgear § 2.1 – bracing\n".encode("utf-8"))
    assert _csv(p)[0]["title"] == "Switchgear § 2.1 – bracing"
    shutil.rmtree(tmp_path, ignore_errors=True)
