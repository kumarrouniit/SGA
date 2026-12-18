# SGA-005C | Bounded synthetic LangGraph coordination

## Design boundary

This module has no production registration. Do not wire it to the dashboard, MainAgent, API, crawler, real adapters or an operational database. Only private in-process test composition supplies a Ledger, opaque actor and accountant handles, a typed Batch and a closed tuple of fault labels. Reviewer approval is a separate Ledger.apply command. No user-supplied callable, arbitrary node name, provider client, result object or serialized grant is accepted. This is an application boundary for trusted code, not a sandbox against hostile Python in the same process.

The six SGA-004 architecture documents and SGA-005A/B/F/G decisions remain in force. The durable lifecycle begins created → interpreting → planning. The historical created>planning fixture remains unchanged with its separate documented correction. Existing MainAgent routing (agents/main_agent.py:104), SeoAgent (agents/seo_agent.py:53), dashboard_audit (api.py:920), history.recover_interrupted (history.py:93) and Database.transaction (database/service.py:69) remain independent. Do not invoke the synchronous graph on the application event loop.

## Graph topology

execution.py ROUTES is the allowed routing table. StateGraph compiles one private graph per entry, with a single serial writer and a conditional exit to project for every stage. START enters initialize. Every rejection, limit or final disposition exits through project → END. No dynamic edge from the objective.

```mermaid
flowchart TD
 START --> initialize --> interpret
 interpret --> clarification --> project
 interpret --> planning --> validate_plan --> recover
 recover --> resolve
 recover --> reconcile
 recover --> cancel
 resolve --> prerequisites
 prerequisites --> resolve
 prerequisites --> authorize
 authorize --> prepare --> resolve
 authorize --> resolve
 authorize --> reserve --> claim
 authorize --> claim
 claim --> possible --> simulate --> validate_result --> settle --> resolve
 resolve --> approval_wait --> project
 resolve --> verify --> project
 resolve --> replan --> project
 resolve --> reconcile --> project
 resolve --> cancel --> project
 project --> END
```

The interpreter resolves the synthetic objective first. Only blocking questions interrupt. The planner constructs a fresh proposal on each entry. The advisory stages may return clarification, evidence, resource or replanning requirements without writing a workflow. Unbound proposals cannot run. The initial ledger transaction records the required lifecycle in order, together with the validated plan. No autonomous revision or automatic evidence insertion.

Two bindings are supported. For a valid static proposal, validate exact task ordering, plan ID, revision, digest, edges, approved capabilities and matching authority attestations. For an evidence-blocked proposal, a separately trusted fixture may bind a producer-only DAG from the proposal's conditional capabilities. It must have no objective restrictions or unsupported component. The digest includes the proposal, requests and dependencies. This is an acquisition simulation and never satisfies the original missing evidence. The reference 005F predicate still refuses dependent static capabilities. Multi-step tests use conditional fixture DAGs rather than relaxing it. Graph execution never changes Proposal.authorized or Decision.dispatchable.

## State and limits

execution_models.py Projection is an immutable version-1 view. Its scope, actor, protected objective IDs, plan, versions, resource ceiling, task partitions, operation/evidence IDs, approval waits, cancellation and recovery are reconstructed under lock. The private LangGraph channel carries the stage and this projection. It is not a resumption API. Report contains ordered stage visits, disposition, reason, unresolved evidence labels, checkpoint pointer and this entry's synthetic results only. A fresh entry never fabricates prior result bodies. merge rejects conflicting results for the same operation. Result includes synthetic provenance, scope, digest, task, version, attempt, worker epoch, completeness, known and held quantities and mandatory verification. valid simulation results use input references, never real website observations.

Stable topological order is part of the binding. Unknown, backward, cyclic and foreign dependencies fail validation. Required edges use successful-parent semantics. Optional planner evidence remains optional. No optional execution-edge extension to 0008. schedule propagates failed or blocked dependencies through successors. Already completed work is retained. Independent available siblings can proceed after failed/denied branches. Unresolved effects stop further invocation conservatively. A permission or capacity failure can also stop the entry. Replanning handoff carries the projection and reason, with no automatic rewrite.

