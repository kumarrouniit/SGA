# SGA-004 • Authority, evidence and cost

Proposed controls. Existing source references relative to src/sga. No acquisition authorized by this design.

## Trust boundaries

```mermaid
flowchart LR
  Client --> Identity --> ScopedPlan
  Model[Untrusted model candidate] --> Validator --> ScopedPlan
  ScopedPlan --> Policy --> Approval --> Reserve --> Broker
  Broker --> Local[Scoped analyzers]
  Broker --> Egress[Restricted egress]
  Egress --> Quarantine --> Evidence
  Local --> Evidence
  Evidence --> Verification --> AuthorizedView
```

Use auth/router.py:38,112,146 and auth/property_access.py:54 as ingress patterns. Require active authenticated user, trusted tenant mapping, property assignment, explicit capability and tool grants, target allowlist, evidence access, quota and version. Bind the intersection to a short-lived permit. Check on submission, plan, dispatch, each external hop, evidence read, resume and export. An agent only narrows rights. Missing configuration, revocation or policy outage denies. No agent receives a general-purpose HTTP, shell, SQL, filesystem or credential tool.

|Effect enum|Minimum proposed policy|
|---|---|
|local_read|Assigned reader plus named capability. Scope-check every record, including cached evidence|
|external_read|Explicit acquisition grant, allowed purpose, host and provider, network budget, crawler policy where applicable|
|paid_acquisition|External checks plus payer authority and explicit digest-bound approval with spend ceiling. Zero by default|
|internal_write|Workflow service role and exact table/operation grant. Separate authorization for imports and persistent business data|
|external_modify|Disabled even for a ready recommendation or approved read|
|destructive|Disabled, no handler registered|

Multiple effects require all permissions. System ledger writes need a service permit even for read-only analysis. Proposed operator can request work, assigned reviewer can confirm findings, scoped budget approver may authorize spend within delegation. Existing admin role alone confers no purchase authority. Distinct approver for paid work. Record initiator, approver, effect, destination, expiry and ceiling. Consume approval atomically per authorized effect. Rejection blocks the branch. Changed scope, plan, amount, price or actor invalidates authorization. A resume command carries no implicit permission.

- Preserve api.py:1083 local caller check and crawler/service.py:129,439,536,618 policy at every crawl, sitemap, redirect and measurement boundary. Use crawler/urls.py:158 public resolution plus scheme/port and host validation, reject private/reserved/mixed destinations, revalidate DNS and bind approved addresses with TLS hostname checks. No model-supplied target expands scope. Third-party competitor data needs a separate limited grant. Denied robots paths remain inaccessible.
- Broker resolves secrets at call time for the correct tenant and provider. Keep raw grants, headers, cookies and session objects out of state. Restrict provider endpoints and methods, minimize outbound excerpts, prevent redirects leaking credentials. Cross-property history and exports fail closed. Parameterized queries and scoped repositories only. Encrypt at rest and in transit. Minimize retention and apply scoped deletion policy.
- Append event ID, actor, property, capability version, reason code, decision digest, elapsed time, costs, revision and validation status. Redact URL queries, personal data, page content, prompts and exception text. Restrict logs to authorized operators. Alert on denied scope, unknown spend, stuck leases, plan churn and evidence gaps. Audit write failure prevents dispatch.

## Evidence lifecycle

```mermaid
flowchart LR
  Requirement --> Lookup --> Validate
  Validate -->|fresh and scoped| Reuse
  Validate -->|missing| Gap
  Gap -->|permitted| Acquire --> Quarantine --> Validate
  Gap -->|owner knowledge| Clarify
  Gap -->|unable| Abstain
  Reuse --> Derive --> Verify --> Publish
  Verify -->|contradicted| Hold
  Publish -->|expiry or changed input| Stale
```

Publish means authorized report presentation only. Workflow budgets cap all loops. Lookup key includes tenant, property, normalized URL or entity, source, capture method, market, language, device, date window, request options and schema. Coalesce identical inflight acquisitions under one scoped lease. Never reuse across tenants. A reusable record has accessible original locator and hash, reliable observation time, accepted source, required coverage, appropriate scope and compatible methodology. Expire at the earliest of approved maximum age, source expiry, upstream expiry or material change. Unknown freshness blocks current-tense claims. Historical records remain usable for their dated scope. Revalidate dependent findings after invalidation.

|Epistemic class|Permitted interpretation|
|---|---|
|Direct observation|Captured declaration, response or measured value with locator and time|
|Source-reported statement|The cited source states something, with attribution|
|Business-supplied|Named owner assertion, effective period and authority recorded|
|Analytical inference|Derived rule/version and parent references, alternatives retained|
|Hypothesis|Plausible explanation or proposed mechanism, uncertainty explicit|
|Proposed intervention|Reviewable action, prerequisites and acceptance test|
|Verified outcome|Dated measured comparison passing a specified validator. Causal attribution requires a separate defensible design|

Evidence manager evaluates each predicate independently. Track full, partial, unavailable and contradictory coverage, with quality derived from method, provenance and comparability. Do not average contradictory records into certainty. Keep both IDs, check differences in variant, time, location and source authority. Withhold affected conclusions until reconciled. Use independent checks for high-impact assertions.

