"""Runtime configuration, read from environment variables (and .env if present)."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(REPO_ROOT / ".env")


@dataclass(frozen=True)
class Config:
    anthropic_api_key: str | None
    model: str
    pace_seconds: float
    db_path: Path
    data_dir: Path
    schemas_dir: Path
    retry_scale: float = 1.0      # multiplies retry backoff seconds (tests use 0)
    crash_at: str | None = None   # TEST ONLY: "after_intended" | "after_send" -> hard exit, like a kill


def load_config() -> Config:
    db = Path(os.getenv("FOREMAN_DB", "foreman.db"))
    if not db.is_absolute():
        db = REPO_ROOT / db
    return Config(
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY") or None,
        model=os.getenv("FOREMAN_MODEL", "claude-sonnet-5-5"),
        pace_seconds=float(os.getenv("FOREMAN_PACE_SECONDS", "0") or 0),
        db_path=db,
        data_dir=REPO_ROOT / "data" / "project_alpha",
        schemas_dir=REPO_ROOT / "schemas",
        retry_scale=float(os.getenv("FOREMAN_RETRY_SCALE", "1") or 1),
        crash_at=os.getenv("FOREMAN_CRASH_AT") or None,
    )
