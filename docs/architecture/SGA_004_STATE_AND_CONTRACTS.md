# SGA-004 • Contracts, transitions and recovery

Proposed, non-executable notation. Use src/sga/schemas.py:23 StrictModel (extra forbidden, whitespace stripped) plus explicit strict types, bounded collections and cross-field validators. No public payload replacement. Existing src/sga/audit_workflow.py:130,190 requests and responses and domain models are versioned payloads behind adapters.

## Wire definitions

All fields required unless suffixed ?. Every persisted record carries id UUID, schema_version SemVer, scope Scope, workflow_id UUID, created_at UTC timestamp. Static CapabilitySpec replaces this envelope with its stable key and manifest hash. ID = UUID, Ref = immutable scoped object ID plus schema and SHA-256, Key = namespaced ID + exact SemVer, Code = allowlisted enum per version, Text = bounded plain text, N = nonnegative integer, Instant = offset-aware UTC, Money = integer USD micros. Lists bounded by workflow policy. Never accept server-owned fields from model output or client submissions.

```text
Scope(tenant:ID, property:ID, subject:ID, hosts:[Host], market?:Code, language?:Code, device?:Code, window?:Interval)
Objective(text:Text, kind:Code, targets:[Ref], questions:[Text], success:[Code], constraints:[Code], supplied:[Ref], ambiguity:[Code])
Task(goal:Code, capability:Key, input:Ref, status:TaskState, required:bool, requirements:[ID], approvals:[ID], attempt:N, effect_key:Hash, deadline:Instant, lease_epoch:N)
ExecutionPlan(objective:ID, revision:N, registry_digest:Hash, tasks:[Task], dependencies:[TaskDependency], budget:ID, success:[Code], parent_revision?:N, reason:Code)
TaskDependency(source:ID, target:ID, kind:success|settled|evidence|approval|branch, predicate:Code, required:bool)
CapabilitySpec(key:Key, owner:Code, description:Text, objectives:[Code], availability:Code, input_schema:Ref, output_schema:Ref, evidence:[Code], preconditions:[Code], supports:[Code], excludes:[Code], permissions:[Code], external:[Code], resources:Usage, effects:[Effect], retries:N, timeout_ms:N, validators:[Code], failures:[Code], completion:[Code], digest:Hash)
WorkflowState(objective:ID, plan?:Ref, revision:N, status:WorkflowStatus, tasks:Map[ID,TaskState], gaps:[ID], evidence:[Ref], approvals:[ID], budget:ID, results:[Ref], checks:[Ref], replans:N, steps:N, cancel_requested:bool, next_event:N, deadline:Instant, checkpoint?:Ref)
EvidenceRequirement(kind:Code, task:ID, subject:Ref, acceptable_sources:[Code], max_age_s:N, min_quality:Code, coverage:Code, mandatory:bool, producers:[Key], conflict_rule:Code)
EvidenceRecord(requirement:ID, kind:Code, source_id:Text, locator:Text, observed:Instant, acquired:Instant, expires:Instant, payload:Ref, completeness:Code, quality:Code, parents:[Ref], contradicts:[Ref], verification:Code)
Finding(subject:Ref, type:Code, epistemic:Code, statement:Text, evidence:[Ref], counterevidence:[Ref], strength:Code, limits:[Text])
Recommendation(subject:Ref, kind:Code, public_category:Code, findings:[ID], evidence:[Ref], observed:Text, confirmed:bool, ready:bool, owner?:ID, business:[Ref], alternatives:[Text], action?:Text, prerequisites:[Code], mechanism:Text, strength:Code, uncertainty:[Text], verify:[Code], measurement:[Code], no_intervention:Text, priority:Code, outcome:Code)
PolicyDecision(task:ID, actor:ID, version:Hash, effects:[Effect], target:Ref, digest:Hash, disposition:allow|deny|approval, reasons:[Code], expires:Instant)
ApprovalRequest(policy:ID, plan_revision:N, digest:Hash, ceiling:Usage, allowed_role:Code, expires:Instant, status:pending|approved|rejected|expired|revoked, decider?:ID, decided_at?:Instant)
Usage(pages:N, crawl_ms:N, concurrent:N, api_calls:N, tokens_in:N, tokens_out:N, cost:Money, wall_ms:N, retries:N, db_rows:N, storage_bytes:N)
ResourceBudget(limit:Usage, reserved:Usage, consumed:Usage, provider_limits:Map[Code,Usage], deadline:Instant)
ExecutionResult(task:ID, attempt:N, fence:N, disposition:success|partial|failure|unknown|cancelled, output?:Ref, observations:[Ref], usage:Usage, error?:Code, missing:[ID], provider_receipt?:Ref)
VerificationResult(target:Ref, validator:Key, status:pass|fail|unknown, checks:Map[Code,Code], supporting:[Ref], gaps:[ID], reasons:[Code])
WorkflowOutcome(objective:ID, terminal:WorkflowStatus, answered:[Code], findings:[ID], recommendations:[ID], unresolved:[ID], verification:[Ref], limitations:[Text], usage:Usage, next_steps:[Text])
```

