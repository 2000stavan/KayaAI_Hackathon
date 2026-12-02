"""Load the shared JSON Schemas and validate objects against a named format."""

from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from jsonschema import Draft202012Validator

from foreman.config import REPO_ROOT

SCHEMA_PATH = REPO_ROOT / "schemas" / "foreman.schema.json"


@lru_cache(maxsize=1)
def _root() -> dict[str, Any]:
    root = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))  # explicit: Windows defaults to cp1252
    Draft202012Validator.check_schema(root)
    return root


def names() -> list[str]:
    return sorted(_root()["$defs"])


@lru_cache(maxsize=None)
def _validator(name: str) -> Draft202012Validator:
    root = _root()
    if name not in root["$defs"]:
        raise KeyError(f"Unknown schema: {name}")
    schema = {"$schema": root["$schema"], "$defs": root["$defs"], "$ref": f"#/$defs/{name}"}
    return Draft202012Validator(schema)


def errors(name: str, obj: Any) -> list[str]:
    """Return human-readable validation errors (empty list = valid)."""
    return [
        f"{'/'.join(str(p) for p in e.absolute_path) or '<root>'}: {e.message}"
        for e in sorted(_validator(name).iter_errors(obj), key=lambda e: list(e.absolute_path))
    ]


def validate(name: str, obj: Any) -> None:
    errs = errors(name, obj)
    if errs:
        raise ValueError(f"{name} is invalid:\n  " + "\n  ".join(errs))
