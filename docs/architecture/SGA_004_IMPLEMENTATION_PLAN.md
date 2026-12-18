# SGA-004 • Rollout proposal and acceptance

Design only. Each phase requires separate authorization. Use the existing repository. No new provider, dependency or migration is authorized here.

## Baseline and change control

Accepted working tree main at d642e412239fc499f000f9112aef559e01c4ced2, ten modified tracked, ten untracked, zero staged. Development fingerprint e8b394ce1572fbc483cdf0eb41c17e1895d9c53166733216d3247565236b7e37. Hash sorted relative paths as UTF-8, NUL then raw SHA-256 digest per file, SHA-256 over the concatenation. Use the archived 271-path source.sha256 population. Exclude these six new design files from baseline comparisons and report them separately.

|Historical SGA-003C.2 result|Accepted observation|
|---|---|
|Intent|80/80 historical, 55/56 frozen, non-abstaining 47/47|
|Semantic purpose|183/200|
|Frozen alignment|v1 120/120, v2 120/120|
|Frozen recommendations|210/210, confirmed precision 54/54, ready precision and recall 30/30 each|
|Canonical checks|11/11|
|Historical alignment|9/200 classified, topical evidence retained for 190 of 191 abstentions|
|Regression|1,325 discovered, 1,322 passed, 0 failed, 3 skipped|

These are historical observations. No fresh application suite or commercial accuracy claim. New fixture SHA-256 values:

- tests/fixtures/alignment_v2.json — f6373aed2809d8c769f049af40057beaeca8bb19fba7a2e4671ab5fe9406021d
- tests/fixtures/recommendations_v1.json — 26e5b82224f58259dde0df4f631b703641114d6ce4d688e7190efbd33870ab40

The private SGA-003C.2-Evidence archive includes sanitized evaluation artifacts, derived matrices, harnesses and the source manifest. Original standalone sandbox profile and a separate decision-ledger generator were unavailable. Isolation notes are reconstructed.

## Phasing

Keep the requested phase IDs for traceability. Order A → B → F → G → C → D → E → H. Planning in B is pure. F and G precede any dispatch because src/sga/automatic_audit.py:129–130,201–255,334–351 and src/sga/agents/seo_agent.py:95–124 show hidden writes, acquisitions or model escalation. Independently verify each effect before enabling its adapter. The existing single-worker constraint remains until tested otherwise.

Proposed new module paths below are relative to src/sga/orchestration/. Existing paths are relative to src/sga/ unless rooted in migrations or tests. All changes opt-in and dark by default. No public API change or migration except where specified. A rollback disables new ingress, fences new work, reconciles effects and retains history before reverting a flag or module binding. Do not drop stored evidence on rollback.

|Phase, dependency and objective|Proposed files|Existing integration, API and migration|Risk, required tests and exit criteria|Rollback|
|---|---|---|---|---|
|005A first. Strict contracts and versioned registry|__init__.py, contracts.py, registry.py, manifests.py|No existing file modification required. Import schemas.py StrictModel. No routes or DDL|Schema drift and accidental availability. tests/test_orchestration_registry.py round trips all 16 records, rejects unknown versions, missing validators, duplicate IDs and unclassified effects, omits I/U and unready C. No execution, I/O or import-side effects|Leave isolated package unreferenced|
|005B after A. Objective interpretation and bounded plans|objectives.py, templates.py, planner.py, dependencies.py|No existing changes. Deterministic templates and stub reasoning port only|Ambiguous goals and cycles. tests/test_orchestration_planner.py rejects incompatible edges, unknown IDs and over-limit depth. Same input produces stable plan digest. No tool calls|Disable compiler binding|
|005F after A/B. Policy, approval, cost|policy.py, approvals.py, budget.py, permits.py|Factor reusable principal checks from auth/property_access.py without changing HTTP errors. Extend config.py for disabled limits. No DDL|Privilege widening, duplicate debit. tests/test_orchestration_policy.py checks tenant isolation, revocation, spoofed roles, stale digests, cumulative limits and concurrent reservation with fake store. Deny all unknowns|Disable permit issuer, retain existing request guards|
|005G after F. Ledger, recovery and observability|store.py, models.py, recovery.py, events.py, outbox.py|Integrate database/models.py metadata, database/service.py transaction boundary and observability.py. Proposed migrations/versions/0008_workflow_ledger.py after 0007_search_segments, verify head first. No public route|Lost writes, sensitive logs. tests/test_orchestration_store.py uses disposable isolated DB only under future approval. Test upgrade, rollback compatibility, lease races, crash windows, redaction and effect reconciliation. No duplicate billed dispatch|Stop workers, keep additive tables and old readers, no destructive downgrade|
|005C after F/G. Bounded graph and scheduling|graph.py, scheduler.py, transitions.py, verification.py|No existing modifications. Internal fake adapters only|Replay and false completion. tests/test_orchestration_graph.py traverses all legal and rejected transitions, fan-in permutations, stale epochs, interruption, cancellation and expiry. Exactly one terminal record per workflow|Stop graph consumer, persist pending work|
|005D after C. SEO adapters in supplied-data mode first|seo/__init__.py, seo/analysis.py, seo/acquisition.py, seo/recommendations.py, seo/report.py|Reuse engines. Extract only required pure boundaries from keyword_audit/strategy.py and automatic_audit.py behind existing signatures. No direct legacy handler invocation|Hidden I/O and changed decisions. tests/test_seo_adapters.py uses network-denied fixtures, schema parity and coverage checks. Preserve accepted abstentions, recommendation status and all prior test identities. No external adapter enabled without separate approval|Unregister adapters, leave legacy endpoints unchanged|
|005E after D. Evidence reuse, clarification and bounded replanning|evidence.py, clarification.py, reasoning.py, synthesis.py|Reuse llm/anthropic_client.py protocol and keyword_audit/validation.py without modification. Fake model only initially|Prompt injection, false certainty, repeated acquisition. tests/test_orchestration_evidence.py checks stale scope, identical gaps, counterevidence, multilingual uncertainty and every action. No classification upgrades without evidence|Disable optional reasoning and replans, preserve verified subset|
|005H after all. Additive API, history and end-to-end verification|routes.py, views.py, service.py|Feature flag api.py create_app and config.py. Optional history.py links and separately approved web/dashboard.js, web/index.html. New routes below. No legacy payload changes, no planned DDL|Data leakage, broken clients. tests/test_workflow_api.py and tests/test_workflow_scenarios.py cover all 26 walkthroughs, role matrix, historical reads, polling, duplicate POST and compatibility. Reconcile complete isolated suite and original identities, zero unexplained regressions|Disable new routes and UI, preserve ledger, serve existing history|