Limits are strict typed upper bounds. Up to 24 tasks, depth 6, one serial claim path, 128 node visits with a separate durable count, 32 recovery visits, two ownership epochs, 180 seconds per task and 900 seconds per workflow. Context, registry timeout, request wall time, lease, quotation, session, deadline and ledger constraints may reduce them. The local visit count includes advisory stages and the durable counter counts persisted coordination visits. These ceilings are independent of LangGraph's recursion guard. A caller can request lower per-entry caps. The ledger persists resource ceilings. Invocation retries are zero, including transient synthetic failures. A new epoch can replace expired ownership only before possible dispatch. No replay after a possible effect.

## Authorization and execution

```mermaid
sequenceDiagram
 participant G as Graph
 participant L as PostgreSQL ledger
 participant R as Trusted reviewer
 participant S as Closed simulator
 G->>L: prepare exact operation
 G-->>R: approval_required
 R->>L: grant exact binding
 G->>L: resume and verify current review
 G->>L: consume approval + reserve + intent
 G->>L: claim worker epoch
 G->>L: mark possible under fence
 G->>L: heartbeat, revalidate decision, capacity and scope
 G->>S: synthetic observation only
 S-->>G: typed fixture data
 G->>L: validate ownership and result
 G->>L: accountant receipt and simulation disposition
```

A waiting report ends graph execution. A generic resume cannot approve. Re-entry requires fresh trusted context. A matching pointer is only an index into scoped durable history. The ledger rechecks actor, reviewer, permissions, effects, policy, quotation, usage and validity at the relevant transitions. Trusted synthetic accounting is independent of payload validity. A malformed output can still incur a known synthetic cost. Only a validated result recorded with a matching settled operation permits a successor. A receipt by itself cannot graduate a task to accepted graph output. Unknown and partial outcomes keep liabilities reserved and require independent reconciliation. Cancellation is issued externally via Ledger.apply and observed under the same tenant lock. Stale or cancelled workers cannot progress the protected path.

Failure reasons include invalid input or binding, unsupported capability, missing prerequisite, denied or expired authority, capacity, conflict, stale ownership, invalid output, permanent or transient failure and uncertain effect. Failed synthetic task attempts cannot authorize retries. The graph returns partially_executed, replanning_required or a specific wait/block as appropriate. ready_for_verification requires all simulation success markers plus durable verifying status. No outcome has verified=true.

## Checkpoint bridge

LangGraph 1.2.15 and langgraph-checkpoint 4.3.0 are installed. BaseCheckpointSaver.get_tuple, put and put_writes support runtime channels and pending writes. There is no installed PostgreSQL saver. This implementation uses neither arbitrary object serialization nor a separate LangGraph state store. It is a constrained restart bridge, not a general BaseCheckpointSaver implementation.

```mermaid
sequenceDiagram
 participant G as Graph node
 participant T as Locked transaction
 participant D as 0008 relations
 G->>T: load current workflow and plan
 T->>D: scoped command and node audit
 T->>D: versioned sg_checkpoint plus recovery marker
 T->>D: commit atomically
 T-->>G: ephemeral view and pointer
```

Each successful durable graph node uses the existing _Transaction inside one engine.begin with tenant and flow locking. The graph stores the node in sg_event and a graph_v1_recover marker carrying thread, version and recovery flag. The content-addressed pointer binds a deterministic tenant/property/workflow thread, revision, schema, restart node and SHA-256 of the sg_checkpoint JSON. All saved continuation nodes restart at recover. Checkpoint writes and protected graph effects commit together. The initial plan transaction, reviewer, cancellation and out-of-band reconciliation can advance the ledger independently. An advisory rejection or failed transaction need not write a checkpoint. A stale compatible checkpoint is only a reference for rebuilding. Incompatible version, wrong thread, missing marker, mismatched current snapshot or absent protected input blocks continuation. No use of pickle or tool-supplied graph state.

```mermaid
sequenceDiagram
 participant A as Restarted caller
 participant G as New graph
 participant L as Ledger
 A->>G: original trusted inputs and optional pointer
 G->>L: verify objective, identity, scope, revision, bindings
 G->>L: inspect saved snapshot, cancellation, leases and receipts
 alt uncertain effect
 G->>L: retain hold and record recovery
 G-->>A: reconciliation_required
 else cancelled
 G-->>A: cancelled
 else safe
 G->>L: rebuild ready set and recheck authorization
 G-->>A: bounded execution or next handoff
 end
```

