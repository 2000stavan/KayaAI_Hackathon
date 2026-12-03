"""Promise candidate extraction (P5.1): the ONE model-driven part of the Promise Ledger.

An Extractor reads one message and proposes PromiseCandidate dicts (docs/06 section 10). It only
proposes: every candidate then goes through code checks (verify.py, dates.py, ledger.py) and is
rejected if its quote isn't in the message word for word.

- RecordedExtractor replays saved candidates per message id. It's used for tests and offline
  runs. The saved file is HAND-WRITTEN by the team as a stand-in for model output, and says so.
- The model-backed extractor arrives in P4 (engine/llm.py) and implements the same interface.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Protocol

from foreman import schemas


class Extractor(Protocol):
    name: str

    def extract(self, message: dict[str, Any]) -> list[dict[str, Any]]:
        ...


class RecordedExtractor:
    def __init__(self, path: Path | str):
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        self.name = f"recorded:{Path(path).name}"
        self._by_msg: dict[str, list[dict[str, Any]]] = data.get("messages", {})

    def extract(self, message: dict[str, Any]) -> list[dict[str, Any]]:
        return [dict(c) for c in self._by_msg.get(message["message_id"], [])]


CANDIDATES_OUT = {
    "type": "object", "additionalProperties": False, "required": ["candidates"],
    "properties": {"candidates": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["quote", "promisor_hint", "promisee_hint", "deliverable", "due_text", "entity_hint"],
        "properties": {"quote": {"type": "string"}, "promisor_hint": {"type": "string"}, "promisee_hint": {"type": "string"},
                       "deliverable": {"type": "string"}, "due_text": {"type": "string"},
                       "entity_hint": {"type": ["string", "null"]}}}}},
}

EXTRACT_SYSTEM = """You read one construction project email and list the commitments (promises) the SENDER makes.
A promise is the sender committing to deliver or do something, e.g. "we will have the drawings to you by Friday".
Rules:
- quote: copy the commitment EXACTLY, character for character, as one continuous span of the email body. Never
  paraphrase, shorten inside, or fix typos. If you can't quote it exactly, leave it out.
- due_text: the time phrase exactly as written ("by Friday", "early next week", "March 18"), or "" if no time is given.
- Conditional promises count ("once that's settled we can send it in 2 weeks"): quote the committing part.
- entity_hint: the ID of the item the promise is ABOUT, not just any ID that appears in the email. Use an ID named
  in the email or its subject, or one from items_from_sender_company when the promise clearly refers to that item
  (e.g. "the computer room AC unit submittal" -> the submittal with that description). Use null if unsure.
- Do NOT include: questions, quote terms or lead-time conditions, price information, out-of-office notices, or
  things other people promised.
- If there are no promises, return an empty list."""


class ModelExtractor:
    """Model-backed extractor (P5.1). Its output still goes through every code check in ledger.py."""

    def __init__(self, llm: Any, conn: Any):
        self.llm = llm
        self.conn = conn
        self.name = f"model:{getattr(llm, 'name', 'llm')}"

    def extract(self, message: dict[str, Any]) -> list[dict[str, Any]]:
        from foreman.engine import llm as llm_mod

        payload = {k: message.get(k) for k in ("message_id", "sim_date", "from", "to", "subject", "body")}
        payload["items_from_sender_company"] = self._sender_items(message.get("from"))
        user = json.dumps(payload, indent=1)
        out = llm_mod.call(self.conn, self.llm, purpose="extract_promises", system=EXTRACT_SYSTEM, user=user,
                           schema_name="promise_candidates", schema=CANDIDATES_OUT)
        return out["candidates"]

    def _sender_items(self, email: str | None) -> list[dict[str, str]]:
        """Real submittals and POs of the sender's company, so the model can name the right ID (the linker
        still checks the ID exists and belongs to that vendor)."""
        row = self.conn.execute("SELECT vendor_id FROM contacts WHERE email=?", (email,)).fetchone() if email else None
        if not row or row[0] == "INTERNAL":
            return []
        v = row[0]
        return ([{"id": r[0], "description": r[1]} for r in self.conn.execute(
                    "SELECT submittal_id, description FROM submittals WHERE vendor_id=? ORDER BY submittal_id", (v,))]
                + [{"id": r[0], "description": r[1]} for r in self.conn.execute(
                    "SELECT po_id, description FROM pos WHERE vendor_id=? ORDER BY po_id", (v,))])


def valid_candidates(cands: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Split model output into schema-valid candidates and error strings."""
    ok, bad = [], []
    for c in cands:
        errs = schemas.errors("PromiseCandidate", c)
        (bad.append("; ".join(errs)) if errs else ok.append(c))
    return ok, bad
