# SGA-005G | PostgreSQL simulation ledger

## Boundary and review

No application wiring. A synchronous SQLAlchemy engine is injected into Ledger in a disposable synthetic process only. The test database name guard is an accident barrier, not access control. Never supply a live engine. Use the existing Alembic chain and supplied connection path in migrations/env.py. No fallback or parallel authority. The reference Controls instance is private to composition and used solely for identity, policy, quotation and expiry predicates. Never expose it or run a second reference grant for a durable request.

The six SGA-004 documents establish a ledger beside a future graph. SGA-005A contracts.py and registry.py CapabilityRegistry.standard resolve manifests.py declarations. SGA-005B interpreter.interpret, planning_models.Proposal, planner.plan and planning_validation.check_plan remain advisory. Conditional operations require synthetic attestations. A real proposal must pass Attestation.matches. The reference predicate conservatively blocks dependent available tasks. No automatic execution follows planning. The 005F authorization.Controls and resources.balances reference paths remain unchanged. Here all operations require review, including local ones. Partial receipts are cumulative with the outstanding balance held. The trusted composition must supply current principals, authority bindings, immutable limits and monotone UTC on every restart. Identity provisioning and session revocation are external responsibilities. Opaque handles are never serialized. The synthetic session UUID is a binding reference, never a bearer token.

Database.transaction in src/sga/database/service.py:69 owns bounded async application sessions. Pool, timeouts and no-overflow settings at lines 36–47 belong to that service. Use a separately bounded simulation engine, NullPool in tests, no nested app transaction. Production integration must bridge this boundary and configure connection and lock deadlines. Account, Session, Property, AccountPropertyAssignment and AuditRun in src/sga/database/models.py:62,177,243,328,456 are unchanged. history.py:93 recover_interrupted and :222 child_runs handle legacy reports, not financial recovery. Do not infer tenancy from host names or extend AuditRun statuses. Future integration needs a verified tenant mapping, active session, assignment and current permissions for every access. No new authentication system.

## Storage

migrations/versions/0008_orchestration.py follows 0007_search_segments. PostgreSQL JSONB for typed value snapshots, UUID composite relations and timestamptz. The migration owns its schema, not ORM autogeneration. Downgrade always refuses to destroy history. Forward repair requires a reviewed subsequent revision. Seed and refusal tests use the injected connection and a separate schema for the older integration suite.

```mermaid
erDiagram
 sg_tenant ||--o{ sg_property : bounds
 sg_tenant ||--o{ sg_provider : bounds
 sg_property ||--o{ sg_flow : owns
 sg_flow ||--o{ sg_plan : revisions
 sg_plan ||--o{ sg_task : contains
 sg_task ||--o{ sg_edge : requires
 sg_task ||--o| sg_op : binds
 sg_provider ||--o{ sg_op : limits
 sg_op ||--o{ sg_attempt : fences
 sg_op ||--o{ sg_receipt : records
 sg_flow ||--o{ sg_event : audits
 sg_plan ||--o{ sg_checkpoint : snapshots
```

Workflow key is tenant, property and workflow. Original and normalized objectives are opaque protected references. This layer cannot recover raw inputs if the external evidence store is missing. Plans add revision, digest, registry and policy. Trigger-protected history. Tasks add exact identity, capability edition, deadline, retry allowance, request digest and scoped evidence refs. Dependencies must be supplied in topological order with same-plan parents. Conditional task composition and evidence provenance must be trusted. Success edges only. No scheduling or retry loop. New revisions supersede unreserved work only. Unique scope plus nonce, digest and one operation per revision/task. Reusing a nonce with different parameters is denied. Database checks enforce scope and resource shape alongside typed validation. No row security yet because synthetic roles share a connection identity with no trusted database tenant context. Privileged SQL can bypass repository policy. Tenant-wide aggregate reads stay private to the transaction. Introduce restricted roles and RLS with a separate accounting path before deployment.

## State and transaction

created → interpreting → planning. Waits for clarification and evidence may return to interpretation or planning. Plan insertion enters awaiting_approval. A prepared operation contains the request, ceiling, quote and single-use review. Denial, invalidation, revocation and consumption persist. Expiry is derived from the stored deadline. Review binds both actor and session. Approval consumption, reservation, Decision with dispatchable false and intent are one sg_op change. Proposal.authorized stays false. Resource denial rolls back and audits without a grant. Ready and running represent simulation only. Receipt accounting ends at verifying. Verified workflow completion and partial completion are reserved for a future output verifier. No general terminal setter. Recovery and cancellation are flags or atomic transitions. No long-lived cancelling, paused or worker scheduler state. Versions protect explicit moves and revisions. Other commands require the current digest, phase, scoped identity and where applicable a fence.

```mermaid
sequenceDiagram
 participant T as Trusted simulation
 participant L as Ledger.apply
 participant P as PostgreSQL
 T->>L: handle, request, reserve
 L->>P: BEGIN READ COMMITTED
 L->>P: lock tenant then workflow
 L->>P: SAVEPOINT
 L->>L: identity, digest, quote, approval, dependencies
 L->>P: read shared usage and limits
 L->>P: consume review + reserve + decision + intent
 L->>P: audit events and version
 L->>P: COMMIT
 L-->>T: simulation state only
```

All writes for a tenant serialize on sg_tenant FOR UPDATE before the workflow row. No lock inversion across provider and property accounts. The shared parent lock covers both. A rejected command rolls back its savepoint, then records a sanitized rejection when the flow exists. Early identity failures have no workflow event. Database errors abort the entire transaction. No implicit retry. On serialization or deadlock, inspect state first and retry only an eligible internal command with unchanged identity. Never infer a failed commit from client disconnect. The tenant clock rejects regression. Coarse locking and scanning prior tenant operations trade throughput for simplicity. Benchmark at scale and introduce transactionally maintained aggregates before commercial deployment.

