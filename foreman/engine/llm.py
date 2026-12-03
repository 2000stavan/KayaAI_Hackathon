"""Model layer (P4.1, F-22): one provider-agnostic call shape, strict JSON output, cost logging.

Every model call:
- asks for output matching a strict JSON schema (xAI Responses API `text.format` json_schema),
- is validated again in code (jsonschema) and rejected if it doesn't match,
- is written to the audit log as `model_called` with model, purpose, tokens, latency and cost.
The API key is never logged or echoed.

Provider (D-20): xAI Grok through the official `openai` SDK at https://api.x.ai/v1. Any other
OpenAI-compatible Responses endpoint works by changing FOREMAN_BASE_URL / FOREMAN_PROVIDER.
Tests use FakeLLM, so they never spend credits.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Protocol

from jsonschema import Draft202012Validator

from foreman.config import Config, load_config

# USD per 1M tokens (input, cached input, output) for prompts under 200k tokens, and the multiplier at
# or above 200k. Source: docs.grok.com/docs/models, read 2 Dec 2026 (D-20). Re-check before quoting costs.
PRICES: dict[str, tuple[float, float, float]] = {
    "grok-4.7": (2.00, 0.50, 6.00), "grok-4.6": (2.00, 0.50, 6.00), "grok-4.5": (2.00, 0.30, 6.00),
    "grok-4.3": (1.25, 0.20, 2.50), "grok-4.20-0309-reasoning": (1.25, 0.20, 2.50),
    "grok-4.20-0309-non-reasoning": (1.25, 0.20, 2.50),
}
LONG_PROMPT_TOKENS, LONG_PROMPT_MULTIPLIER = 200_000, 2.0


class LLMError(RuntimeError):
    """The model call failed or returned something that isn't valid structured output."""


class LLMNotConfigured(LLMError):
    """No API key / provider configured. Model-backed steps can't run."""


@dataclass
class LLMResult:
    data: dict[str, Any]
    model: str
    input_tokens: int = 0
    cached_tokens: int = 0
    output_tokens: int = 0
    reasoning_tokens: int = 0
    latency_ms: int = 0
    usd: float = 0.0


class LLM(Protocol):
    name: str

    def complete_json(self, *, purpose: str, system: str, user: str, schema_name: str,
                      schema: dict[str, Any]) -> LLMResult:
        ...


def cost_usd(model: str, input_tokens: int, cached_tokens: int, output_tokens: int) -> float:
    """Cost from our price table. Unknown model -> 0.0 (reported as 'price unknown' by callers)."""
    base = model.removesuffix("-latest").removeprefix("x-ai/")   # OpenRouter names it "x-ai/grok-4.7", same price
    if base not in PRICES:
        return 0.0
    p_in, p_cached, p_out = PRICES[base]
    mult = LONG_PROMPT_MULTIPLIER if input_tokens >= LONG_PROMPT_TOKENS else 1.0
    uncached = max(0, input_tokens - cached_tokens)
    return round(mult * (uncached * p_in + cached_tokens * p_cached + output_tokens * p_out) / 1_000_000, 6)


def _validate(schema: dict[str, Any], data: Any, purpose: str) -> None:
    errs = sorted(Draft202012Validator(schema).iter_errors(data), key=lambda e: list(e.absolute_path))
    if errs:
        detail = "; ".join(f"{'/'.join(map(str, e.absolute_path)) or '<root>'}: {e.message}" for e in errs[:5])
        raise LLMError(f"{purpose}: model output doesn't match its schema: {detail}")


def _usage_int(usage: Any, *names: str) -> int:
    for n in names:
        v = getattr(usage, n, None) if not isinstance(usage, dict) else usage.get(n)
        if v is not None:
            return int(v)
    return 0


def _detail(usage: Any, block: str, name: str) -> int:
    d = getattr(usage, block, None) if not isinstance(usage, dict) else usage.get(block)
    if d is None:
        return 0
    v = getattr(d, name, None) if not isinstance(d, dict) else d.get(name)
    return int(v or 0)


