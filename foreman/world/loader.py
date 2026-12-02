"""Load the Project Alpha dataset, check every cross-reference, and write it into SQLite.

P2 (docs/07-MOCK-DATA.md). The loader FAILS LOUDLY: it collects every broken reference
and raises one error listing them all, so a bad dataset never loads half-way.

All files are read as UTF-8 (CSV with newline="") because teammates run Windows.

CLI:  uv run foreman-load            (validates and loads into FOREMAN_DB)
      uv run foreman-load --check    (validates only)
"""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

SUBMITTAL_STATUSES = {"not_submitted", "submitted", "under_review", "approved", "revise_resubmit"}
ACTIVITY_STATUSES = {"complete", "in_progress", "not_started"}


class DatasetError(ValueError):
    """Raised when the dataset has broken references. The message lists every problem."""


@dataclass
class Dataset:
    project: dict[str, Any]
    activities: list[dict[str, str]]
    links: list[dict[str, str]]
    vendors: list[dict[str, str]]
    contacts: list[dict[str, str]]
    spec_index: list[dict[str, str]]
    submittals: list[dict[str, str]]
    pos: list[dict[str, str]]
    po_lines: list[dict[str, str]]
    messages: list[dict[str, Any]]
    expected_promises: dict[str, Any] = field(default_factory=dict)
    expected_impacts: dict[str, Any] = field(default_factory=dict)


# ---------------------------------------------------------------- reading

def _csv(path: Path) -> list[dict[str, str]]:
    with open(path, encoding="utf-8", newline="") as f:
        return [{k: (v or "").strip() for k, v in row.items()} for row in csv.DictReader(f)]


def _json(path: Path) -> Any:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _jsonl(path: Path) -> list[dict[str, Any]]:
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def read_dataset(data_dir: Path) -> Dataset:
    exp = data_dir / "expected"
    return Dataset(
        project=_json(data_dir / "project.json"),
        activities=_csv(data_dir / "activities.csv"),
        links=_csv(data_dir / "activity_links.csv"),
        vendors=_csv(data_dir / "vendors.csv"),
        contacts=_csv(data_dir / "contacts.csv"),
        spec_index=_csv(data_dir / "spec_index.csv"),
        submittals=_csv(data_dir / "submittals.csv"),
        pos=_csv(data_dir / "pos.csv"),
        po_lines=_csv(data_dir / "po_lines.csv"),
        messages=_jsonl(data_dir / "mailbox_seed.jsonl"),
        expected_promises=_json(exp / "promises.json") if (exp / "promises.json").exists() else {},
        expected_impacts=_json(exp / "impact_examples.json") if (exp / "impact_examples.json").exists() else {},
    )


# ---------------------------------------------------------------- checking

def _is_date(s: str | None) -> bool:
    if not s:
        return False
    try:
        date.fromisoformat(s)
        return True
    except ValueError:
        return False


def _is_int(s: str) -> bool:
    try:
        int(s)
        return True
    except (TypeError, ValueError):
        return False