## Interruption windows

|Window|Recovery|
|---|---|
|Before checkpoint insert or before commit|Rollback. Read the previous durable version and revalidate.|
|After checkpoint commit before graph state update|Discard the process projection and reconstruct.|
|Before reserve or after committed intent|Never allocate twice. Inspect prepared versus reserved state.|
|After claim|An active owner blocks another claim. Replace only after lease expiry within epoch bound.|
|After possible or result creation before receipt|Conservative unresolved hold. Do not infer non-dispatch from missing receipt.|
|After settlement before projection or during handoff|Require accepted simulation marker, reuse committed accounting, no duplicate invocation.|
|Interrupted cancellation or reconciliation|Inspect prior committed state under lock. Failed transactions leave prior holds intact.|

A concurrent recovery may conservatively quarantine an in-flight possible effect. No promise of liveness, exactly-once provider execution, or distributed scheduling. A database transaction cannot encompass an independent provider effect. Production requires provider idempotency, trusted receipts and an evidence-based verifier.

## Verification

Private synthetic PostgreSQL 17.11, READ COMMITTED, fsync on, existing chain through 0008_orchestration. Private Unix socket and NullPool. The inherited connection guard checks the database, temporary data directory, transport and isolation for each engine connection. Network-denied general regression and separate restricted TLS handshake fixtures. No real application configuration, clients or operational credentials. Test root name begins SGA005G-C to satisfy the existing guard. See the protected SGA-005C-Evidence directory for sanitized commands, XML, first and final predictions, scenario traces and reconciliation.

Frozen execution_v1 SHA-256 de4cdf46f8fa30b9868b62208095bb62c0961407c1734450ba8c76256dd0d56b. Developer-authored regression set. The 84 dependency-state fixtures cover eight DAG shapes, including failures, unavailable ancestors and terminal subsets. Twelve requests probe clarification, evidence and capacity routing. One hundred PostgreSQL traces exercise approval, simulation, recovery, invalid requests, replay, accounting, leases, limits, handoffs and branch failure. They are cases within tests, not separate pytest identities.

First pass 95/96 pure and 99/100 PostgreSQL. Optional report-scope clarification incorrectly interrupted routing. Restrict interruptions to blocking questions. The late-receipt fixture decreased cumulative tasks from one to zero, so accounting correctly rejected it. Supply one cumulative task with the later monetary total. No change to the frozen expected labels or accounting checks. Final regression 96/96 and 100/100. Neither result estimates independent production accuracy.

All graph paths terminate through project. Eleven genuine process interruptions and eleven separate recovery children test checkpoint insertion rollback, recover commit, pre-reservation, reservation commit, claim commit, possible effect, synthetic result creation, settlement, cancellation, reconciliation and verification handoff. Exit code 72 is intentional. Six pairs of child processes synchronize on private file barriers for preparation, duplicate resume, shared budgets, claim, cancellation and stale checkpoint. Counts are per final run. The earlier SGA-005G suite separately exercises 43 child processes including nine interruptions. No timing guarantee about the winning process. A competing caller may fail closed. These are application exits, not power-loss tests.

The 26 walkthroughs use real advisory objectives paired with representative control fixtures. The static fixture uses seo.technical and the conditional slice uses seo.linksource with synthetic identities. The traces do not constitute an executed website audit, actual crawl, evidence sufficiency check, or provider invocation. The selected SEO plan and the exercised control slice are separately recorded.

## Remaining boundaries and SGA-005D

No database migration or change to previous contracts. No production identity integration, real pricing, network execution, graph persistence package, row-level security, parallel worker pool, automatic retry, dynamic replanning or business verification. A blocking query can exceed a business time budget before the next boundary. Independent orchestration processes must supply an authoritative clock and current trusted bindings. The use of private 005G transaction methods requires compatibility tests on every ledger change. Tenant-wide locking and event counts require load testing and bounded query deadlines before deployment.

Future adapters must map exact capability and schema versions to typed input and output evidence, negotiate restricted permissions, distinguish transport failure from invalid evidence, provide receipt reconciliation and integrate independently verified upstream evidence for dependent static work. Keep simulation results segregated. A valid synthetic result is never an SEO claim. Live execution and SGA-005D require separate authorization.
