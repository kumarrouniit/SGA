# Deterministic Claude model routing policy

## Tiers and default task map

The router makes no model call:

| Tier | Default model | Main tasks |
| --- | --- | --- |
| `fast` | `claude-haiku-5-5` | Simple classification and keyword intent |
| `balanced` | `claude-sonnet-5-5` | Content evaluation and ordinary semantic analysis |
| `advanced` | `claude-opus-5-5` | Complex strategy or high-quality analysis with large evidence |

Model IDs, advertised context/output limits, allowed reasoning efforts,
structured-output support, thinking modes, token prices, and per-request
limits are configurable by tier. Defaults are an operator starting point, not
a guarantee that a particular account or model version supports those
settings. Keep the registry synchronized with Anthropic's current model
documentation before changing model IDs.

## Selection and effort

1. `simple_classification` and `keyword_intent` use the fast tier.
2. `complex_strategy` uses the advanced tier.
3. High-quality tasks with more than 12,000 evidence characters use advanced.
4. Other content evaluation uses balanced. Routine low-latency requests use
   fast.
5. Effort is low for routine or low-latency tasks, high for high-quality tasks,
   and medium otherwise. The route is rejected if the tier does not advertise
   that configured effort or lacks structured-output support.
6. The tier's configured thinking mode is passed as declared; it is not
   inferred by a second model call.

An evidence length estimate of one token per four characters is used for
preflight budgets. It is intentionally approximate. The router enforces
configured input and output caps, model context limits, request cost ceilings,
and audit-wide ceilings before calling the provider.

## Escalation

At most one escalation is allowed, only after a schema/output validation
failure on a high-quality task after exactly one prior model call. Escalation
selects the next configured tier and is refused if that tier is unavailable or
the combined estimated request cost exceeds the audit limit. No escalation
occurs for timeouts, provider errors, rate limits, authentication errors, or
budget rejection. A successful JSON parse is not enough to bypass endpoint
evidence-reference validation.

## Cost governance

Per-tier input, output, cache-read, cache-write prices, request ceilings, the
overall request ceiling, and audit-wide ceiling are configurable settings.
After a successful provider response, usage is reconciled against the selected
tier's configured prices and request ceiling. Cost values are estimates rather
than invoice guarantees. Set conservative limits and validate prices against
current Anthropic terms before enabling paid inference.

## Configuration

See `.env.example` for all deployment-facing settings. At minimum:

```dotenv
ANTHROPIC_API_KEY=
SGA_CLAUDE_FAST_MODEL=claude-haiku-5-5
SGA_CLAUDE_BALANCED_MODEL=claude-sonnet-5-5
SGA_CLAUDE_ADVANCED_MODEL=claude-opus-5-5
SGA_CLAUDE_MAX_INPUT_TOKENS=32000
SGA_CLAUDE_MAX_OUTPUT_TOKENS=1024
SGA_CLAUDE_REQUEST_COST_LIMIT_USD=0.10
SGA_CLAUDE_AUDIT_COST_LIMIT_USD=0.50
```

An absent key disables actual Claude calls without preventing application
startup, health checks, or deterministic offline audits.
