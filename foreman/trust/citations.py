"""Citation checker (P5.6, F-11, HR-03, HR-06): every source must point at something real.

Runs on every output item before it's returned or stored as fact. If any source fails, the
item is removed and a Flag {code: "citation_blocked"} explains why. Source format: docs/06 section 1;
per-type checks: docs/05 section 7.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from foreman.promises.verify import quote_in
from foreman.store import audit

FILE_TABLES = {
    "submittals.csv": ("submittals", "submittal_id"), "pos.csv": ("pos", "po_id"),
    "activities.csv": ("activities", "activity_id"), "vendors.csv": ("vendors", "vendor_id"),
    "contacts.csv": ("contacts", "contact_id"), "spec_index.csv": ("spec_index", "spec_ref"),
}
ID_TABLES = {
    "activity": ("activities", "activity_id"), "submittal": ("submittals", "submittal_id"), "po": ("pos", "po_id"),
    "promise": ("promises", "promise_id"), "spec": ("spec_index", "spec_ref"), "vendor": ("vendors", "vendor_id"),
}


def _exists(conn: sqlite3.Connection, table: str, key: str, value: Any) -> bool:
    return conn.execute(f"SELECT 1 FROM {table} WHERE {key}=?", (value,)).fetchone() is not None


def _has_column(conn: sqlite3.Connection, table: str, col: str) -> bool:
    return any(r[1] == col for r in conn.execute(f"PRAGMA table_info({table})"))


def check_source(conn: sqlite3.Connection, src: dict[str, Any]) -> list[str]:
    typ, ref, loc = src.get("type"), src.get("ref"), src.get("locator") or {}
    if not ref:
        return [f"{typ} source has no ref"]
    if typ == "email":
        r = conn.execute("SELECT body FROM mail_messages WHERE message_id=?", (ref,)).fetchone()
        if not r:
            return [f"email {ref} does not exist"]
        if loc.get("quote") and not quote_in(loc["quote"], r[0] or ""):
            return [f"quote is not in email {ref} word for word"]
        return []
    if typ == "file_row":
        if ref not in FILE_TABLES:
            return [f"file {ref} is not a known dataset file"]
        table, key = FILE_TABLES[ref]
        if not loc.get("row_id") or not _exists(conn, table, key, loc["row_id"]):
            return [f"row {loc.get('row_id')} not found in {ref}"]
        if loc.get("field") and not _has_column(conn, table, loc["field"]):
            return [f"field {loc['field']} not in {ref}"]
        return []
    if typ == "document":
        # A file in the dataset (vendor quote, specialist reference). Must exist inside the data folder;
        # a quote must appear in it word for word.
        from foreman.config import load_config

        root = load_config().data_dir.resolve()
        f = (root / str(ref)).resolve()
        if root not in f.parents or not f.is_file():
            return [f"document {ref} does not exist"]
        if loc.get("quote") and not quote_in(loc["quote"], f.read_text(encoding="utf-8")):
            return [f"quote is not in document {ref} word for word"]
        return []
    if typ == "computation":
        inputs = loc.get("inputs") or []
        if not inputs:
            return [f"computation {ref} cites no inputs"]
        return [e for s in inputs for e in check_source(conn, s)]
    if typ in ID_TABLES:
        table, key = ID_TABLES[typ]
        if not _exists(conn, table, key, ref):
            return [f"{typ} {ref} does not exist"]
        if typ == "po" and loc.get("line") is not None and not conn.execute(
                "SELECT 1 FROM po_lines WHERE po_id=? AND line=?", (ref, int(loc["line"]))).fetchone():
            return [f"line {loc['line']} not on {ref}"]
        if typ == "submittal" and loc.get("field") and not _has_column(conn, "submittals", loc["field"]):
            return [f"field {loc['field']} not in submittals"]
        return []
    return [f"unknown source type {typ!r}"]


def check_item(conn: sqlite3.Connection, item: dict[str, Any]) -> list[str]:
    return [e for s in item.get("sources", []) for e in check_source(conn, s)]


def filter_items(conn: sqlite3.Connection, items: list[dict[str, Any]], *, id_key: str | None = None,
                 job_id: str | None = None, require_sources: bool = True) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Keep items whose sources all check out. Returns (kept, flags). Blocked items are audited."""
    kept, flags = [], []
    for it in items:
        errs = check_item(conn, it)
        if require_sources and not it.get("sources"):
            errs = ["no sources given"]
        if not errs:
            kept.append(it)
            continue
        label = str(it.get(id_key) if id_key else it.get("text", "item"))[:80]
        flags.append({"code": "citation_blocked", "message": "; ".join(errs), "related": [label]})
        audit.write(conn, "citation_blocked", f"Blocked an output item because its source failed a check: {'; '.join(errs)}",
                    job_id=job_id, data={"item": label, "errors": errs})
    return kept, flags