- Same tenant and property on every join. Scope projection may narrow dimensions. Missing market is never a wildcard for a market claim. Actor identity may change for approval, with explicit delegation. Source IDs and locators are sanitized handles. No embedded access tokens.
- Unique task IDs, one plan owner, positive timeouts. Reject self edges, cycles, unknown references, unsatisfied schema compatibility, unschedulable required branches and arbitrary expressions. Evidence/approval edges link producer tasks or typed event gates, never runnable placeholder agents. Success edges need verified producer success. Settled allows declared partial fallbacks only. Evaluate branch predicates over validated facts.
- Mutable state is a projection of versioned immutable records. Server computes effect key from tenant, property, logical operation, capability version, canonical input, evidence digests and acquisition window. Stable across retries and equivalent replans. Policy digest also binds actor, revision, target, cost and deadline. A new plan invalidates approval even when reuse is safe.
- Required findings cite resolvable evidence. Confirmed and ready are independent. No-action may omit proposed action. Preserve all SGA-003C.2 fields in original record alongside projections. No heuristic numeric probability. Rejected decisions cannot release work. Final status cannot be inferred from HTTP success or graph termination.

## State machine

Exact names below use snake_case. WorkflowStatus excludes skipped. TaskState excludes interpreting and planning and adds skipped. Terminal states are immutable. Any nonterminal may transition to cancelled after fencing or failed on unrecoverable internal error or blocked on policy stop. Wait states have persisted expiry. Failed, blocked, cancelled, partially_completed and completed require a new linked objective for further work.

```mermaid
stateDiagram-v2
  [*] --> created
  created --> interpreting
  interpreting --> awaiting_clarification
  awaiting_clarification --> interpreting
  interpreting --> planning
  planning --> awaiting_evidence
  planning --> ready
  awaiting_evidence --> planning
  ready --> awaiting_approval
  awaiting_approval --> planning
  ready --> running
  running --> verifying
  verifying --> planning
  verifying --> completed
  verifying --> partially_completed
  running --> failed
  awaiting_approval --> blocked
  running --> cancelled
```

Diagram shows representative workflow paths. Exhaustive ordinary edges below supplement the universal stops.

|From|Workflow next|Task next|
|---|---|---|
|created|interpreting|ready, awaiting_evidence, awaiting_approval, awaiting_clarification, skipped|
|interpreting|planning, awaiting_clarification|—|
|planning|ready, awaiting_evidence, awaiting_clarification, awaiting_approval, verifying|—|
|awaiting_clarification|interpreting, verifying|ready, skipped|
|awaiting_evidence|planning, verifying|ready, skipped|
|awaiting_approval|planning, verifying|ready, skipped|
|ready|running, awaiting_approval, awaiting_evidence, verifying|running, awaiting_approval, awaiting_evidence, skipped|
|running|verifying, awaiting_evidence, awaiting_approval, awaiting_clarification|verifying, awaiting_evidence, ready|
|verifying|ready, planning, awaiting_evidence, completed, partially_completed|completed, partially_completed, ready|