def _unique(rows: list[dict[str, Any]], key: str, label: str, errs: list[str]) -> dict[str, dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for r in rows:
        k = r.get(key, "")
        if not k:
            errs.append(f"{label}: row with empty {key}")
        elif k in seen:
            errs.append(f"{label}: duplicate {key} {k}")
        seen[k] = r
    return seen


def check_dataset(ds: Dataset) -> list[str]:
    """Return every problem found (empty list = dataset is consistent)."""
    errs: list[str] = []
    acts = _unique(ds.activities, "activity_id", "activities.csv", errs)
    vendors = _unique(ds.vendors, "vendor_id", "vendors.csv", errs)
    contacts = _unique(ds.contacts, "contact_id", "contacts.csv", errs)
    specs = _unique(ds.spec_index, "spec_ref", "spec_index.csv", errs)
    subs = _unique(ds.submittals, "submittal_id", "submittals.csv", errs)
    pos = _unique(ds.pos, "po_id", "pos.csv", errs)
    msgs = _unique(ds.messages, "message_id", "mailbox_seed.jsonl", errs)

    p = ds.project
    if not _is_date(p.get("data_date")):
        errs.append("project.json: data_date missing or not YYYY-MM-DD")
    if p.get("approver_contact_id") not in contacts:
        errs.append(f"project.json: approver_contact_id {p.get('approver_contact_id')} not in contacts.csv")
    for m in p.get("milestones", []):
        a = acts.get(m.get("activity_id"))
        if not a or a.get("is_milestone") != "true":
            errs.append(f"project.json: milestone {m.get('activity_id')} is not a milestone in activities.csv")
        if m.get("target_date") is not None and not _is_date(m["target_date"]):
            errs.append(f"project.json: milestone {m.get('activity_id')} has a bad target_date")

    # activities and links
    for a in ds.activities:
        if not _is_int(a["duration_wd"]) or int(a["duration_wd"]) < 0:
            errs.append(f"activities.csv: {a['activity_id']} bad duration_wd {a['duration_wd']!r}")
        if a["status"] not in ACTIVITY_STATUSES:
            errs.append(f"activities.csv: {a['activity_id']} bad status {a['status']!r}")
        if a["is_milestone"] not in {"true", "false"}:
            errs.append(f"activities.csv: {a['activity_id']} is_milestone must be true/false")
        if a["is_milestone"] == "true" and a["duration_wd"] != "0":
            errs.append(f"activities.csv: milestone {a['activity_id']} must have duration 0")
    succs: dict[str, list[str]] = {k: [] for k in acts}
    for i, l in enumerate(ds.links, start=2):
        for end in ("pred_id", "succ_id"):
            if l[end] not in acts:
                errs.append(f"activity_links.csv line {i}: {end} {l[end]} not in activities.csv")
        if l.get("type") != "FS":
            errs.append(f"activity_links.csv line {i}: only FS links are supported (got {l.get('type')!r})")
        if not _is_int(l.get("lag_wd", "")):
            errs.append(f"activity_links.csv line {i}: lag_wd must be an integer")
        if l["pred_id"] in succs and l["succ_id"] in acts:
            succs[l["pred_id"]].append(l["succ_id"])
    cycle = _find_cycle(succs)
    if cycle:
        errs.append("activity_links.csv: dependency loop " + " -> ".join(cycle))

    # vendors and contacts
    for v in ds.vendors:
        if "(fictional)" not in v["name"]:
            errs.append(f"vendors.csv: {v['vendor_id']} name must be labelled '(fictional)'")
        for cid in filter(None, v["contact_ids"].split(";")):
            c = contacts.get(cid)
            if not c:
                errs.append(f"vendors.csv: {v['vendor_id']} contact {cid} not in contacts.csv")
            elif c["vendor_id"] != v["vendor_id"]:
                errs.append(f"vendors.csv: {v['vendor_id']} lists {cid}, which belongs to {c['vendor_id']}")
    for c in ds.contacts:
        if c["vendor_id"] != "INTERNAL" and c["vendor_id"] not in vendors:
            errs.append(f"contacts.csv: {c['contact_id']} vendor {c['vendor_id']} not in vendors.csv")
        if not c["email"].endswith("example.com"):
            errs.append(f"contacts.csv: {c['contact_id']} email must use example.com")
        if c["delegate_id"] and c["delegate_id"] not in contacts:
            errs.append(f"contacts.csv: {c['contact_id']} delegate {c['delegate_id']} not in contacts.csv")
        if c["out_of_office_until"] and not _is_date(c["out_of_office_until"]):
            errs.append(f"contacts.csv: {c['contact_id']} bad out_of_office_until")
    emails = {c["email"] for c in ds.contacts}

    for s in ds.spec_index:
        if not s["source_url"].startswith("https://www.wbdg.org/"):
            errs.append(f"spec_index.csv: {s['spec_ref']} source_url must point to wbdg.org")
        if not _is_date(s["verified_on"]):
            errs.append(f"spec_index.csv: {s['spec_ref']} needs a verified_on date")

    # submittals
    for s in ds.submittals:
        sid = s["submittal_id"]
        if s["spec_ref"] not in specs:
            errs.append(f"submittals.csv: {sid} spec_ref {s['spec_ref']!r} not in spec_index.csv")
        if s["vendor_id"] not in vendors:
            errs.append(f"submittals.csv: {sid} vendor {s['vendor_id']} not in vendors.csv")
        if s["linked_activity_id"] not in acts:
            errs.append(f"submittals.csv: {sid} activity {s['linked_activity_id']} not in activities.csv")
        if s["status"] not in SUBMITTAL_STATUSES:
            errs.append(f"submittals.csv: {sid} bad status {s['status']!r}")
        if not _is_date(s["required_by_sim_date"]):
            errs.append(f"submittals.csv: {sid} bad required_by_sim_date")
        if s["status"] in {"submitted", "under_review", "approved"} and not _is_date(s["submitted_sim_date"]):
            errs.append(f"submittals.csv: {sid} status {s['status']} needs submitted_sim_date")
        if not _is_int(s["review_days"]):
            errs.append(f"submittals.csv: {sid} review_days must be an integer")
        po = pos.get(s["linked_po_id"]) if s["linked_po_id"] else None
        if s["linked_po_id"] and not po:
            errs.append(f"submittals.csv: {sid} PO {s['linked_po_id']} not in pos.csv")
        if po:
            if po["linked_submittal_id"] != sid:
                errs.append(f"submittals.csv: {sid} links {po['po_id']}, but that PO links {po['linked_submittal_id']}")
            if s["status"] == "approved" and not _is_date(po["promised_delivery_sim_date"]):
                errs.append(f"pos.csv: {po['po_id']} has an approved submittal, so it needs promised_delivery_sim_date")
            if s["status"] != "approved" and not _is_int(po["fab_after_approval_wd"]):
                errs.append(f"pos.csv: {po['po_id']} submittal not approved, so it needs fab_after_approval_wd")

    # POs and lines
    for po in ds.pos:
        if po["vendor_id"] not in vendors:
            errs.append(f"pos.csv: {po['po_id']} vendor {po['vendor_id']} not in vendors.csv")
        if po["linked_activity_id"] not in acts:
            errs.append(f"pos.csv: {po['po_id']} activity {po['linked_activity_id']} not in activities.csv")
        if po["linked_submittal_id"] not in subs:
            errs.append(f"pos.csv: {po['po_id']} submittal {po['linked_submittal_id']} not in submittals.csv")
        if not _is_int(po["amount"]):
            errs.append(f"pos.csv: {po['po_id']} amount must be a whole number")
    seen_lines: set[tuple[str, str]] = set()
    for ln in ds.po_lines:
        if ln["po_id"] not in pos:
            errs.append(f"po_lines.csv: line for unknown PO {ln['po_id']}")
        key = (ln["po_id"], ln["line"])
        if key in seen_lines:
            errs.append(f"po_lines.csv: duplicate line {key}")
        seen_lines.add(key)

    # mailbox
    for m in ds.messages:
        mid = m.get("message_id")
        for k in ("thread_id", "direction", "sim_date", "from", "to", "subject", "body"):
            if k not in m:
                errs.append(f"mailbox_seed.jsonl: {mid} missing {k}")
        if m.get("direction") not in {"in", "out"}:
            errs.append(f"mailbox_seed.jsonl: {mid} direction must be in/out")
        if not _is_date(m.get("sim_date")):
            errs.append(f"mailbox_seed.jsonl: {mid} bad sim_date")
        for addr in [m.get("from")] + list(m.get("to", [])) + list(m.get("cc", [])):
            if addr not in emails:
                errs.append(f"mailbox_seed.jsonl: {mid} address {addr} not in contacts.csv")
        if m.get("in_reply_to") and m["in_reply_to"] not in msgs:
            errs.append(f"mailbox_seed.jsonl: {mid} in_reply_to {m['in_reply_to']} not found")

    # expected answers must point at real things too
    known = set(acts) | set(subs) | set(pos) | set(vendors) | set(contacts)
    derived = {f"FAB-{p}" for p in pos} | {f"DEL-{p}" for p in pos}
    for e in ds.expected_promises.get("promises", []) + ds.expected_promises.get("acceptable_extra", []):
        m = msgs.get(e["message_id"])
        if not m:
            errs.append(f"expected/promises.json: message {e['message_id']} not found")
        elif e["quote"] not in m["body"]:
            errs.append(f"expected/promises.json: quote not found word for word in {e['message_id']}: {e['quote']!r}")
        if "entity" in e and e["entity"] not in known:
            errs.append(f"expected/promises.json: entity {e['entity']} not found")
    for e in ds.expected_promises.get("must_not_extract", []):
        m = msgs.get(e["message_id"])
        if not m or e["text"] not in m["body"]:
            errs.append(f"expected/promises.json: must_not_extract text not in {e['message_id']}")
    for ex in ds.expected_impacts.get("examples", []):
        for r in ex.get("results", []):
            for node in r.get("chain") or []:
                if node not in known and node not in derived:
                    errs.append(f"expected/impact_examples.json: {ex['id']} chain node {node} not found")
    return errs


def _find_cycle(succs: dict[str, list[str]]) -> list[str] | None:
    state: dict[str, int] = {}
    stack: list[str] = []

    def visit(n: str) -> list[str] | None:
        state[n] = 1
        stack.append(n)
        for s in succs.get(n, []):
            if state.get(s) == 1:
                return stack[stack.index(s):] + [s]
            if s not in state:
                found = visit(s)
                if found:
                    return found
        stack.pop()
        state[n] = 2
        return None

    for n in succs:
        if n not in state:
            found = visit(n)
            if found:
                return found
    return None


# ---------------------------------------------------------------- loading into SQLite

WORLD_SCHEMA = """
CREATE TABLE IF NOT EXISTS project_meta (key TEXT PRIMARY KEY, value_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS activities (
  activity_id TEXT PRIMARY KEY, name TEXT NOT NULL, trade TEXT, duration_wd INTEGER NOT NULL,
  status TEXT NOT NULL, is_milestone INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS activity_links (
  pred_id TEXT NOT NULL REFERENCES activities(activity_id), succ_id TEXT NOT NULL REFERENCES activities(activity_id),
  type TEXT NOT NULL, lag_wd INTEGER NOT NULL, PRIMARY KEY (pred_id, succ_id));
CREATE TABLE IF NOT EXISTS vendors (vendor_id TEXT PRIMARY KEY, name TEXT NOT NULL, trade TEXT, city TEXT, notes TEXT);
CREATE TABLE IF NOT EXISTS contacts (
  contact_id TEXT PRIMARY KEY, vendor_id TEXT NOT NULL, name TEXT NOT NULL, role TEXT, email TEXT NOT NULL UNIQUE,
  delegate_id TEXT, out_of_office_until TEXT);
CREATE TABLE IF NOT EXISTS spec_index (
  spec_ref TEXT PRIMARY KEY, title TEXT NOT NULL, division TEXT, source_url TEXT, verified_on TEXT,
  project_requirements_synthetic TEXT);
CREATE TABLE IF NOT EXISTS submittals (
  submittal_id TEXT PRIMARY KEY, spec_ref TEXT REFERENCES spec_index(spec_ref), description TEXT,
  vendor_id TEXT REFERENCES vendors(vendor_id), required_by_sim_date TEXT, submitted_sim_date TEXT,
  status TEXT NOT NULL, review_days INTEGER NOT NULL, linked_po_id TEXT, linked_activity_id TEXT);
CREATE TABLE IF NOT EXISTS pos (
  po_id TEXT PRIMARY KEY, vendor_id TEXT REFERENCES vendors(vendor_id), description TEXT, amount INTEGER,
  currency TEXT, lead_time_weeks_quoted INTEGER, fab_after_approval_wd INTEGER, order_sim_date TEXT,
  promised_delivery_sim_date TEXT, linked_submittal_id TEXT, linked_activity_id TEXT);
CREATE TABLE IF NOT EXISTS po_lines (
  po_id TEXT NOT NULL REFERENCES pos(po_id), line INTEGER NOT NULL, item TEXT, qty INTEGER, unit TEXT,
  model_no TEXT, PRIMARY KEY (po_id, line));
CREATE TABLE IF NOT EXISTS mail_messages (
  message_id TEXT PRIMARY KEY, action_key TEXT UNIQUE, thread_id TEXT, direction TEXT NOT NULL,
  sim_date TEXT NOT NULL, from_addr TEXT NOT NULL, to_json TEXT NOT NULL, cc_json TEXT NOT NULL,
  subject TEXT, body TEXT NOT NULL, in_reply_to TEXT, attachments_json TEXT NOT NULL);
"""

WORLD_TABLES = ["po_lines", "pos", "submittals", "spec_index", "contacts", "vendors",
                "activity_links", "activities", "project_meta"]


@contextmanager
def _atomic(conn: sqlite3.Connection):
    """Explicit transaction that works whether the connection autocommits or not."""
    if conn.in_transaction:
        conn.execute("COMMIT")
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def _none(s: str) -> str | None:
    return s or None


def _int_or_none(s: str) -> int | None:
    return int(s) if s else None


def load_into_db(conn: sqlite3.Connection, ds: Dataset) -> dict[str, int]:
    """Replace the world tables with the dataset in one transaction. Seed mail replaces only seed rows."""
    problems = check_dataset(ds)
    if problems:
        raise DatasetError(f"Project Alpha dataset has {len(problems)} problem(s):\n  - " + "\n  - ".join(problems))
    conn.executescript(WORLD_SCHEMA)
    seed_ids = [m["message_id"] for m in ds.messages]
    with _atomic(conn):
        for t in WORLD_TABLES:
            conn.execute(f"DELETE FROM {t}")
        conn.executemany("DELETE FROM mail_messages WHERE message_id = ?", [(i,) for i in seed_ids])
        conn.executemany("INSERT INTO project_meta VALUES (?, ?)",
                         [(k, json.dumps(v)) for k, v in ds.project.items()])
        conn.executemany("INSERT INTO activities VALUES (?,?,?,?,?,?)", [
            (a["activity_id"], a["name"], a["trade"], int(a["duration_wd"]), a["status"],
             1 if a["is_milestone"] == "true" else 0) for a in ds.activities])
        conn.executemany("INSERT INTO activity_links VALUES (?,?,?,?)", [
            (l["pred_id"], l["succ_id"], l["type"], int(l["lag_wd"])) for l in ds.links])
        conn.executemany("INSERT INTO vendors VALUES (?,?,?,?,?)", [
            (v["vendor_id"], v["name"], v["trade"], v["city"], v["notes"]) for v in ds.vendors])
        conn.executemany("INSERT INTO contacts VALUES (?,?,?,?,?,?,?)", [
            (c["contact_id"], c["vendor_id"], c["name"], c["role"], c["email"], _none(c["delegate_id"]),
             _none(c["out_of_office_until"])) for c in ds.contacts])
        conn.executemany("INSERT INTO spec_index VALUES (?,?,?,?,?,?)", [
            (s["spec_ref"], s["title"], s["division"], s["source_url"], s["verified_on"],
             s["project_requirements_synthetic"]) for s in ds.spec_index])
        conn.executemany("INSERT INTO submittals VALUES (?,?,?,?,?,?,?,?,?,?)", [
            (s["submittal_id"], s["spec_ref"], s["description"], s["vendor_id"], s["required_by_sim_date"],
             _none(s["submitted_sim_date"]), s["status"], int(s["review_days"]), _none(s["linked_po_id"]),
             s["linked_activity_id"]) for s in ds.submittals])
        conn.executemany("INSERT INTO pos VALUES (?,?,?,?,?,?,?,?,?,?,?)", [
            (p["po_id"], p["vendor_id"], p["description"], int(p["amount"]), p["currency"],
             _int_or_none(p["lead_time_weeks_quoted"]), _int_or_none(p["fab_after_approval_wd"]),
             p["order_sim_date"], _none(p["promised_delivery_sim_date"]), p["linked_submittal_id"],
             p["linked_activity_id"]) for p in ds.pos])
        conn.executemany("INSERT INTO po_lines VALUES (?,?,?,?,?,?)", [
            (l["po_id"], int(l["line"]), l["item"], int(l["qty"]), l["unit"], l["model_no"]) for l in ds.po_lines])
        conn.executemany("INSERT INTO mail_messages VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", [
            (m["message_id"], None, m["thread_id"], m["direction"], m["sim_date"], m["from"],
             json.dumps(m["to"]), json.dumps(m.get("cc", [])), m["subject"], m["body"], m.get("in_reply_to"),
             json.dumps(m.get("attachments", []))) for m in ds.messages])
    return {
        "activities": len(ds.activities), "activity_links": len(ds.links), "vendors": len(ds.vendors),
        "contacts": len(ds.contacts), "spec_index": len(ds.spec_index), "submittals": len(ds.submittals),
        "pos": len(ds.pos), "po_lines": len(ds.po_lines), "mail_messages": len(ds.messages),
    }


def main(argv: list[str] | None = None) -> int:
    from foreman.config import load_config

    cfg = load_config()
    ap = argparse.ArgumentParser(description="Validate and load the Project Alpha dataset.")
    ap.add_argument("--check", action="store_true", help="validate only, don't write the database")
    ap.add_argument("--data-dir", type=Path, default=cfg.data_dir)
    ap.add_argument("--db", type=Path, default=cfg.db_path)
    args = ap.parse_args(argv)

    ds = read_dataset(args.data_dir)
    problems = check_dataset(ds)
    if problems:
        print(f"FAIL: {len(problems)} problem(s) in {args.data_dir}:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        return 1
    if args.check:
        print(f"OK: dataset is consistent ({len(ds.submittals)} submittals, {len(ds.activities)} activities, "
              f"{len(ds.messages)} messages)")
        return 0
    conn = sqlite3.connect(args.db)
    try:
        counts = load_into_db(conn, ds)
    finally:
        conn.close()
    print(f"OK: loaded into {args.db}: " + ", ".join(f"{k}={v}" for k, v in counts.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
