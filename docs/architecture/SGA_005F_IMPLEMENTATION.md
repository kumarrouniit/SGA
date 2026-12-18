# SGA-005F • Independent controls, synthetic reference

## Boundary

The planner remains disconnected. Proposal.authorized is false. Controls never executes anything and every Decision.dispatchable is false. The synthetic composition root owns an instance per workflow budget. It supplies an aware trusted clock, exact Principal assignments indexed by opaque in-process object handles, an approved policy digest, a ResourceBudget, immutable reviewed Attestations and trusted Quote records. Do not expose construction, handles or session revocation to clients. A record or hash alone is not authority. A caller able to build its own store cannot confer permission in another store.

Future application integration should translate src/sga/auth/service.py:85 AuthenticatedAccount from AuthService.authenticate at 460 (active session, account, version and expiry), auth/router.py:112 get_authenticated_account and auth/property_access.py:54 require_property_assignment into short-lived server-owned permissions. Independently resolve tenancy, current roles, assignments, revocation and target/evidence ownership. Never infer them from a domain or role string. Keep the existing inference coordinator in llm/budget.py:10 and treat config.py:164 provider limits as additional ceilings after trusted exact conversion. No production adapters, credentials, SQL or API changes.

## Policy

src/sga/orchestration/control_models.py defines frozen synthetic inputs and snapshots. authorization.py Controls serializes transitions. Time is supplied externally, normalized to UTC and valid on [issued, expires). Backward movement fails closed until the high-water mark is reached. No automatic renewal. UUID5 IDs derive from trusted operation identity and digest. Nonces must be unique logical effect keys assigned by a trusted coordinator across retries. Repeated submissions return replay without issuing a second grant.

Fail closed in order of typed input, clock/session, exact actor and scope, policy/registry/version, capability availability, explicit denial, permissions, independent effect set, immutable binding, prerequisite and adapter attestation, structural plan checks, resource shape and pricing, replay, approval and remaining capacity. Missing or inconsistent records fail validation or return a typed reason. Admin cannot bypass assignment. Check all actual effects, including external reads, paid acquisition, internal writes and database, inference, crawler or browser prerequisites. External modification and destruction remain disabled.

Available tasks require a validated supplied plan, matching digest, input, scoped evidence IDs, required labels and budget. Dependent tasks with unverified upstream success are withheld. Conditional operations require a separate reviewed acquisition binding with no analytical plan, confirmed synthetic prerequisites and adapter flag, explicit approval and applicable price. These checks simulate future eligibility only. A trusted evidence service must inspect payloads, freshness and actual truth. The planner's 24-hour heuristic is unchanged.

## Synthetic example

```python
# From the isolated test fixture only
engine, bindings, clock, _, _ = setup("linksource", "valid")
operation = bindings[0].request
assert engine.evaluate(ACT, operation, quote_id=uid(40)).reason == "approval"
assert engine.review(REV, operation, "granted") == "granted"
decision = engine.evaluate(ACT, operation, quote_id=uid(40), reserve=True)
assert engine.revalidate(ACT, decision, mark_possible=True)
assert engine.settle(ACC, operation, "unknown") == "unresolved"
assert engine.usage()["cost_micros"]["unresolved"] == 71
assert engine.settle(ACC, operation, "reconcile", operation.ceiling) == "reconciled"
```

Preview alone never reserves. A pending request may be recorded by evaluation. review requires a separate live authorized reviewer handle and operation-specific permission, budget approver for paid activity. Requested → granted or denied, granted → consumed, with expiration, invalidation and revocation checks including after consumption. Approval binds the full immutable operation and chosen quote. Consumption is single-use. A digest identifies parameters and scope, while the trusted handle and store establish provenance. No signing keys. Revalidate immediately before any future effect against the authoritative stored grant, session, approval, deadline, policy and reservation. mark_possible simulates a fence only. Scope and policy snapshots must be replaced through a trusted revocation and migration process in production.

## Accounting

resources.py computes per-dimension remaining capacity for global and applicable provider ceilings using integer USD micros and bounded Usage values. Aggregates use Python integers to retain overruns. Concurrency is a gauge. Prior unattributed consumption is conservatively charged against provider caps. Quotation ID, exact operation digest, provider, quantity, scope, source, price version, unit, maximum and validity are pinned. A missing price or one-micro structural marker is insufficient. Default budget spend is zero. No currency conversion. Configured ceilings and the approved request maximum both constrain reservations. Depth is checked separately. API calls and pages bound acquisition activity, DB rows proxy database usage. There is no live per-statement meter.

Pending and rejected evaluations do not create funded rows. A single RLock covers approval consumption, duplicate check, capacity test, reservation creation and ledger transitions. Reserved → released or expired only on confirmed non-dispatch, otherwise possible_dispatch → consumed, partial or unresolved. Unknown outcomes retain the full liability until an independently trusted accounting handle supplies final usage. No timeout proves non-dispatch. Explicit release after expiry returns capacity only for an unsent reservation. No automatic sweeper. A partial settlement means final known usage below the ceiling. Uncertain partial completion stays unresolved. Late reconciliation records actuals, rejects duplicates and freezes further admissions on overrun. Never retry an unknown effect.

Audit events expose sequence, time, scoped IDs, policy, operation digest and fixed reasons. Inspect events() and usage() only within the trusted service. No objective, provider payload, session token or raw exception is recorded. These records are neither durable nor tamper-proof. Pending review and accounting state are internal. The 197-case synthetic matrix tests control outcomes, including race losers and final settlement states. The 26 architecture probes exercise representative control conditions only, not actual SEO workflow execution.

## SGA-005G requirements

Use one authoritative transactional store across workers with composite tenant/property keys, an effect uniqueness constraint, serializable capacity allocation across shared budgets and provider quotas, atomic approval consumption plus reservation plus audit/outbox, fenced leases, durable clock and revocation checks, protected attestations and verified provider receipts. Enforce approver delegation and operation-specific evidence quality. Reconcile uncertain attempts after restart before replay. Test crash windows, simultaneous processes, failover and replay. A Python lock offers no crash rollback, distributed isolation or restart-safe guarantee. No current code authorizes real dispatch.
