# Ollama-to-Claude migration

## Migration status

M5.1 replaces runtime Ollama inference with a lazy asynchronous Anthropic
adapter and deterministic three-tier routing. Claude calls remain opt-in
through `ANTHROPIC_API_KEY` / `SGA_ANTHROPIC_API_KEY`; an unset key does not
prevent application startup or deterministic offline analysis.

The Ollama runtime dependency and its active benchmark are removed. The prior
Ollama measurement record remains in
[PERFORMANCE_BASELINE.md](./PERFORMANCE_BASELINE.md), labeled as historical
and not representative of current runtime behavior. Historical local model
results are not used to claim Claude quality, latency, or cost.

## Configuration changes

Remove `SGA_OLLAMA_*` entries from deployment configuration. Configure the
Anthropic key through a secret store or a local untracked `.env` file, then
review model IDs, model capabilities, tier token prices, timeouts, retry
limits, and cost ceilings. Consult the current Anthropic model/pricing
documentation before enabling paid calls. The code's configured prices are
estimates; they do not fix or guarantee account billing.

Without a key:

- FastAPI starts.
- `/health`, `/api/v1/system/status`, crawler, and deterministic M2-M5 audit
  features do not contact Anthropic.
- Semantic inference requests fail explicitly with a configuration response.
- Supplied HTTP 404 and 5xx SEO status evidence continues to be handled
  deterministically.

## Test strategy

The normal suite uses a fake async Claude adapter; it sends no paid request.
Adapter tests validate JSON-schema output, truncation, timeout, usage/cost
reconciliation, and route decisions. The live smoke test is skipped unless
both `SGA_RUN_CLAUDE_INTEGRATION=1` and `ANTHROPIC_API_KEY` are set. That test
may incur charges; run it only with explicit authorization and an account
budget.

Run:

```sh
uv run --locked --no-sync pytest -q
uv run --locked --no-sync ruff check .
uv run --locked --no-sync python scripts/benchmark_claude.py
```

The benchmark is entirely mocked and intentionally measures application
overhead, not Anthropic network/model latency.

## Operational safeguards

No Anthropic connectivity check occurs at startup or in status endpoints.
Provider prompts/responses are not logged. Retries are bounded and limited to
transient provider failures. Explicit output validation and supplied-evidence
checks remain mandatory. This migration does not enable a production crawl,
write to any site, publish, contact publishers, or implement M6.
