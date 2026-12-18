# SGA-005H.1 — Trusted offline provisioning and decision recovery

## Scope

The only development root is `/Users/rouniitkumar/Desktop/SGA`. This is synthetic, local engineering. No operational integration is enabled. The release registry, 128-transition bound, depth, task, budget and three-plan limits stand. In particular, no production endpoint or application startup hook constructs the service. Existing FastAPI `src/sga/api.py:create_app` constructs the original database and MainAgent. `src/sga/agents/main_agent.py` retains routing. Never import this test composition into that factory.

## Trust model

`src/sga/auth/service.py:AuthenticatedAccount` supplies an account, roles, session UUID, expiry and CSRF digest. The application also checks property assignment separately. The local `Account` in `src/sga/orchestration/boundary.py` models the relevant identity fields, projects the account to an ID and requires separate trusted scope, owner, policy and revocation data. No cookies, login tokens, CSRF material or account queries enter the service. The owner and reviewer role labels are synthetic. They do not confer authority on similarly named web accounts. A real integration needs reviewed role mapping, account and membership lookup, anti-replay and CSRF controls, audit privacy and transactionally current revocation.

```mermaid
flowchart LR
  Boot[Private bootstrap] --> Directory[Opaque principal and trusted membership]
  Boot --> Policy[Context, shared caps and permit inventory]
  Directory --> Boundary
  Policy --> Boundary
  Request[Strict provision request and bytes] --> Boundary
  Boundary --> Compose[Planner and offline composition]
  Compose --> Service[OfflineService]
  Service --> Ledger[(Existing protected ledger)]
  Service --> Graph[Bounded LangGraph]
  Graph --> Adapters[Local SEO]
  Adapters --> Verify[Artifact and decision checks]
  Verify --> Reply[Qualified result]
```

Paths below are relative to `src/sga/orchestration`. Trusted Python boot code supplies an engine, clock, account and Principal mappings keyed by opaque handles, owner and accountant handles, a budgeted Context template, shared ceiling and SourcePermit inventory. Never deserialize any of these objects from a request. This is a trusted in-process capability boundary. A hostile Python host or database administrator is outside the model.

## Identity threat register

Tests below are in `tests/test_boundary_h1.py` except H (`tests/test_orchestration_interface.py`) and S (`tests/test_supersession.py`).

| Threat | Boundary and rule | Denial or safe outcome | Test |
|---|---|---|---|
| Forged account | authenticate resolves exact opaque handle and actor UUID | unauthorized | test_identity |
| Tenant impersonation | compare requested and effective tenant | forbidden_scope | test_identity |
| Property substitution | compare entire principal, account and context scope | unauthorized or forbidden_scope | test_identity |
| Session replay | session ID match, validity interval, audit sequence and approval state | stale or unauthorized | test_identity, H test_review |
| Membership revoked | reject revoked account on every request | unauthorized | test_identity |
| Expired session | enforce earlier account or Principal expiration | unauthorized | test_identity |
| Reviewer escalation | require both reviewer membership and Principal role distinct from owner | unauthorized | test_identity |
| Owner escalation | require exact owner handle and membership | unauthorized | test_identity |
| Ownership substitution | bind directory owner to original actor, restrict custody lookup | unauthorized | test_identity |
| Stale plan | current plan UUID, revision, digest and sequence | stale_revision | test_end_to_end |
| Duplicate approval | exact pending state, nonce, operation and version | approval_invalid or blocked | test_identity, test_race |
| Superseded approval | invalidate pending grants, reject old revision | stale or invalid | S test_replace, test_end_to_end |
| Cross-workflow evidence | exact permit scope, workflow, digest and owner | invalid_evidence or recovery_blocked | test_custody |
| Confused deputy | closed request vocabulary, reject controls, validate engine and role | no protected operation | test_custody, H test_isolation |

Session checks occur on entry and before delegated execution. No guarantee is made of instant mid-statement revocation. Scope forbids cross-property replays. Same-scope, same-request retries can intentionally read an earlier creation. Responses are never authority.

## Provisioning protocol

