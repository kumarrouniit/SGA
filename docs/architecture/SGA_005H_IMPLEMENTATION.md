# SGA-005H — Isolated Main Orchestrator integration

## Architecture

The application factory in src/sga/api.py creates the production database, provider clients, existing MainAgent and history routers. Its authenticated account and property model is not a source of synthetic ledger authority. This milestone leaves those modules untouched. SEO remains first. GEO and AEO have no execution surface here.

```mermaid
flowchart LR
    Client[TestClient only] --> Harness[tests/test_orchestration_interface.py]
    Harness --> Service[OfflineService.request]
    Service --> Planning[Interpreter and planner]
    Service --> Session[Trusted fixture Session]
    Session --> Graph[Compact LangGraph]
    Graph --> Ledger[(Private PostgreSQL)]
    Graph --> SEO[Local SEO adapters]
    Production[Existing FastAPI] --> Legacy[Existing MainAgent]
```

Trusted composition constructs OfflineService with one to three existing sessions in revision order, each bound to a validated synthetic payload, actor and accountant. Provisioning and workflow identifiers are outside the request. A service instance addresses one preprovisioned workflow. Reconstruct it from the same trusted inputs after restart. Arbitrary advisory objectives use the same scope with an empty evidence inventory. Supplied-evidence preview requires the provisioned objective.

Only tests define POST /isolated/v1, an in-process ASGI fixture without network listener, schema endpoint or production registration. The handler takes a separate principal from trusted boot code. It accepts at most 16 KiB and returns HTTP 200 with a typed Reply for handled business and validation outcomes. Unknown paths and methods follow FastAPI 404 and 405. The TestClient host check alone confers no authority. No web account, client token or production login integration is implied.

## Contracts and lifecycle

Use OfflineService.request(principal, raw_json_bytes). The version is "1.0". All calls carry tenant, property and workflow UUIDs. Unknown or duplicate fields and caller-selected execution modes are rejected. The interface and integration modules define the discriminated request and response types.

| Request | Actions | Additional binding |
|---|---|---|
| Preview | interpret, plan, requirements, capabilities, preview | objective and optional supplied selector |
| Inspect | status, approvals, result, verification, revision_preview, recovery, audit | current plan UUID, revision, evidence digest and policy hash |
| Initialize | initialize | current binding, original objective and idempotency UUID |
| Review | grant, deny, revoke | current binding, exact approval UUID, operation digest and capability key/version |
| Command | advance, cancel, install | current binding and latest audit sequence. Only install requires the successor plan digest |

```mermaid
stateDiagram-v2
    [*] --> Advisory
    Advisory --> Initialized: explicit initialize
    Initialized --> Waiting: advance
    Waiting --> Reviewed: separate grant
    Waiting --> Blocked: deny or expire
    Reviewed --> Blocked: revoke
    Reviewed --> Executing: advance
    Executing --> Waiting: further dependency
    Executing --> Verification: registered and settled
    Verification --> Qualified: source checks
    Qualified --> Initialized: explicit successor
    Executing --> Reconcile: uncertain effect
    Waiting --> Cancelled: owner cancel
```

Preview returns interpretation, scope facts, questions, conditional requirements, advisory proposal, available declarations on request, verification predicates and trusted limits. Proposal and response authorization are false. Preview does not reserve money. Missing live evidence remains an acquisition requirement. No public adapter dispatch exists.

Initialization binds the caller's key to the workflow, session, plan digest and fixture hash through an immutable sg_event marker committed with creation, DAG installation and checkpoint. Only revision one can initialize. Same-key retry on the same active revision returns replayed with current state. A conflicting key is rejected. The key is scoped to that workflow. Concurrent writes attempt a transaction-scoped advisory lock on the workflow. A contender can receive recovery_blocked and inspect before retrying. The advisory lock serializes interface commands, while existing ledger transactions own every protected transition. Graph steps commit separately. Sequence preconditions reject stale commands, and exact approvals are single-use. There is no response cache or second financial store.

## Identity, authorization and isolation

