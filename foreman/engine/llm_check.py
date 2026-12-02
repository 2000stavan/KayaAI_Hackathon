"""One cheap live call to confirm the model provider works:  uv run foreman-llm-check

Extracts the promises from one seed email (MSG-0004) with the configured model, runs them through the
real quote check, and prints tokens, latency and cost. It never prints the API key.
"""

from __future__ import annotations

import sys

from foreman.config import load_config
from foreman.engine import llm as llm_mod
from foreman.promises import ledger
from foreman.promises.extract import ModelExtractor
from foreman.store.db import connect
from foreman.world.loader import load_into_db, read_dataset


def main() -> int:
    cfg = load_config()
    print(f"Provider: {cfg.provider}  model: {cfg.model}  reasoning effort: {cfg.reasoning_effort}  base URL: {cfg.base_url}")
    try:
        llm = llm_mod.make_llm(cfg)
    except llm_mod.LLMNotConfigured as e:
        print(f"NOT CONFIGURED: {e}")
        return 2
    conn = connect(":memory:")
    load_into_db(conn, read_dataset(cfg.data_dir))
    conn.execute("INSERT INTO sim_clock VALUES (1, '2027-01-11', '2027-01-11', NULL)")
    try:
        found = ledger.process_message(conn, "MSG-0004", ModelExtractor(llm, conn), "2027-01-11")
    except llm_mod.LLMError as e:
        print(f"FAILED: {e}")
        return 1
    for p in found:
        print(f"  promise: \"{p['quote']}\"  due {p['due']}  entity {p['entity']['id']}  confidence {p['confidence']['score']}")
    for r in conn.execute("SELECT summary FROM audit_log WHERE type IN ('promise_rejected','model_called') ORDER BY seq"):
        print(f"  {r[0]}")
    c = llm_mod.cost_summary(conn)
    print(f"OK: {c['model_calls']} call(s), {c['input_tokens']} in / {c['output_tokens']} out tokens, "
          f"{c['wall_seconds']} s, ${c['usd']:.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
