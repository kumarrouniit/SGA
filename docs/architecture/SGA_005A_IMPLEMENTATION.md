# SGA-005A • Typed contracts and inert SEO registry

Local implementation record, 14 December 2026. ADR-01 through ADR-04 preserved. No imports from existing application entry points into this package and no change to existing endpoints or agent behavior. Existing sga.schemas.StrictModel supplies extra-field rejection. The new Value base adds frozen strict validation, nested revalidation, immutable collections, finite values and UTC normalization.

## Contracts and limits

Under src/sga/orchestration/contracts.py, Objective, Task, TaskDependency and ExecutionPlan represent an untrusted goal and a bounded supplied DAG. WorkflowState, ExecutionResult, VerificationResult and WorkflowOutcome distinguish execution from verification and mandatory goal completion. EvidenceRequirement, EvidenceRecord, Finding and Recommendation keep scope, sources, classifications, uncertainty and negative versus absent observations. PolicyDecision and ApprovalRequest bind operations to actor, plan revision, task, capability, target, effects and digest. ResourceBudget separates consumed, reserved and unresolved usage. CapabilitySpec declares the reviewed surface without a function pointer.

- Supporting types include Scope, Interval, Schema, Ref, Key, Record, TaskSnapshot, Operation, Check, Usage and ProviderLimit. Strict literals encode closed statuses, objective kinds, predicates and effects. Open domain labels use bounded identifier syntax. UUIDs must be non-nil. Scope matching requires tenant and property equality and host containment. Specified dimensions must match exactly. Host labels are data, never a network safety decision.
- Contract schema version, exact capability version and binding version are distinct fields pinned to 1.0.0. Binding versions describe the proposed adapter boundary, independent of legacy analytical model versions such as KeywordResearchV23Response. Schema identifiers include proposed envelopes and projections. No adapter resolution occurs. Unsupported versions require a reviewed reader and manifest change. Plan revisions are integers 1–3 with parent validation, at most 24 tasks and six dependency levels.
- Use model_validate_json for wire payloads and model_dump_json for deterministic declaration-order serialization. Use native strict types including tuples in Python. Repeated maps in the design are immutable tuples of unique keyed records. Order contributes to the digest. Capability and registry digests are derived, not trusted input. No general canonical JSON interoperability claim.
- validate_links(*records) checks supplied records together, including scoped references, local content hashes, plan membership, task bindings, provenance cycles and approval binding. Supply the current snapshot only. Absent referenced records stay unresolved. Validation cannot establish signer identity, current permission, actual freshness, truth, business outcomes or completion. Policy and approval objects are descriptive only. Ready corrections remain separate from permission.
- Public labels and analytical outcomes follow src/sga/keyword_audit/decisions.py:17–25,332–348,578–592. Preserve review projection for restrictions, availability and content defects. No-action records omit a proposed edit. No changes to the existing action dictionaries.

## Registry

```python
from sga.orchestration.registry import CapabilityRegistry

inventory = CapabilityRegistry.standard()
alignment = inventory.lookup("seo.alignment", "1.0.0")
potential = inventory.candidates("map_query")
blank = CapabilityRegistry()
blank.register(alignment)
assert blank.lookup("seo.alignment", "1.0.0") == alignment
```

CapabilityRegistry() starts empty. register accepts only an exact revalidated declaration in the reviewed release. lookup requires both ID and version and raises KeyError for an unknown well-formed identity. discover filters on owner, availability, objective and effect. An effect filter tests membership, not safety. candidates only lists static available paths. validate_plan checks a supplied plan against the registry digest, known versions, objective, binding, evidence count and completion predicates. It cannot prove evidence quality or grant permission. Conditional paths stay out of static candidates. The registry stores immutable serialized snapshots, returns independent objects and does not load handlers.

The SGA-004 report counted 25 entries. The detailed [approved inventory](SGA_004_CAPABILITY_REGISTRY.md) contains **27**, all SEO. Source and adapter boundaries follow that table. See manifests.py:79 for declarations.

|Readiness|IDs after seo. prefix|
|---|---|
|Available (15)|technical, onpage, keywords, intent, purpose, alignment, competitors, serp, links, backlinks, performance, structured, recommend, claims, report|
|Conditional (10)|crawl, content, page, research, discover, linksource, measure, history, search, recheck|
|Incomplete (1)|conversion|
|Unavailable (1)|publish|

Effects overlap. Local read 17 includes incomplete conversion and conditional database history. History requires database.read and adapter review, never an unrestricted pure candidate. External read 8 includes all four paid declarations. Internal write 4 conservatively covers worker, browser, refresh and recheck paths. External modification appears only on disabled publishing. Destructive operations have zero entries. No AEO or GEO declarations.

For supplied-only paths, never substitute api.py:723 auto-crawl, keyword_audit/strategy.py:726 history access, structured_data/agent.py:102 optional Claude or agents/main_agent.py:187 competitor inference for the specified pure analysis. The keywords adapter must reject model advisory. Paid paths cover Claude escalation and DataForSEO discovery and links. Source-level classifications are not runtime readiness. Resource values are lower bounds, including a one-micro-USD nonzero sentinel for paid paths, never a quote or spend allowance. Default budget spend is zero. Timeout declarations are proposed bounds only. All declared retries are zero. No execution, provider, approval, persistence, LangGraph or planning service is enabled.

## Verification

tests/test_orchestration_registry.py constructs all 16 records and examples for audit, decline, ambiguous mapping, evidence gap, property denial, unknown paid result, budget exhaustion, rejection, partial outcome and interrupted state. The 26 SGA-004 scenarios remain design references. Ingress rejection is represented as a denial example. Recovery uses a checkpoint reference only. Neither represents a running workflow.

Focused 68/68 passed, including the cold interpreter with fail-on-access guards. The first development guard confused Python's standard-library secrets module with credential data. The corrected guard permits standard-library code. The first full run had eight report writer failures at src/sga/reporting.py:59 because directory-chain validation needed read access to the /private/tmp directory itself. The corrected sandbox permits that literal directory, keeping other temporary trees and external networking denied. No legacy test changes.

Final main 1,386 passed, 3 skipped, four TLS tests separately passed under same-process loopback controls. Combined 1,393 unique test IDs, 1,390 passed, zero failed, three skipped (live PostgreSQL migration and two live Claude tests). Exact reconciliation with 1,325 previous IDs and outcomes showed zero discrepancies. Focused tests are counted once. No new independent commercial accuracy measurement.

Accepted 271-file population unchanged. Tested 276-file fingerprint 0182dcbd404bd5d333bc9009a7e730b2614dddc21084ef58e8e7bd4a79efa129. Registry digest 98d62328b30d02a61ebf5105fd7ff5b0fce6d8a43672d6dbbc0a3dd86435bd6b. Architecture documents are hashed separately. Private evidence directory SGA-005A-Evidence contains execution records. No further milestone initiated.