Every Usage dimension is bounded to nonnegative signed 64-bit inputs, stored as JSONB integers and summed with Python integers. Currency is USD in micros, default shared expenditure zero. Request ceiling bounds one logical task and operation. Workflow, workflow-provider, tenant-provider, property and tenant must all fit. Overrun blocks new admissions. Example reservation 71, cumulative partial 25 leaves 46 unresolved. Authoritative total 60 releases 11. Total 85 remains 85 with negative headroom. Concurrent slots release on final outcome. Unknown outcomes cannot be released by elapsed time.

## Recovery runbook

|Interruption|Safe inspection and disposition|
|---|---|
|Before consumption, while reserving or recording audit|Check transaction outcome under lock. A rolled-back transaction has no reservation and retains its prior approval.|
|After commit before claim|Intent only. Inspect identity, revalidate authority. Cancellation or accountant release is safe.|
|Claimed before possible|No dispatch is allowed without the separate possible marker. Replace expired ownership with increasing fence or recover to intent.|
|After possible, before receipt|Recover to unresolved even without a receipt. Stop automatic replay. Retain the full ceiling less known amounts.|
|Partial, cancellation, settlement or reconciliation|Reread durable phase and cumulative receipts. A transaction either committed all changes or none. Reconcile only through trusted accounting. Without authoritative evidence retain liability indefinitely.|
|After final receipt|Reject replay. Acknowledged billing is not evidence of successful SEO output.|

Each attempt has worker, epoch, issue, heartbeat and bounded expiry. A stale token cannot mark possible or heartbeat. Fences protect cooperating storage clients only. They cannot stop an external request in flight. PostgreSQL cannot atomically commit an unrelated provider effect. Exactly-once execution would require provider idempotency and independent receipt reconciliation. This code never dispatches. Cancellation fences all current tasks and preserves possible effects. Late receipts update accounting without reviving cancelled tasks.

Checkpoint schema 1 stores scope, version, plan, task evidence and operation references. Compare canonical JSON against the authoritative live reconstruction and stored checkpoint before accepting. No pickle, no arbitrary checkpoint writes, no grant restoration. Future LangGraph adapters must translate typed IDs, rehydrate protected references, recheck access and reconcile effects before resumption. Never trust graph state as billing truth.

Events use ordered sequence and transaction ID. Sequence gaps are normal after rollback. No global commit order guarantee. Restrict retrieval to assigned reviewers. Encrypt storage, limit retention to approved audit and dispute windows, preserve unresolved holds and dependency integrity. No automatic purge, cryptographic tamper proofing or raw provider payload storage.

## Verification

2026-12-15, local synthetic scope only. Final commands and per-ID reconciliation are in the restricted SGA-005G-Evidence directory. Run the test module only from an owner-private manifest copy, empty environment and existing read-only dependencies. The PostgreSQL profile permits only its own socket. Never point the test flags at an existing application database. Existing live inference tests skipped. TLS tests ran separately under the prior loopback guard.

Frozen persistence_v1 SHA-256 226d9a5e87107f4cbad87d71413359e1818b70d357121dede965434399d48ea0. 196 edge probes and 126 PostgreSQL action traces. Initial schema setup failed before DB evaluation because a four-column FK defaulted to a three-column primary key. Explicitly reference the unique workflow/nonce tuple. First executable DB result 125/126. Cancellation after full settlement was admitted in verifying. Closed that path. Final regression 126/126. Initial and final raw edge agreement 195/196. The frozen created>planning true contradicts SGA-004 STATE_AND_CONTRACTS. Retained fixture unchanged and explicitly correct this single expectation to false in test_edges. Corrected oracle 196/196. Edge probes cover generic transitions, not every specialized command guard. Database traces assert final dispositions. Separate constraint, financial, lifecycle, reference and process tests check durable state. No benchmark is held out or representative of deployment rates.

PostgreSQL 17.11, private Unix socket, no TCP, fsync enabled. Final 12/12 database-profile tests including two unit checks and previous migration integration. Verified fresh upgrade and seeded upgrade via 0007, preservation, destructive downgrade refusal and head recheck. No reverse migration. SQLSTATE 23503, 23505, 23514 and P0001 tested. NOWAIT 55P03 and independent REPEATABLE READ 40001 probe roll back on conflict. Normal commands use READ COMMITTED. NullPool opens new connections. One command per transaction. Each worker independently constructs the engine and synthetic authority. Barrier synchronizes starts, not SQL scheduling.

Final run has one pytest coordinator and 43 child Python processes in the two process tests. Four pairs race duplicate single approval, competing workflows, claim versus cancellation, and worker ownership. One reservation per contested budget, final cancellation released before possible, one current worker. Nine os._exit deaths and 26 fresh follow-up children in test_process_death. After reservation write or audit insertion before commit, granted with no reservation. After committed reservation, claim, possible and unknown, recovered intent, claimed, possible and unresolved respectively. Interrupted receipt insertion retained possible or unresolved. Interrupted cancellation retained possible. Five late settlements stored 60 once and rejected the second receipt. Expired claim replacement rejected stale ownership. After separate clean PostgreSQL restart, two historical revisions and a checkpoint persisted, 71 micros unresolved, approval consumed, zero reservations missing intent. No power failure, failover, distributed scheduler, adversarial SQL, production authority or provider idempotency test.

Scope of acceptance is limited to synthetic persistence. Priority before deployment is authoritative tenant assignment, RLS and privileged ledger isolation, independent clock and worker authentication, real evidence provenance and receipt validation, scoped recovery tooling, durable verification outcomes, load tests and incident procedures. A graph may consume the ledger through a future adapter only after separate authorization. No current production permission.