class OpenAICompatibleLLM:
    """xAI Grok (default) or any endpoint implementing the Responses API with json_schema output."""

    def __init__(self, cfg: Config, client: Any | None = None):
        if client is None:
            if not cfg.api_key:
                raise LLMNotConfigured("No API key: set XAI_API_KEY (provider xai) or FOREMAN_API_KEY (provider "
                                       "openai_compatible, e.g. OpenRouter) in .env (see .env.example).")
            import openai

            client = openai.OpenAI(api_key=cfg.api_key, base_url=cfg.base_url, timeout=cfg.llm_timeout_seconds)
        self.client = client
        self.model = cfg.model
        self.effort = cfg.reasoning_effort
        self.name = f"{cfg.provider}:{cfg.model}"

    def complete_json(self, *, purpose: str, system: str, user: str, schema_name: str,
                      schema: dict[str, Any]) -> LLMResult:
        t0 = time.monotonic()
        try:
            resp = self.client.responses.create(
                model=self.model,
                instructions=system,
                input=user,
                text={"format": {"type": "json_schema", "name": schema_name, "schema": schema, "strict": True}},
                reasoning={"effort": self.effort},
                store=False,
            )
        except Exception as e:  # network, auth, rate limit: never include request contents or the key
            raise LLMError(f"{purpose}: model call failed ({type(e).__name__}: {str(e)[:200]})") from e
        latency = int((time.monotonic() - t0) * 1000)
        text = getattr(resp, "output_text", None) or ""
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise LLMError(f"{purpose}: model did not return JSON") from e
        _validate(schema, data, purpose)
        usage = getattr(resp, "usage", None) or {}
        in_t = _usage_int(usage, "input_tokens", "prompt_tokens")
        out_t = _usage_int(usage, "output_tokens", "completion_tokens")
        cached = _detail(usage, "input_tokens_details", "cached_tokens") or _detail(usage, "prompt_tokens_details", "cached_tokens")
        reasoning = _detail(usage, "output_tokens_details", "reasoning_tokens") or _detail(usage, "completion_tokens_details", "reasoning_tokens")
        nano = _usage_int(usage, "cost_in_nano_usd")
        usd = round(nano / 1e9, 6) if nano else cost_usd(getattr(resp, "model", None) or self.model, in_t, cached, out_t)
        return LLMResult(data, getattr(resp, "model", None) or self.model, in_t, cached, out_t, reasoning, latency, usd)


@dataclass
class FakeLLM:
    """Test double. `responses` maps purpose -> dict, list of dicts (consumed in order), or callable(user)->dict."""

    responses: dict[str, Any] = field(default_factory=dict)
    name: str = "fake:test"
    calls: list[dict[str, Any]] = field(default_factory=list)

    def complete_json(self, *, purpose: str, system: str, user: str, schema_name: str,
                      schema: dict[str, Any]) -> LLMResult:
        self.calls.append({"purpose": purpose, "system": system, "user": user, "schema_name": schema_name})
        r = self.responses.get(purpose)
        if r is None:
            raise LLMError(f"FakeLLM has no response for purpose {purpose!r}")
        if isinstance(r, list):
            if not r:
                raise LLMError(f"FakeLLM ran out of responses for {purpose!r}")
            r = r.pop(0)
        data = r(user) if callable(r) else json.loads(json.dumps(r))
        _validate(schema, data, purpose)
        return LLMResult(data, "fake-model", input_tokens=len(system + user) // 4, output_tokens=len(json.dumps(data)) // 4,
                         latency_ms=1, usd=0.0)


def make_llm(cfg: Config | None = None) -> LLM:
    cfg = cfg or load_config()
    if cfg.provider not in ("xai", "openai_compatible"):
        raise LLMNotConfigured(f"Unknown provider {cfg.provider!r} (supported: xai, openai_compatible)")
    return OpenAICompatibleLLM(cfg)


def call(conn, llm: LLM, *, purpose: str, system: str, user: str, schema_name: str, schema: dict[str, Any],
         job_id: str | None = None, step_id: str | None = None, retries: int = 1) -> dict[str, Any]:
    """Call the model, log it (model_called), retry once on a bad or failed response. Returns the data."""
    from foreman.store import audit
    from foreman.store.db import tx

    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            r = llm.complete_json(purpose=purpose, system=system, user=user, schema_name=schema_name, schema=schema)
        except LLMNotConfigured:
            raise
        except LLMError as e:
            last = e
            with tx(conn):
                audit.write(conn, "model_called", f"Model call for {purpose} failed (attempt {attempt + 1}): {e}",
                            job_id=job_id, step_id=step_id,
                            data={"model": llm.name, "purpose": purpose, "ok": False, "error": str(e)[:300]})
            continue
        with tx(conn):
            audit.write(conn, "model_called",
                        f"Model call for {purpose}: {r.input_tokens} in / {r.output_tokens} out tokens, "
                        f"{r.latency_ms} ms, ${r.usd:.4f}.", job_id=job_id, step_id=step_id,
                        data={"model": r.model, "purpose": purpose, "ok": True, "input_tokens": r.input_tokens,
                              "cached_tokens": r.cached_tokens, "output_tokens": r.output_tokens,
                              "reasoning_tokens": r.reasoning_tokens, "latency_ms": r.latency_ms, "usd": r.usd})
        return r.data
    raise LLMError(f"{purpose}: gave up after {retries + 1} attempt(s): {last}")


def cost_summary(conn, job_id: str | None = None) -> dict[str, Any]:
    """Totals for the Report.cost block, from model_called audit entries."""
    sql, args = "SELECT data_json FROM audit_log WHERE type='model_called'", []
    if job_id:
        sql, args = sql + " AND job_id=?", [job_id]
    calls = [json.loads(r[0]) for r in conn.execute(sql, args)]
    ok = [c for c in calls if c.get("ok")]
    return {"model_calls": len(ok), "input_tokens": sum(c.get("input_tokens", 0) for c in ok),
            "cached_tokens": sum(c.get("cached_tokens", 0) for c in ok),
            "output_tokens": sum(c.get("output_tokens", 0) for c in ok),
            "usd": round(sum(c.get("usd", 0.0) for c in ok), 6),
            "wall_seconds": round(sum(c.get("latency_ms", 0) for c in ok) / 1000, 2)}
