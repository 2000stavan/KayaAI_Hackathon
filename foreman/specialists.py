"""Specialist agents (F-20, Track 01 section 1.2): the conductor hands one piece of expert work to a specialist,
checks what comes back, and never passes a disagreement on silently.

Each specialist is described the way the brief asks: what it takes in (`inputs`) and what it returns
(`output_schema`). These two are MOCKS: they answer from small reference files in
data/project_alpha/specialists/ that are labelled SYNTHETIC (not market data). A real vertical agent
(for example a Track 03 one over MCP) could replace `run` without changing anything else.

What the conductor does with every answer (Engine._run_specialist):
1. Validate it against the specialist's output schema. A malformed answer is rejected, not used.
2. Check every source it cites (citation checker): a source that doesn't exist, or a quote that isn't
   in the document word for word, rejects the answer.
3. Cross-check it against the project's own records (`cross_check`). A disagreement becomes a
   `conflict` flag; the report shows both sides with their sources and the decision goes to a person.
4. Log the call (`specialist_called`) with inputs, answer and conflicts.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import jsonschema

from foreman.config import load_config
from foreman.trust import citations, confidence
from foreman.world.handlers import ToolInputError

MOCK_CONF = confidence.from_factors([("mock_specialist", "answer from a SYNTHETIC reference, not market data", 0.6)])
LEAD_TIME_FILE = "specialists/lead_time_reference.md"
SPEC_FILE = "specialists/spec_checks.md"

_SOURCE = {"type": "object", "required": ["type", "ref"]}
_BASE_OUT = {"specialist", "mock", "summary", "answer", "sources", "confidence"}


def _schema(answer: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "required": sorted(_BASE_OUT),
            "properties": {"specialist": {"type": "string"}, "mock": {"type": "boolean"}, "summary": {"type": "string"},
                           "answer": answer, "sources": {"type": "array", "minItems": 1, "items": _SOURCE},
                           "confidence": {"type": "object", "required": ["score"]}}}


def data_dir() -> Path:
    return load_config().data_dir


def _table(rel: str) -> list[tuple[str, list[str]]]:
    """(raw line, cells) for each data row of the markdown table in a reference file."""
    rows = []
    for line in (data_dir() / rel).read_text(encoding="utf-8").splitlines():
        if line.startswith("|") and not line.startswith("|---"):
            rows.append((line, [c.strip() for c in line.strip().strip("|").split("|")]))
    return rows[1:]  # skip the header row


def _doc(rel: str, quote: str) -> dict[str, Any]:
    return {"type": "document", "ref": rel, "locator": {"quote": quote}}


def _po(conn: sqlite3.Connection, po_id: str | None) -> sqlite3.Row:
    if not po_id:
        raise ToolInputError("this specialist needs a po_id")
    po = conn.execute("SELECT * FROM pos WHERE po_id=?", (po_id,)).fetchone()
    if po is None:
        raise ToolInputError(f"PO {po_id} not found")
    return po


def _quote_docs(conn: sqlite3.Connection, po_id: str) -> list[tuple[str, str]]:
    """Vendor quote documents (data/.../docs/*.txt) that list this PO's model numbers: (relative path, text)."""
    models = [r[0] for r in conn.execute("SELECT model_no FROM po_lines WHERE po_id=?", (po_id,)) if r[0]]
    out = []
    for f in sorted((data_dir() / "docs").glob("*.txt")):
        text = f.read_text(encoding="utf-8")
        if any(m in text for m in models):
            out.append((f"docs/{f.name}", text))
    return out


# ------------------------------------------------------------------ lead-time specialist

def _words(s: str) -> set[str]:
    """Whole words, plural 's' dropped ("transformers" -> "transformer"; "ups" stays "ups")."""
    return {w[:-1] if w.endswith("s") and len(w) > 3 else w for w in re.findall(r"[a-z]+", s.lower())}


def _volts(s: str) -> set[str]:
    return {f"{n}{u}" for n, u in re.findall(r"(\d+(?:\.\d+)?)\s*(kv|v)\b", s.lower())}


def _lead_time_row(equipment: str) -> tuple[str, list[str]] | None:
    """The reference row for this equipment: every word of the row's name must be in it, as whole words, and a voltage
    on both sides must agree (15 kV switchgear is not 480 V switchgear). No match -> the specialist says it can't answer."""
    have, volts = _words(equipment), _volts(equipment)
    for line, cells in _table(LEAD_TIME_FILE):
        key = cells[0]
        if _words(key) - {"v"} <= have and not (_volts(key) and volts and not _volts(key) & volts):
            return line, cells
    return None


def lead_time_run(conn: sqlite3.Connection, inputs: dict[str, Any], today: str) -> dict[str, Any]:
    equipment = inputs.get("equipment_type")
    if inputs.get("po_id"):
        equipment = _po(conn, inputs["po_id"])["description"]
    if not equipment:
        raise ToolInputError("lead_time_specialist needs a po_id or an equipment_type")
    hit = _lead_time_row(equipment)
    if hit is None:
        raise ToolInputError(f"the lead-time specialist has no reference for {equipment!r}")
    line, cells = hit
    p10, p50, p90 = (int(c) for c in cells[1:4])
    return {"specialist": "lead_time_specialist", "mock": True,
            "summary": f"{cells[0]}: typically {p10}-{p90} weeks after order (P50 {p50})",
            "answer": {"equipment": cells[0], "p10_weeks": p10, "p50_weeks": p50, "p90_weeks": p90},
            "sources": [_doc(LEAD_TIME_FILE, line)], "confidence": MOCK_CONF}


def lead_time_check(conn: sqlite3.Connection, inputs: dict[str, Any], out: dict[str, Any]) -> list[dict[str, Any]]:
    """Compare the specialist's range with what the vendor quoted (PO record and quote document)."""
    if not inputs.get("po_id"):
        return []
    po = _po(conn, inputs["po_id"])
    quoted = po["lead_time_weeks_quoted"]
    if quoted is None or quoted == "":
        return []
    quoted, a = int(quoted), out["answer"]
    if a["p10_weeks"] <= quoted <= a["p90_weeks"]:
        return []
    srcs = [{"type": "file_row", "ref": "pos.csv", "locator": {"row_id": po["po_id"], "field": "lead_time_weeks_quoted"}}]
    for rel, text in _quote_docs(conn, po["po_id"]):
        m = re.search(r"^.*lead time.*$", text, re.I | re.M)
        if m:
            srcs.append(_doc(rel, m.group(0).strip()))
    side = "faster than" if quoted < a["p10_weeks"] else "slower than"
    return [{"code": "conflict", "entity": po["po_id"], "specialist": out["specialist"],
             "message": (f"The vendor quoted {quoted} weeks for {po['po_id']} ({po['description']}), {side} the lead-time "
                         f"specialist's range of {a['p10_weeks']}-{a['p90_weeks']} weeks (P50 {a['p50_weeks']}). "
                         "Neither is taken as right: please confirm the date with the vendor before planning on it"),
             "sources": srcs + out["sources"]}]


# ------------------------------------------------------------------ spec-compliance specialist

def spec_check_run(conn: sqlite3.Connection, inputs: dict[str, Any], today: str) -> dict[str, Any]:
    po = _po(conn, inputs.get("po_id"))
    spec = inputs.get("spec_ref")
    if not spec:
        r = conn.execute("SELECT spec_ref FROM submittals WHERE linked_po_id=?", (po["po_id"],)).fetchone()
        spec = r[0] if r else None
    if not spec:
        raise ToolInputError(f"no spec section is linked to {po['po_id']}: give a spec_ref")
    rules = [(line, c) for line, c in _table(SPEC_FILE) if c[0] == spec]
    if not rules:
        raise ToolInputError(f"the spec-compliance specialist has no checklist for {spec}")
    # What the vendor is offering: the PO lines and any quote document that lists the same model numbers.
    texts = [(f"{po['po_id']} line {r['line']}", r["item"], {"type": "po", "ref": po["po_id"], "locator": {"line": r["line"]}})
             for r in conn.execute("SELECT * FROM po_lines WHERE po_id=? ORDER BY line", (po["po_id"],))]
    for rel, text in _quote_docs(conn, po["po_id"]):
        texts += [(rel, ln.strip(), _doc(rel, ln.strip())) for ln in text.splitlines() if ln.strip()]
    items, sources = [], [{"type": "spec", "ref": spec}]
    for line, (_, item, must, open_if) in rules:
        sources.append(_doc(SPEC_FILE, line))   # the checklist row this item comes from
        hit = next(((where, t, s) for where, t, s in texts if must.lower() in t.lower()), None)
        if hit is None:
            status, evidence = "missing", None
        elif open_if and open_if.lower() in hit[1].lower():
            status, evidence = "open", hit
        else:
            status, evidence = "meets", hit
        items.append({"item": item, "status": status, "evidence": evidence[1] if evidence else None,
                      "where": evidence[0] if evidence else None, "rule": line})
        if evidence:
            sources.append(evidence[2])
    bad = [i for i in items if i["status"] != "meets"]
    summary = (f"{po['po_id']} against {spec}: {len(items) - len(bad)} of {len(items)} checks met"
               + (f"; not met or open: {', '.join(i['item'] for i in bad)}" if bad else ""))
    return {"specialist": "spec_check_specialist", "mock": True, "summary": summary,
            "answer": {"po_id": po["po_id"], "spec_ref": spec, "items": items}, "sources": sources, "confidence": MOCK_CONF}


def spec_check_check(conn: sqlite3.Connection, inputs: dict[str, Any], out: dict[str, Any]) -> list[dict[str, Any]]:
    """An item that is missing or left open goes to a person; the conductor never decides compliance itself."""
    a, flags = out["answer"], []
    for i in a["items"]:
        if i["status"] == "meets":
            continue
        srcs = [_doc(SPEC_FILE, i["rule"]), {"type": "spec", "ref": a["spec_ref"]}]   # what was required
        if i["evidence"]:   # and what the offer says instead
            srcs += [s for s in out["sources"] if (s.get("locator") or {}).get("quote") == i["evidence"]]
        what = (f"the offer says \"{i['evidence']}\" ({i['where']})" if i["status"] == "open"
                else "nothing in the PO or the quote shows it")
        flags.append({"code": "missing_input", "entity": a["po_id"], "specialist": out["specialist"],
                      "message": f"{a['po_id']} against {a['spec_ref']}: \"{i['item']}\" is {i['status']}: {what}. "
                                 "A person must resolve it before the shop drawings are approved",
                      "sources": srcs})
    return flags


# ------------------------------------------------------------------ registry and checks

@dataclass(frozen=True)
class Specialist:
    name: str
    run: Callable[[sqlite3.Connection, dict[str, Any], str], dict[str, Any]]
    cross_check: Callable[[sqlite3.Connection, dict[str, Any], dict[str, Any]], list[dict[str, Any]]]
    output_schema: dict[str, Any]


SPECIALISTS: dict[str, Specialist] = {
    "lead_time_specialist": Specialist(
        "lead_time_specialist", lead_time_run, lead_time_check,
        _schema({"type": "object", "required": ["equipment", "p10_weeks", "p50_weeks", "p90_weeks"],
                 "properties": {"p10_weeks": {"type": "integer", "minimum": 0}, "p50_weeks": {"type": "integer"},
                                "p90_weeks": {"type": "integer"}}})),
    "spec_check_specialist": Specialist(
        "spec_check_specialist", spec_check_run, spec_check_check,
        _schema({"type": "object", "required": ["po_id", "spec_ref", "items"],
                 "properties": {"items": {"type": "array", "minItems": 1, "items": {
                     "type": "object", "required": ["item", "status"],
                     "properties": {"status": {"enum": ["meets", "open", "missing"]}}}}}})),
}


def validate(conn: sqlite3.Connection, sp: Specialist, out: Any) -> list[str]:
    """Problems with a specialist's answer. Any problem means the answer is not used."""
    errs = [f"{'/'.join(map(str, e.path)) or 'answer'}: {e.message}"
            for e in jsonschema.Draft202012Validator(sp.output_schema).iter_errors(out)]
    if errs:
        return errs
    a = out["answer"]
    if "p10_weeks" in a and not a["p10_weeks"] <= a["p50_weeks"] <= a["p90_weeks"]:
        errs.append("answer: P10 <= P50 <= P90 does not hold")
    errs += [f"source: {e}" for s in out["sources"] for e in citations.check_source(conn, s)]
    return errs


REFERENCE_FILES = {"lead_time_specialist": LEAD_TIME_FILE, "spec_check_specialist": SPEC_FILE}
CHECKS = ["answer must match the output schema", "every source must exist; quotes word for word",
          "cross-checked against the project records; a disagreement goes to a person"]


def describe() -> dict[str, Any]:
    """What each specialist takes in and returns (for Amber / Claude Desktop), with its reference file as the source."""
    from foreman.tools import TOOLS_BY_NAME

    rows = [{"name": n, "mock": True, "description": TOOLS_BY_NAME[n]["description"],
             "takes_in": TOOLS_BY_NAME[n]["input_schema"], "returns": sp.output_schema["properties"]["answer"],
             "checks": CHECKS, "reference": f"data/project_alpha/{REFERENCE_FILES[n]} (SYNTHETIC, not market data)"}
            for n, sp in SPECIALISTS.items()]
    return {"rows": rows, "sources": [{"type": "document", "ref": REFERENCE_FILES[n]} for n in SPECIALISTS]}
