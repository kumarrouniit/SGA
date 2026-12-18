# SGA-005E.2 — General objective sufficiency and durable DAG completion

**Decision — PARTIAL.** Local synthetic SEO verification only. No operational routing, external acquisition, installation, model inference, website edits or production data. Project root /Users/rouniitkumar/Desktop/SGA. Evidence directory /Users/rouniitkumar/SGA-Preservation/SGA-005E2-Evidence.

## Architecture review and defect map

The six SGA-004 design documents define a constrained planning and execution system. SGA-005A and B provide contracts, capabilities and proposals. F and G supply exact admission, accounting, locks and checkpoints. C supplies LangGraph coordination. D supplies registered native artifacts. E and E.1 introduced verification and limited revision support. These boundaries remain in place. Sixteen primary records, 27 capabilities, 22 families, 15 offline adapters and fourteen orchestration relations remain. No migration beyond 0010_verification.

|Observed defect|Focused correction|
|---|---|
|verification_ledger._decision matched entire requests to isolated positive phrases|deliverables.Dimension and qualify compose required claims from the original text, families and immutable recipes|
|A complete HTTP assessment could be obscured by missing title evidence|Separate claim, source, time, subject, method, limitations, status and conflict fields|
|execution._Run.durable repeated lock, projection, checkpoint and routing work|offline._Analysis.step combines pure decisions under the current lock. execution.ROUTES supports the resulting edges|
|retention.install required exactly one page|Monotone URL inventory and observation coverage changes, same-scope SERP refresh|
|Only a first-revision intent result was eligible|Recursive parent verification, original operation and intervening proofs, capability-specific input projections|
|Ten native rule groups lacked individual corroboration|action_review.corroborates checks actual source observations and identifies the missing prerequisite|
|An index of test functions lacked inspectable observations|Five frozen fixture versions, 33 case records, a blinded review packet and separate labels|

## Graph coordination

```mermaid
flowchart LR
    S[Recover and project] --> R[Resolve next task]
    R --> P[Prerequisites and authorization routing]
    P --> A[Prepare]
    A --> R
    R --> W[Return pending approvals]
    P --> B[Reserve under fresh checks]
    B --> C[Claim and fence]
    C --> E[Mark possible then analyze]
    E --> V[Validate output]
    V --> L[Register and settle]
    L --> R
    R --> F[Verification handoff]
    F --> D[Locked objective decision]
```

The previous nine task positions comprised four original tasks and five revised tasks. Intent was retained. Eight operations required approval and settlement. The eighth settlement arrived after 128 persisted node visits. The final settlement attempt was blocked before persistence. An incomplete chain resulted even though all eight analyses had run. Redundant routing around admission and approval pauses contributed to the limit. The data does not suggest a scheduling loop.

|Measured across two revisions|Legacy|Compact|
|---|---:|---:|
|Trace entries including local graph setup and projection|174|151|
|Durable nodes|128|106|
|Recoveries|9|9|
|Resolve / task selection|24|25|
|Prerequisites|16|16|
|Separate authorization routing|16|0|
|Separate approval wait|7|0|
|Separate verify handoff|1|0|
|Prepare, reserve, claim, possible, simulate and validate per stage|8|8|
|Settled receipts|7|8|
|Projection and dependency schedule calls inferred from durable code|257|212|

The legacy count includes one extra projection before rejection. Each successful durable node projects twice. The seven actual pauses, nine workflow entries and all protected actions remain. No claim is made about CPU time per dependency or production throughput. Authorization routing selects the next state. Actual authority is still independently checked at prepare, grant, reserve and claim. The compact path retains the 128 transition cap, task, recovery, depth, wall time, evidence and monetary limits. coordinate_verified selects compact coordination. Direct Session.run defaults to legacy behavior so old callers and the historical exhaustion assertion remain reproducible. Use compact=True for explicit offline coordination. Completion hands off to independent assessment. The larger recommendation objective still lacks complete evidence.

## Typed sufficiency

deliverables.py consumes validated artifacts after verification.assess. The locked decision stores a dimension for every recognized clause and an unresolved requirement for unsupported scope. The original family recipes supply mandatory evidence and claims. No planner-provided success flag is accepted. Scope, source hash, observation times, limits and contradictions remain attached. A shared timestamp appears once, while the underlying artifact retains the page associations. Business verification and authorization remain false. Unknown objectives, unrecognized clauses or extra requested outcomes block satisfaction.