Task ready after running/verifying requires a reconciled retry allowance. Skipped needs a documented inapplicable condition or optional refusal. Ready on wake requires revalidated prerequisites. A wait is resumable only via authenticated clarification, qualifying evidence, approval or explicit reconciliation. On expiry route usable results to verifying, otherwise block. A rejection cannot be re-requested automatically. Stop caching stale permissions.

Compile sequential or parallel branches, topologically order ready tasks by dependency, urgency then stable ID. Run disjoint reads concurrently only when resource slots and adapter safety permit. Serialize shared mutable resources. Workers return immutable results. Single coordinator merges by ID after fence and revision checks. Optional failure isolates siblings. Required failure blocks dependents. Authorization loss stops the affected workflow and withholds inaccessible output.

Verification checks coverage of each success predicate, evidence quality, scope, unresolved contradictions, effect settlement and approval validity. Completed requires all mandatory goals verified and no outstanding work. Partially_completed requires a verified useful subset plus explicit unanswered goals. Empty evidence cannot produce a clean bill of health. A correct abstention can answer a request to assess evidence sufficiency. Fail on unusable execution error, block on missing authority or prerequisites. Limits in SECURITY_AND_EVIDENCE are cumulative across resume.

## Durable model

Current database/models.py:456 AuditRun and database/service.py:69 Database.transaction under src/sga support report persistence. migrations/env.py:11,27,39 selects database and Alembic execution. migrations/versions/0004_durable_audit_runs.py, 0005_audit_history_grouping.py, 0006_search_console_history.py and 0007_search_segments.py are precedents. Do not expand the constrained legacy status column. Propose additive Alembic revisions following the verified head at implementation time.

|New relations|Keys and contents|
|---|---|
|workflows, objectives, plans|tenant/property/workflow key, authorized creator, status, objective ref, current revision, deadline, immutable plan revisions and optional legacy audit ID|
|tasks, dependencies, attempts|plan/task IDs, edges, lease owner and epoch, attempt number, deadlines, redacted error codes, result ref|
|requirements, evidence, evidence_edges|source and scope keys, digest, protected payload ref, expiry, derivations and contradictions|
|policy_decisions, approvals|actor, digest, revision, expiry, append-only dispositions|
|reservations, effects, usage_events|unique scoped effect key and provider receipt, reserved maxima, actual debit and unresolved charges|
|results, verifications, outcomes|immutable typed refs, validator version, coverage, gaps and allowed report projection|
|events, checkpoints, outbox|unique workflow sequence, transition actor/time, state digest and schema, redacted event ID, pending dispatch|

Use composite scope foreign keys, indexed ready/deadline and property/time queries, tenant-aware row policies and least-privilege roles. Resolve tenancy from trusted identity mapping before launch. Never infer tenant from a hostname. Bound payloads separately, encrypt sensitive storage and expire by approved retention policy. Preserve tombstone and derivation integrity. Legacy AuditRun links are optional compatibility references only.

```mermaid
sequenceDiagram
  participant C as Coordinator
  participant D as Durable ledger
  participant W as Worker
  participant P as Approved adapter
  C->>D: CAS revision, reserve, record effect and outbox atomically
  W->>D: Claim lease and recheck authority
  W->>D: Mark dispatch intent with fence
  W->>P: Execute once with effect key
  P-->>W: Output, usage and receipt
  W->>D: Commit fenced result, usage and checkpoint
  C->>D: Verify result and advance revision
```

No transaction spans a network call. On restart verify snapshot hash and schema, replay ordered events since checkpoint, fence expired leases, recheck identity and budget. Unsent reserved work can be reclaimed. Sent-but-unknown work requires receipt lookup or human reconciliation, never automatic paid replay. Provider idempotency is conditional, exactly-once remote execution is not promised. Cancellation atomically closes dispatch, signals workers, fences late results, preserves charges and quarantines late receipts. Recover ledger inconsistencies by holding work and alerting operators. No production migrations applied.