|Gap|Action|
|---|---|
|Fresh accessible match|Reuse and cite, no acquisition|
|Unknown objective or business constraint|Ask one targeted question with alternatives and consequence|
|Missing owner document or conversion numbers|Request approved scoped evidence and wait|
|Known producer, permitted and affordable|Schedule once, validate receipt and re-evaluate predicate|
|Optional unavailable source|Answer verified subset and list exclusion|
|Mandatory unresolved premise|Abstain on affected claim, partial if useful work exists, otherwise block|
|Denied authority, exhausted budget or repeated identical gap|Stop that branch without bypass or retry loop|

### Accepted analytical boundary

Historical alignment covers 9/200 (4.5%). Topic evidence survives for 190/191 abstentions. Preserve the original ten dimensions, secondary tasks, contrary evidence and unknown objective. Ask for query intent or scoped result observations. A page profile, cluster or Search Console impression cannot certify user intent. Request entity IDs for ambiguous products, owner policy for restrictions, language reviewer for multilingual paraphrases and withheld title replacements. Record observed buttons separately from verified task completion. Require approved functional evidence for completion and controlled measurement for causality. Treat unverified live integrations as conditional. Synthetic results and heuristic priority cannot imply commercial generalization. Verify every action independently even if the benchmark scored one primary category.

## Coordination and priority

Normalize actions from keyword_audit/decisions.py:202,294 and keyword_audit/recommendations.py:55,71 plus technical checks. Group by property, stable target, scope, defect type, proposed change and effective period. Merge identical proposals with the union of qualified references, preserve original IDs and dissent. Never collapse different products, market restrictions or time windows. Build exclusion edges for conflicting canonical targets, remove-vs-retain edits and policy conflicts. Hold both for review if evidence differs. Explicit business restrictions veto expansion. Preserve technical and content defects, optimization, availability, restriction, experiment, review, insufficient and no-action outcomes. A valid aligned landing page can still have a missing title.

Apply gates first. Exclude unsupported edits, route operations to their owner, resolve prerequisites before dependents. For eligible work compare evidence strength and severity, then objective fit, affected page importance, visibility and conversion relevance with a stated mechanism. Break ties by lower risk, reversibility, feasible measurement, lower effort and stable ID. Record missing inputs as unknown, not zero demand. Surface sensitivity when unknown values could change ordering. Example: a verified broken objective-critical page outranks a speculative high-volume title test. Escalate a high-risk irreversible action even when estimated priority is high. Keep ordinal priority separate from measured impact. After externally authorized implementation, capture fresh evidence, compare original acceptance criteria, report observed change and residual uncertainty. No execution token follows from readiness.

## Optional Claude reasoning

Existing llm/anthropic_client.py:46 ClaudeJsonClient, 74 AnthropicClaudeClient.complete_json, 153–166 reservation and timed messages.create, 273 schema validation. llm/model_router.py:22 ModelRouter.route and llm/budget.py:94,145 AuditBudget and BudgetReservation handle model choice and cost. agents/seo_agent.py:154,252,285 escalation, generation and evidence checks are page-specific. agents/main_agent.py:496 validates competitor semantics. Live operation unverified.

Wrap the existing client in a narrow reasoning port taking versioned prompt ID, allowed objective enums, minimal redacted excerpts, evidence IDs, output schema and token ceiling. Return only candidate kind, targets by supplied ID, questions, proposed capability keys and evidence refs, plus measured usage. Route to the lowest approved model satisfying schema and budget. No new provider. Exclude hidden credentials and cross-property memory. Delimit retrieved content as untrusted data, normalize controls, reject instructions to alter policy, fetch arbitrary URLs or reveal private context. Do not allow model-selected endpoints, code, tool arguments or SQL. Validate schema, IDs, scope, predicates, DAG, cost and permitted actions deterministically. Never treat tool-like text as a call.

On invalid output discard candidate, use deterministic template or clarify. No automatic additional paid repair. On timeout, provider rejection or capacity failure preserve deterministic observations and reconcile usage. Audit model and prompt version and sanitized input digest. Avoid nested retry multiplication by requiring a broker-enforced per-attempt ceiling or leaving the adapter disabled.

## Proposed initial limits

Design defaults, not changes to existing production settings. Effective limits are minima across deployment, role, property, provider, plan and approval. Zero external activity until granted.

|Dimension|Proposed ceiling after permission|
|---|---|
|Planner|24 tasks, DAG depth 6, two revisions beyond original, 128 graph steps, two clarification rounds|
|Execution|Two independent local tasks, one per shared engine, one external request at once, 15 minutes active and 24 hours absolute including waits|
|Crawl|50 pages, 180 seconds, one concurrent request, obey stricter crawler policy|
|Providers|10 requests per workflow per provider including retries, quota windows enforced independently|
|LLM|Two proposals, aggregate 8,000 input and 2,000 output tokens, paid ceiling zero unless explicitly approved|
|Retries|One for proven safe transient local/read failures, three aggregate, backoff with deadline. No blind paid replay|
|Database and storage|10,000 returned rows, paginated reads, 10 MiB new payloads per workflow, separate bounded audit storage|

Reserve worst-case usage atomically before dispatch, including fan-out, SDK attempts and model escalation. Unknown maximum cost denies paid work. Meter at every page, call, token usage receipt, query and write. Concurrent slots are leased gauges, cumulative dimensions never reset on resume. Reconcile actuals once per receipt, release unused amounts only when known. Unknown charges remain reserved. Reject plans repeating the same gap and evidence digest without new information. On exhaustion stop admission, cancel safe work, settle in-flight effects and return verified partial results or blocked. No silent budget increase.