Scope of the eventual 005A request should be contracts, inert declarations and offline tests only. Do not combine with planner execution, credential checks or a production registry bootstrap. Resolve approved tenant mapping, retention and paid-approver roles before F/G. If unavailable, leave the relevant functionality disabled.

## Additive HTTP and dashboard proposal

Existing /api/v1/audit-runs family in history.py:49,171,265,319,567 and web/dashboard.js:41–48 polling remain intact. No WebSocket support assumed. Proposed base /api/v1/workflows. Follow existing browser validation and authentication, no-store responses and server-bound scope. Never accept a raw ExecutionPlan, arbitrary tool invocation or client-specified actor.

|Method and suffix|Contract and behavior|
|---|---|
|POST collection|Objective text, assigned property selector, constraints, evidence handles and Idempotency-Key. Validate scope before creation, 202 ID, revision and status URI. Same key and body returns existing ID, different body 409|
|GET collection and /{id}|Scoped cursor history and status, progress counts, remaining budget, blockers, last event and revision|
|GET /{id}/tasks and /{id}/requirements|Paginated redacted task states, gaps, acceptable evidence and reasons|
|POST /{id}/clarifications and /{id}/evidence|Bound question ID or approved existing evidence handle. Revalidate type, scope and revision. No arbitrary server fetch|
|GET /{id}/approvals and POST /{id}/approvals/{request_id}|Display effect, price ceiling, digest and expiry. Authorized disposition with reason. No self-approval for paid work|
|GET /{id}/results and /{id}/verification|Verified partial or final findings, recommendations, citations, unresolved items and per-predicate results|
|POST /{id}/cancel and /{id}/resume|Idempotent command with expected revision. Stop scheduling or resume reconciled eligible wait. No reopening terminal states|

Require revision preconditions on commands, scoped idempotency and anti-forgery checks. Return 401 for missing identity, uniform inaccessible-resource responses, 409 for stale commands, 422 for invalid schema, 429 for rate controls and 503 for unavailable policy/storage. Never include internal errors. A denied task may be recorded as blocked without exposing evidence.

Start with two-second polling while running, back off on idle or throttling, pause hidden tabs and stop on terminal outcomes. Show verified and outstanding goals separately, never a fabricated completion percentage. Display approval cost, scope and no-action decisions. Transactional outbox events support internal updates and eventual replay. Consider optional server-sent events with cursor and reauthorization when polling load warrants it. SSE adds connection and replay management. Bidirectional WebSockets introduce additional session and revocation handling with no present requirement.

## Release gates

Validate with isolated temporary copies, no operational secrets or live database. Compare old test identities and outcomes, freeze new expected labels before tuning, retain skip reasons and distinguish framework tests from business evidence. Require denial tests before external paths, fault injection before durable claims, compatibility review before enabling ingress and independent evaluation before commercial accuracy claims.

Companion specifications: [architecture](SGA_004_MAIN_ORCHESTRATOR.md), [registry](SGA_004_CAPABILITY_REGISTRY.md), [contracts](SGA_004_STATE_AND_CONTRACTS.md), [security](SGA_004_SECURITY_AND_EVIDENCE.md), [scenarios](SGA_004_WORKFLOW_SCENARIOS.md).
