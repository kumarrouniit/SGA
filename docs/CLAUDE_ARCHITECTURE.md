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
   router for an allowlisted tier and compatible effort. The registry is
   versioned and unknown model IDs fail closed.
3. The SEO agent calls the async Anthropic Messages adapter using the chosen
   model, bounded token limits, JSON-schema output, and configured thinking
   mode. No external URL is fetched as part of this request.
4. The adapter converts the Pydantic schema through Anthropic's SDK schema
   transformer after checking the source keywords, references, and shape. It
   keeps the original Pydantic model for strict post-response validation, so
   provider-unsupported constraints (for example `maxItems`) remain enforced
   locally. Unsafe conversions and deterministic provider schema errors fail
   as configuration errors without retries.
5. Before dispatch, the adapter verifies the complete serialized prompt and
   converted schema against a UTF-8-byte-based input bound with framing margin.
   It reserves the maximum possible input/output cost atomically. Each response
   reconciles that reservation using Anthropic's uncached, cache-read,
   5-minute cache-creation, and 1-hour cache-creation usage fields. Attempts
   without usage remain charged at their full reservation.
6. Endpoint-specific validation checks that model-cited evidence references
   were actually supplied. Unsupported or invalid output returns an explicit
   error, never a success-shaped fallback.

The adapter disables the SDK's implicit retries and implements a small,
bounded retry policy only for retryable rate-limit, connection, and transient
server failures. Every retry reserves independently, and retry/escalation spend
is cumulative within the logical audit. The effective cap is the minimum of
the task, tier, global request, audit, and remaining audit budgets. Overlapping
audits use a shared, atomic reservation ceiling. Authentication, timeout,
invalid output, budget and configuration failures are not retried.
Cancellation is propagated.

## Privacy and observability

Application telemetry records model ID, tier/effort, task category, latency,
token counts, usage-based cost estimate, retry count, output validation
status, and escalation count. Neither preflight nor telemetry cost estimates
are actual billed amounts. It does not record API keys, request prompts, page
content, or full provider responses. Do not add evidence-bearing fields to
log records.

Token preflight uses a conservative local bound and does not call the token
counting endpoint. Ordinary tests remain offline and do not make paid model
calls. Pricing defaults and cache-duration categories are documented in
[MODEL_ROUTING_POLICY.md](./MODEL_ROUTING_POLICY.md); usage multiplied by
configured prices remains an estimate and can differ from the invoice.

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
