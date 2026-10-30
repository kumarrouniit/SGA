# Deterministic Claude model routing policy

## Approved model capabilities

The versioned allowlist in `sga.llm.model_registry` is
`anthropic-models-2026-10-15`. It is based on Anthropic's
[model overview](https://platform.claude.com/docs/en/models/overview),
[effort](https://platform.claude.com/docs/en/build-with-claude/effort),
[thinking](https://platform.claude.com/docs/en/build-with-claude/thinking),
and [structured outputs](https://platform.claude.com/docs/en/build-with-claude/structured-outputs)
documentation. The approved public Claude API IDs and registered limits are:

| Tier | Approved model ID | Context | Max output | Supported effort | Thinking | Structured JSON |
| --- | --- | ---: | ---: | --- | --- | --- |
| `fast` | `claude-haiku-5-5` | 1,000,000 | 128,000 | low, medium, high, max | adaptive or omitted | yes |
| `balanced` | `claude-sonnet-5-5` | 1,000,000 | 128,000 | low, medium, high, max | adaptive or omitted | yes |
| `advanced` | `claude-opus-5-5` | 1,000,000 | 128,000 | low, medium, high, max | adaptive or omitted | yes |

The registry is the authority for capabilities. Environment variables may
select an approved model and narrow its configured context, output, effort,
thinking, or structured-output availability; they cannot approve unknown model
IDs or claim unsupported capabilities. Unknown IDs, incompatible values, or
limits above the registered provider limits fail closed. Recheck Anthropic's
documentation and update the registry version explicitly when approving a
model change.

## Tier and effort routing

The router makes no model-selection call. Selection is deterministic:

| Task / quality | Tier |
| --- | --- |
| `simple_classification`, `keyword_intent` | `fast` |
| `complex_strategy` | `advanced` |
| High-quality evidence over 12,000 characters | `advanced` |
| Other content evaluation / ordinary semantic analysis | `balanced` |
| Routine task with low-latency preference | `fast` |

Effort is selected independently and then validated against the selected
model's registered and configured capabilities:

| Quality | Latency preference | Effort |
| --- | --- | --- |
| routine | any | low |
| high | any | high |
| normal | low | low |
| normal | standard or relaxed | medium |

A latency preference never lowers effort on a high-quality task. Unsupported
effort or thinking values produce a configuration error rather than a silent
downgrade. Adaptive thinking is sent when configured; `none` omits the
thinking field. Structured JSON output remains required by the client.

## Token preflight

Before routing and again before dispatch, the implementation bounds the actual
system prompt, user evidence, Anthropic-converted response schema, and request
framing. It counts UTF-8 bytes plus a 512-token framing margin; this is
intentionally more conservative than a characters-divided-by-four estimate.
The bound must fit the configured input ceiling and model context window. It is
not a provider invoice or tokenizer count. The implementation makes no
token-counting API call, so ordinary tests and offline audits do not access
Anthropic. Anthropic's
[token-counting endpoint](https://platform.claude.com/docs/en/build-with-claude/token-counting)
can be added only as a separately authorized opt-in.

The adapter validates Pydantic schema structure and local references before
using Anthropic's supported SDK schema transformer. Provider-side unsupported
validation keywords are not assumed to remain enforced by constrained output;
the unmodified Pydantic model is always applied after JSON decoding. Schema
conversion failures and deterministic HTTP 400 invalid-schema responses are
configuration errors and are not retried.

## Cost and concurrency budgets

The effective per-attempt limit is the minimum of the caller/task limit,
selected-tier limit, global `SGA_CLAUDE_REQUEST_COST_LIMIT_USD`, configured
audit limit, and currently remaining audit budget. Before every Messages API
attempt (including each retry), the adapter atomically reserves a conservative
maximum based on the input bound, full output ceiling, and the highest
applicable uncached-input, cache-read, or cache-creation price. Cache savings
are not assumed for the reservation. When the input crosses the configured
large-prompt threshold, the corresponding large-prompt output price is also
used for both the reservation and reconciled usage estimate.

Each logical audit tracks confirmed usage and in-flight reservations across
validation retries and escalation. Provider usage is reconciled after every
response. If an attempt fails without usage data, its full reservation remains
charged to that audit because its billable status cannot be established.
Overlapping audits also reserve atomically against one shared audit ceiling;
one request cannot spend another in-flight request's reserved budget. Once all
overlapping audits finish, the shared ceiling starts a fresh concurrency
window. No ongoing/monthly spend ledger is claimed.

### Current Anthropic pricing defaults (USD per million tokens)

The pricing version is `anthropic-pricing-2026-10-15`. See the official
[pricing page](https://platform.claude.com/docs/en/about-claude/pricing) before
changing prices or enabling paid inference.

| Tier | Uncached input | Output | Cache read | 5-minute cache creation | 1-hour cache creation |
| --- | ---: | ---: | ---: | ---: | ---: |
| `fast` (up to 100K input) | 0.10 | 0.50 | 0.01 | 0.125 | 0.20 |
| `fast` (over 100K input) | 0.50 | 2.50 | 0.05 | 0.625 | 1.00 |
| `balanced` | 2.00 | 10.00 | 0.10 | 2.50 | 4.00 |
| `advanced` | 4.00 | 20.00 | 0.20 | 5.00 | 8.00 |

The adapter treats uncached input, cache reads, 5-minute cache writes, and
1-hour cache writes as separate usage categories. If the provider returns only
the aggregate cache-creation field, it is priced at the more conservative
1-hour rate. Above 100K input tokens, Haiku's higher input/cache rates apply.
Negative and nonfinite prices are rejected. Prices are operator-configurable
estimates; reported usage multiplied by those prices is **not actual billed
cost** and does not account for invoice adjustments or account-specific terms.

## Retries and escalation

Transient network/provider retries are bounded by `SGA_CLAUDE_MAX_RETRIES`.
Each dispatch reserves budget independently; no paid model-selection call is
made. At most one model escalation is allowed following a validation failure
on a high-quality task after exactly one prior call. Escalation preserves the
initial task, starts from the prior tier, and is allowed only if the
conservative maximum fits the remaining request and audit budgets. No
escalation occurs for timeouts, provider errors, authentication errors, or
budget rejection.

## Configuration and offline tests

See `.env.example` for deployment settings. Keep the API key unset for
deterministic audits and normal tests:

```dotenv
ANTHROPIC_API_KEY=
SGA_CLAUDE_FAST_MODEL=claude-haiku-5-5
SGA_CLAUDE_BALANCED_MODEL=claude-sonnet-5-5
SGA_CLAUDE_ADVANCED_MODEL=claude-opus-5-5
SGA_CLAUDE_MAX_INPUT_TOKENS=32000
SGA_CLAUDE_MAX_OUTPUT_TOKENS=1024
SGA_CLAUDE_REQUEST_COST_LIMIT_USD=0.10
SGA_CLAUDE_AUDIT_COST_LIMIT_USD=0.50
SGA_CLAUDE_FAST_CACHE_WRITE_1H_USD_PER_MILLION=0.20
SGA_CLAUDE_BALANCED_CACHE_WRITE_1H_USD_PER_MILLION=4.0
SGA_CLAUDE_ADVANCED_CACHE_WRITE_1H_USD_PER_MILLION=8.0
```

Run tests and Ruff without enabling live integration:

```sh
uv run --locked --no-sync pytest -q
uv run --locked --no-sync ruff check .
```

The separately marked live smoke test may incur charges and remains opt-in;
see the test instructions in the [README](../README.md).