1. Under the disposable gate only, `bootstrap` creates one auxiliary PostgreSQL table, `fixture_custody`. The 14 orchestration relations already persist artifacts and decisions but lack original Dataset bytes. The auxiliary table holds no approval, reservation or financial authority. It is absent from migration history. Migration head stays `0010_verification`.
2. Call `Boundary.provision(handle, raw, payloads)`. Version 1.1 requires action preview or create, tenant, property, idempotency key, natural-language objective and one to three distinct authorized inventory hashes. Payloads are an ordered tuple of bytes. JSON bodies are bounded to 16 KiB. The permit catalog must be bound to the UUID derived by `identify` before creation. The caller supplies no sessions, implementation selector, ledger, URL loader, callback or credential.
3. Resolve context, subject, budget and policy through trusted composition. Rebuild the budget identity for the workflow. Validate current permits, payload bytes, completeness, schema, observation instant, expiry, synthetic provenance and retention. Decode each Dataset, validate scope and adapter prerequisites, reject instruction patterns, derive the inventory, compile the proposal and check registry and costs. Preview writes no workflow. Each permitted candidate revision is planned separately, with no implicit approval.
4. Derive a stable workflow UUID from owner, tenant, property and key. Keep objective, contract version, session, policy, registry, permits and exact payloads in the request envelope. `integration.initialize` writes that envelope under the existing transaction and compares it byte-for-byte on replay. The existing protected marker binds the plan and evidence. Concurrent contention may return recovery_blocked. Inspect state before retry. A changed envelope under a committed key conflicts. A failed transaction leaves no workflow or custody bytes.
5. Later calls use `Boundary.request` with H version 1.0 bindings. Authenticate again, load only the scoped workflow, verify envelope hash, recompute UUID, permits and plan and compare the reconstructed envelope. A missing payload, altered digest or missing grant blocks continuation. Each payload is bounded to 1 MiB and the combined encoded envelope to 4 MiB. Integrity is separate from factual truth.

```mermaid
sequenceDiagram
  participant Owner
  participant Boundary
  participant PG
  participant Reviewer
  Owner->>Boundary: Preview
  Boundary-->>Owner: Advisory only
  Owner->>Boundary: Create with scoped key
  Boundary->>PG: Atomic custody, flow, plan, marker and checkpoint
  Owner->>Boundary: Advance
  Boundary-->>Owner: Approval required
  Reviewer->>Boundary: Exact operation decision
  Owner->>Boundary: Advance
  Boundary->>PG: Reserve, claim, register, settle, verify
  Boundary-->>Owner: Evidence-qualified state
```

## Decisions and recovery

`verification_ledger.contract` adds verification, interpretation, deliverable, report and evidence versions, capability editions, registry and policy fingerprints, plan revision and source digest. The surrounding decision includes disposition, artifacts, objective and dimensions. Version identifiers for unversioned local schemas are pinned by this release and require manual maintenance. `compatibility` separates exact reuse, re-verification, incompatibility, missing metadata or bytes, supersession, stale conditions, historical-only use and reconciliation. A prospective 1.2.1 rule is tested only as a re-verification classification. There is no automatic upgrade. The current service admits exact compatible records only. Historical-only and stale classifications cannot grant execution authority. Old unversioned decisions stay blocked. No historical data is migrated.

```mermaid
flowchart TD
  Inspect --> Membership
  Membership --> Payload{Original bytes available and authorized?}
  Payload -->|No| Block[Fail closed]
  Payload -->|Yes| Version{Compatible decision?}
  Version -->|No| Block
  Version -->|Yes| Ledger{Unresolved dispatch?}
  Ledger -->|Yes| Reconcile[Hold liability]
  Ledger -->|No| Compare[Compare plan, parents, artifacts and decision]
  Compare --> Result
```

Revision preview rolls back read-side clock changes. Installation checks successor plan digest and sequence, version compatibility, policy continuity and source retention. Direct parents and retained dependencies are validated under existing rules. The old ledger owns approval consumption, revocation, cancellation and reconciliation. A possible effect prevents automatic retry. Pre-execution supersession remains the existing internal owner operation. It is not added as an unrestricted client command.

## Results

`interface.Qualified` associates capability edition, artifact hash, source digest, hashed subjects, observation times, supported claim, conflicts, limitations and verification guidance. A capability with no applicable deliverable yields artifact_only with no asserted support. This is a dimension-level projection. Native severity and per-issue detail are limited to what is independently justified. No raw client pages are returned. `integration.delivery` rechecks registered artifacts, stored assessment and decision hash. `AdviceLink` preserves native review, reason, evidence source and scoped follow-up. An empty related list means no supported matching recommendation dimension was established.

| Native status | Interpretation |
|---|---|
| eligible | Supported and eligible for implementation review |
| review | Manual review required |
| defect | Confirmed defect with remedy withheld |
| unsupported | Unsupported |
| insufficient | Insufficient evidence |
| conflicting | Conflicting evidence |
| prohibited | Restricted |
| none | No justified action |

Creation, execution, evidence validation, supported findings, recommendation suitability and objective satisfaction are separate. Implementation, business outcomes and causality remain false. No recommendation is authority to publish.

## Independent evaluation protocol

The existing protected E2 review-blinded.json and review-procedure.md are the starting materials. Keep their developer-exposed cases out of future held-out accuracy denominators. The 13 new engineering controls reuse synthetic source templates. They are regression probes. Neither they nor the workflow scenarios supply professional ground truth.

