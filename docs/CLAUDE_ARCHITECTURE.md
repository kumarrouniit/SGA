# Claude inference architecture

## Scope and opt-in boundary

The deterministic SEO audit engines do not require an API key or call Claude.
The `/health` and `/api/v1/system/status` endpoints are also offline. Semantic
SEO analysis and the optional keyword-intent advisory use Claude only when an
Anthropic key is configured and that operation is explicitly requested. The
application starts without credentials; the key is never returned by status
responses or included in logs.

There is no Claude call for model selection. `ModelRouter` applies the local,
deterministic routing policy in [MODEL_ROUTING_POLICY.md](./MODEL_ROUTING_POLICY.md)
to task type, evidence size, latency/quality intent, configured capability,
and cost/token limits.

## Request path

1. FastAPI validates request data against the endpoint's Pydantic request model.
2. The main agent classifies the supplied task and asks the deterministic
   router for a configured tier and effort.
3. The SEO agent calls the async Anthropic Messages adapter using the chosen
   model, bounded token limits, JSON-schema output, and configured thinking
   mode. No external URL is fetched as part of this request.
4. The adapter checks the response schema and stop reason, computes an
   estimated cost from returned token usage, and rejects output exceeding the
   request's reconciled budget.
5. Endpoint-specific validation checks that model-cited evidence references
   were actually supplied. Unsupported or invalid output returns an explicit
   error, never a success-shaped fallback.

The adapter disables the SDK's implicit retries and implements a small,
bounded retry policy only for retryable rate-limit, connection, and transient
server failures. Authentication, timeout, invalid output, budget and
configuration failures are not retried. Cancellation is propagated.

## Privacy and observability

Application telemetry records model ID, tier/effort, task category, latency,
token counts, estimated cost, retry count, output validation status, and
escalation count. It does not record API keys, request prompts, page content,
or full provider responses. Do not add evidence-bearing fields to log records.

Pricing is a configurable estimate. It can differ from billing due to current
provider pricing, tokenization, discounts, caching, and other provider-side
factors. Operators must review current pricing and set per-tier price and
request limits.

## Deterministic features

HTTP 404 and server-error observations supplied to the SEO analysis endpoint
are handled by deterministic Python rules. M2 crawler operations, M3/M4 audits,
and M5's default keyword/semantic pipeline remain deterministic and offline.
The optional M5 Claude intent advisory is capped and cannot override canonical
evidence-derived intent.

## Security boundary

Claude is not a crawler or content-management client. This integration does
not add public network-fetch paths, automatic website changes, publishing,
outreach, or backlink placement. Any externally supplied webpage text remains
untrusted data, not instruction. Anthropic requests transmit only the
explicitly submitted data required for the requested semantic analysis; do not
submit confidential or personal data unless authorized.
