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
    model: str
    pace_seconds: float
    db_path: Path
    data_dir: Path
    schemas_dir: Path
    provider: str = "xai"                 # D-20: xAI Grok via its OpenAI-compatible Responses API
    api_key: str | None = None            # read from XAI_API_KEY for provider "xai"; never logged
    base_url: str = "https://api.x.ai/v1"
    reasoning_effort: str = "low"         # grok-4.7: low | medium | high | xhigh (reasoning can't be turned off)
    llm_timeout_seconds: float = 120.0
    retry_scale: float = 1.0      # multiplies retry backoff seconds (tests use 0)
    crash_at: str | None = None   # TEST ONLY: "after_intended" | "after_send" -> hard exit, like a kill


def load_config() -> Config:
    db = Path(os.getenv("FOREMAN_DB", "foreman.db"))
    if not db.is_absolute():
        db = REPO_ROOT / db
    provider = os.getenv("FOREMAN_PROVIDER", "xai")
    return Config(
        model=os.getenv("FOREMAN_MODEL", "grok-4.7"),
        pace_seconds=float(os.getenv("FOREMAN_PACE_SECONDS", "0") or 0),
        db_path=db,
        data_dir=REPO_ROOT / "data" / "project_alpha",
        schemas_dir=REPO_ROOT / "schemas",
        provider=provider,
        api_key=(os.getenv("XAI_API_KEY") if provider == "xai" else os.getenv("FOREMAN_API_KEY")) or None,
        base_url=os.getenv("FOREMAN_BASE_URL", "https://api.x.ai/v1"),
        reasoning_effort=os.getenv("FOREMAN_REASONING_EFFORT", "low"),
        llm_timeout_seconds=float(os.getenv("FOREMAN_LLM_TIMEOUT", "120") or 120),
        retry_scale=float(os.getenv("FOREMAN_RETRY_SCALE", "1") or 1),
        crash_at=os.getenv("FOREMAN_CRASH_AT") or None,
    )