A custodian should recruit two independent reviewers with technical audit, intent mapping and recommendation experience, disclose conflicts and reserve new property-disjoint samples across all 13 topic groups before tuning. Freeze source hashes, timestamps, completeness, collection constraints, system versions and predictions. Randomize blinded IDs. First provide only observations, no model labels or expected corrections. Independently label defect, healthy, ambiguous, unsupported or abstain, with cited support, severity and missing evidence. Then release anonymized outputs for remedy suitability, prerequisites, harm, withholding and verification assessment. Require abstention for insufficient, stale or contradictory support. Retain both original labels and rationales. Send disagreements to an independent adjudicator. Preserve disagreement rates, raw agreement and chance-adjusted agreement where defined.

Report property and case counts, exclusions, split provenance, adjudicated sample sizes, error among scored cases, abstention among all cases and false eligibility among independently ineligible cases, with confidence intervals and separate per-topic counts. Empty denominators are undefined. No external recruitment or reviewer decisions were authorized here. Independent sample size is zero. Accuracy and false eligibility against professional labels remain unknown.

## Integration validation and measurements

The versioned H.1 boundary fixture freezes 192 model, parser and compatibility cases and references 24 scenarios in a separate register. This includes missing versus null versus structurally wrong fields, forbidden authority inputs and distinct compatibility decisions. It does not measure 216 independent production transactions. The A–X register spans fixture-driven assertions, concurrent processes and the H liability and budget paths. Some share an execution. H.1 test_identity, test_custody and test_history exercise the identity, inventory and decision boundaries. Test_end_to_end provisions five workflows directly from account, scope, objective and bytes. Test_cut kills subprocesses after identity verification, after the custody insert, after the marker and after commit. Test_race pairs creation, conflicting requests, grant versus denial, grant versus cancellation and competing cancellations. Test_cancel_during_ingestion pauses before commit. Test_grant_revision exercises the existing internal ledger with independent processes. The H suite adds cuts at flow creation, preparation, consumption, reservation, kernel invocation, registration, verification, revision, cancellation and recovery. No inference about power failure or hostile hosts follows.

Measurements below come from new.xml and matching r-h1 traces in the protected archive. SQL counts are SQLAlchemy cursor events including repeated engine checks, planning and readback. Elapsed times include fixture trace writes and mixed process load. A pause is an advance that requests review. The process high-water RSS was 193,437,696 bytes. RSS is cumulative for this test process. No isolated per-task allocation measurement is implied.

| Workflow | Graph transitions | Receipts | Approval pauses | SQL statements | Seconds |
|---|---:|---:|---:|---:|---:|
| Single technical | 13 | 1 | 1 | 675 | 4.63 |
| Mapping with reuse | 62 | 5 | 5 | 3887 | 26.69 |
| Structured data, claim branches and report | 61 | 5 | 4 | 3554 | 18.28 |
| Three revisions | 39 | 3 | 3 | 2123 | 19.46 |
| Mapping, recommendations and report | 121 | 10 | 9 | 9413 | 52.59 |

The large chain consumed ten tasks, leaving ten in the task allowance and seven transitions under 128. Its final assessment stayed partial. Four recommendations were insufficient and one required review. Shared-budget competition in H test_shared admitted one request to an approval pause and blocked one for exhaustion. See b-profileH for distinct kernel measurements. Median checkpoint, registration and verification calls were 8.56, 2.941 and 69.881 ms. Revision preview and installation in that trace took 162.18 and 224.34 ms. Direct recovery visits are recorded where the graph traces expose node names. Do not infer recovery-node counts from API status requests.

## First-pass evidence and remaining work

The initial link probe expected a verified source link to an unverified destination. Its source fixture lacked the availability flag. The first count was zero. The corrected fixture explicitly marks the supplied link observation available and preserves the expected count of one. The original run remains in first-analytics.json. The first broad run also encountered the default coordination lock held by another worker. A fresh snapshot and a separate private lock permit the API lifecycle tests to run without touching the other worker. No production configuration was changed.

Before deployment, require authenticated application provisioning, audited property and policy mapping, durable protected storage with encryption and retention enforcement, immutable permit custody, cancellation access during evidence loss, backward-compatible verifier dispatch, tested key rotation, distributed concurrency and capacity evaluation, privacy review, rate limiting and professionally adjudicated held-out evaluation. The service reconstructs every permitted revision on each call. An expired or unavailable candidate can block the entire workflow. No automatic bypass is provided. Predeclared evidence bytes, a scoped context and policy template remain mandatory. Newly acquired evidence after creation requires separate engineering. There is no live acquisition, arbitrary file ingestion, website modification or autonomous execution.