```mermaid
flowchart TD
    Request --> Size[Size and strict JSON validation]
    Size --> Gate[Private root, flags, environment and socket]
    Gate --> Principal[Trusted synthetic identity and session]
    Principal --> Scope[Exact tenant, property, workflow and policy]
    Scope --> Owner[Owner commands]
    Scope --> Reviewer[Distinct reviewer]
    Reviewer --> Approval[Exact operation and capability]
    Owner --> Admission[Ledger validates limits, approval and dependencies]
    Approval --> Admission
```

Every call checks the owner-only H test root under /private/tmp, matching synthetic engine and Unix socket, test flags and environment exclusions. Stateful calls verify the database, user, directory and disabled TCP listener. The test engine additionally validates each connection. Only trusted composition can supply sessions. The local sandbox denies external networking. Configuration gates are defense in depth for this harness. They do not isolate hostile Python code in the same process.

## Recovery, audit and resources

```mermaid
flowchart LR
    Restart --> Inspect[Reload ledger projection]
    Inspect --> Missing[Block missing or invalid source]
    Inspect --> Hold[Reconcile possible effects]
    Inspect --> Resume[Advance eligible operations]
    Resume --> Checkpoint[Durable checkpoint and receipts]
    Hold --> Cancel[Cancel while preserving liability]
```

Read views use repeatable read and scoped tables. Audit includes event count, last sequence, checkpoint version, transition count, final receipt count, task and approval state, and ledger balance by dimension. It is a summary, not a downloadable event log. No checkpoint is accepted from the body. Expired or revoked authority cannot advance. Possible or unresolved effects require reconciliation. Cancellation does not erase receipts, terminal history or unresolved liability. Recovery inspection is observational. Advance uses the existing compact coordinator and its trusted time, worker, transition, task, monetary and recovery bounds.

Replanning preview calls the same checks as install but rolls back the transaction including the tenant clock update. It exposes unmet requirements, retained and invalidated tasks, additions, both edge sets and ceilings, evidence change and fresh approval requirement. Installation checks the successor digest and reruns eligibility. The predecessor must have a durable assessment. Three revisions maximum. Pending grant supersession remains a separate internal E.3 operation.

## Evidence and verification

```mermaid
flowchart LR
    Vault[Bound synthetic bytes] --> Check[Digest, provenance, scope, time and injection checks]
    Check --> Analysis[Approved local analysis]
    Analysis --> Artifact[Registered artifact and parent digests]
    Artifact --> Settlement[Protected receipt]
    Settlement --> Verify[Independent observation and deliverable checks]
    Verify --> Result[Qualified result with no business authority]
```

No body may load a file, supply verified output or inject a provider. The service accepts complete fixture sources only. Existing payload bounds, decoder and dataset validation apply. Instruction-pattern filtering supplements the closed execution vocabulary. It is not general malicious-content detection. The ledger recomputes registered outputs for result inspection and compares the stored decision digest. Report section parity uses direct parents. Upstream verification and objective coverage remain separate. Earlier reports with different decision bodies may fail closed and need version-aware handling.

State separates analytical satisfaction, execution completion, implementation, observed outcome and causality. Results include assessment, limitations, action-level readiness reviews and a narrow independently corroborated finding projection for missing titles and JSON-LD parse errors. Targets and artifacts are hashed. No raw pages, arbitrary narrative or private ledger records are exposed. Minimum acquisition advice describes the objective from empty inventory. Consult unmet and coverage for actual remaining gaps.

## Errors and evaluation

The Error literal in interface.py defines stable validation, authorization, evidence, approval, resource, cancellation, stale revision, reconciliation, recovery and internal errors. Exceptions are redacted. Inspect disposition and next_action even when no error is set. Insufficient and partial are valid analytical results.

The version-one fixture freezes 187 structural cases and 20 scenario assertions. A structural pass tests the transport contract only. The scenario register covers A through T. Some scenarios share a workflow, such as intent and mapping. PostgreSQL tests exercise separate processes, shared capacity, duplicate initialization and ten hard exits. The consume and reserve points are different statements of the same atomic operation. Test fixtures use synthetic content and real local adapters. Measurements are local elapsed times under mixed test load. No independent SEO accuracy, deployment latency or distributed resilience follows from these tests.

Production requires a reviewed account-to-ledger identity bridge, operational configuration isolation, durable evidence custody, version-aware recovery, authenticated transport, privacy controls, rate limiting, independent analytical evaluation and deployment review. No production switch or public route is provided.