|Family|Evidence and boundary|
|---|---|
|Technical|Supplied page status inventory, supported HTTP errors with exact evidence, complete title declaration and finding comparison, title absence|
|On-page|Scoped title inventory or verified absence. Content quality remains contextual|
|Full audit|Only observed checks. Denominator and full coverage remain mandatory|
|Intent|Current synthetic instructional query only. No current market inference|
|Mapping|Independent instructional purpose, ordered passage, title, heading and entity agreement. No conversion inference|
|Research|Observed copy and provenance only. No demand estimates|
|Content|Requires topical baseline beyond narrow checks|
|Internal|Nonempty complete local graph and verified destinations. No site-wide inference|
|Structured|One JSON-LD block per supplied page, local parsing and matching syntax failures. Empty blocks abstain. No feature eligibility|
|Competitor|Qualification IDs and evidence alone cannot establish comparable market performance|
|SERP|Matching query, market, language, device, ordered positions, titles and multiple domains. A snapshot cannot establish rank movement|
|Backlink|Observed source and target pairs only. No exhaustive profile|
|Performance|Measurement source, completeness and device checks. No general speed or causal conclusion|
|Claims|Exact non-actionable source excerpts only|
|Recommendations|Every action must be supported for narrow title eligibility. Owner restrictions prevail|
|Reporting|Exact registered parent identity, proof and no injected verified outcomes. Arbitrary prose remains unverified|
|Traffic, rankings, CTR and cannibalization|Require matched historical observations and appropriate cohorts|
|Implementation|Baseline, intervention and independently observed post-change capture required|
|Conversion|Unavailable even with events and sessions. Publication remains unavailable|

Direct inventories require a current complete fixture, a vault younger than one day, no crawl failures, page ages within seven days, and no historical window. Existing capability-specific windows remain in verification.py. The controlled vocabulary supports coordinated clauses, common prefixes and supplied-page scope. It does not interpret arbitrary natural language. The purpose and alignment checks remain conservative. A capability ID in established is interpreted with the attached dimensions, never as evidence for all related claims.

## Dependency reuse, revisions and recovery

```mermaid
flowchart TD
    Q[Query] --> I[Intent]
    I --> P[Purpose]
    H[Target page and repeated copy] --> P
    I --> A[Alignment]
    P --> A
    C[Crawl, entities and target] --> A
    A --> R[Recommendations]
    T[Technical observations] --> R
    R --> O[Report]
```

retention.projection allows query identity for intent, page and repeated-copy context for purpose and the whole crawl, query, target and entities for alignment. Reviewed crawl-only branches require the full crawl digest. All other outputs are conservatively recomputed. A changed parent prevents every dependent task from qualifying. Alignment remains sensitive to changes in unrelated crawl pages because the producer reads site context. Two independent-branch scenarios illustrate this tradeoff.

- With stale SERP data replaced, the entire original mapping chain remains valid. Four initial receipts plus one replacement cover eight task positions.
- With new metadata on other pages, intent and purpose remain valid across revisions two and three. Alignment and technical work execute again. Twelve positions consume eight receipts.

retained verifies original approval consumption, final actual receipt, fence, closed attempt, unchanged identity and registry, immutable output, source TTL, registered parent checksums, current edge set, intermediate assessments and audit-bound reuse metadata. Original source identity is preserved. The current vault must reproduce the reviewed input projection. Retaining a task never issues a new execution grant. The system depends on trusted PostgreSQL and vault provisioning. It does not archive complete historical source payloads inside the ledger.

```mermaid
stateDiagram-v2
    Verifying --> Blocked: conflict, no progress, liability, ceiling
    Verifying --> Installing: validated candidate and locked proof
    Installing --> Verifying: rollback
    Installing --> AwaitingApproval: atomic commit
    AwaitingApproval --> Executing: exact fresh grants
    Executing --> Verifying: complete evidence
    Executing --> Reconcile: possible effect and cancellation
    Reconcile --> Blocked: no automatic retry
```

revision installation uses the existing transaction and tenant then workflow locks. Scope, actor, deadline, original objective, context and budget are fixed. Coverage must improve through missing metadata, incomplete content, graph evidence, a recorded link destination or a fresh same-subject replacement for stale SERP evidence. Earlier source digests and equivalent data cannot count as progress. Three is the maximum revision number for this path. Unrelated URL additions, removals and foreign properties are rejected. sg_task.evidence records prior state and predecessor operations. sg_event records audited references. Historical plans remain intact. Newly executed tasks still require exact authority and accounting. A changed page is never a new authorization.

