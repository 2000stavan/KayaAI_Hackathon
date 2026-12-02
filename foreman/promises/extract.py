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


def valid_candidates(cands: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Split model output into schema-valid candidates and error strings."""
    ok, bad = [], []
    for c in cands:
        errs = schemas.errors("PromiseCandidate", c)
        (bad.append("; ".join(errs)) if errs else ok.append(c))
    return ok, bad