```mermaid
flowchart LR
    X[Restart] --> L[Lock tenant and workflow]
    L --> B{Matching active revision?}
    B -->|No| S[Reject stale worker]
    B -->|Yes| E{Available source and valid chain?}
    E -->|No| M[Block or request evidence]
    E -->|Yes| U{Uncertain effect?}
    U -->|Yes| R[Reconcile without retry]
    U -->|No| P[Project settled and outstanding operations]
```

Missing or invalid vault evidence at coordinate_verified returns non-authorizing minimum evidence advice. Corrupt persisted evidence can require operator reconciliation. Revisions are accepted only after a completed verification handoff. An outstanding grant blocks installation. Cancellation can invalidate that grant. Successful installation with a live outstanding grant was deliberately not enabled.

## Native recommendation review

All ten previously insufficient groups now undergo module, URL, source, remedy and acceptance comparisons. Matching a source fact does not supply a business prerequisite. Developer labels retain insufficient for all ten. No business restriction was present on these native fixtures. Restrictions are tested separately.

|Rule|Observation|Still required|
|---|---|---|
|HTTP_5XX_OBSERVED|503 response|Repeat capture and server diagnosis|
|CANONICAL_INVALID_DECLARATION|Unresolvable declaration|Owner-approved destination|
|META_ROBOTS_NOINDEX_OBSERVED|Explicit directive|Indexing policy|
|META_ROBOTS_INDEX_CONFLICT|Opposing directives|Resolve intended policy|
|H1_MULTIPLE_REVIEW|Multiple nonempty primary headings|Editorial context|
|HEADING_HIERARCHY_GAP|Skipped heading level|Document outline review|
|ONPAGE_H1_MISSING|Complete heading evidence without H1|Template intent|
|ONPAGE_THIN_CONTENT_REVIEW_CANDIDATE|Short observed text|Purpose and completeness assessment|
|JSONLD_TOP_LEVEL_SHAPE|Primitive JSON|Expected entity type|
|JSONLD_EMPTY_BLOCK|Empty block|Intended markup and source recapture|

Ten altered remedies were separately rejected. The existing missing-title cases remain defects without approved wording. Shared source parsers and the producer's templates introduce correlated error risk. Independent unsupported-action rate remains unknown.

## Evaluation and blinded review

The five e2_*_v1 fixtures were frozen before evaluation. The sample is developer-authored and overlaps existing synthetic helpers. It has no independent held-out split. The archive contains separate predictions, blinded observations and label index. Protocol for future review follows.

1. A custodian freezes the manifest, records reviewer identity and provides only review-blinded.json and a rubric. Keep the developer labels, source tests, predictions and case index inaccessible to reviewers.
2. Two SEO reviewers independently classify the requested deliverable and every affected action, cite observation IDs, identify missing prerequisites, confidence and contradictions, and record abstentions. Neither may tune code against the sample.
3. Freeze both responses with hashes before revealing labels. A third reviewer adjudicates disagreements with written source references. Preserve disagreements and first predictions.
4. Report coverage, abstentions, per-class denominators, agreement, unsupported proposals and critical false completions separately. Group related source templates and sites before defining any future held-out set. Keep this development population separate. No independent review has occurred.

Initial objective labels matched 10/10. The first quality run yielded 12/13 because the harness changed competitor page times without matching the supplied audit. The corrected harness evaluates the original dated input at its supplied clock. Final quality labels matched 13/13. Native reasons matched 10/10. An intermediate typed dimension rejected repeated page times. The corrected representation stores unique instants without removing any subject. Original failures and labels are preserved. The tested requests provide three positives each in the objective and quality sets. Empty positive denominators are undefined.

PostgreSQL tests cover two competing revisions, simultaneous recovery, competing downstream workers, shared capacity, cancellation, rejected stale authority and genuine process exits. During the available-budget race both plans installed. One remaining slot funded one replacement. The second admission stopped without another receipt. A cancelled revised operation retained its unresolved reservation after the possible-effect boundary. These are synthetic ledger tests, with no provider communication, power-loss or distributed failover guarantees.

The historical objective 283/286, proposal controls 200/200, normalized actions 105/105 and eligibility 210/210 remain unchanged. Empty, partial and stale conversion disagreements remain frozen. Adapter 305/312 then 307/312, graph 194/196 then 196/196 and lifecycle 195/196 then 196/196 remain historical records. No historical correction was relabelled.

## Remaining blockers

No independent analytical accuracy estimate, general arbitrary-language understanding, full-site guarantee, comprehensive report semantics or production orchestration readiness. A same-clock snapshot cannot certify a real ranking change. General task substitution, unrestricted inventory changes and transitive reuse outside the reviewed projections are unsupported. Active-grant invalidation during successful replacement is unproven. SGA-005H remains deferred.
