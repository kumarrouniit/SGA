# SGA-004 • Main Orchestrator design

Decision proposal, 14 December 2026. No runtime changes. References are relative to src/sga unless explicitly rooted elsewhere. Line numbers refer to the accepted working tree, including untracked modules, not just the commit.

## What executes today

```mermaid
flowchart TD
  U[Browser or caller] --> F[FastAPI dependencies and property checks]
  F --> M[analyze_seo]
  M --> R[MainAgent.route_request]
  R -->|404 or 5xx and above| D[SeoAgent deterministic]
  R -->|other| L[ModelRouter then SeoAgent Claude]
  F --> H[create_run and AuditRun]
  H --> X[asyncio execute_run]
  X --> B[dashboard_audit]
  B --> S[site batches]
  B --> A[unified_seo_audit]
  S --> A
  B --> P[Specialist handlers]
  B --> E[Optional automatic enrichment]
  E --> K[Strategy and decision review]
  B --> K
  X --> O[pack_report and history]
```

- main.py:3 creates app via create_app. Composition root api.py:1101–1157 create_app constructs Database, BudgetCoordinator, Claude client, SeoAgent, MainAgent. Lines 1168–1291 wire app.state instances, semaphores, body limits and routers. No dynamic capability negotiation. database/models.py:120,177,243,284,328,404,527,547 supplies AccountRole, Session, Property, PropertyHost, AccountPropertyAssignment, SecurityAuditEvent, SearchConsoleDaily and SearchConsoleSync. No new workflow tenancy is assumed. specialists.py:70–120 catalog, SpecialistRunRequest.contract and submission_urls constrain specialist inputs. history.py:748–767 specialist_catalog and specialist_schema expose metadata. This is useful schema discovery, not effect policy.
- api.py:109–112 and history.py:49–55 install validate_browser_request and get_authenticated_account (auth/router.py:38,112,146 also defines get_authenticated_admin). auth/property_access.py:54–137 require_property_assignment normalizes submitted hosts, queries active account assignments, requires all hosts on one active property, sets host scope. Missing principal fails 401, denial 403, lookup failure 503. history.py:114 enroll_website requires admin. Do not infer permission to buy data from these checks.
- api.py:166–220 analyze_seo checks URL, awaits MainAgent.analyze_async and translates inference errors. agents/main_agent.py:96–157 AgentState contains request, route, decision, live budget and result. Graph compiled without saver. _route_request at 627–674 uses status 404 or >=500, otherwise prompt size, headings, model category and remaining money. _run_deterministic and _run_claude at 675–694 call SeoAgent.analyze (agents/seo_agent.py:77,278). The logged completion event in finally also runs on errors. Never use it as proof of success.
- Separate methods agents/main_agent.py:162–187 handle structured data, performance, advanced content and competitors outside that graph. api.py:595–616 competitor_intelligence_audit validates owned crawl, takes slot, invokes analyze_competitor_async. Deterministic analysis can be augmented by guarded model findings, _semantic_unavailable at 331 and _validate_competitor_semantics at 496 limit fallback and quotes.
- audit_workflow.py:130,173,190 AuditWorkflowRequest, ModuleFailure and AuditWorkflowResponse define the batch contract. api.py:814–917 unified_seo_audit authorizes submission, takes slot, reuses or obtains crawl, rechecks returned scope, then awaits selected technical, onpage, links, keywords, content, structured handlers in fixed order. Validation and module HTTP failures can be recorded individually. 401/403 escape. Keyword query evidence is filtered to audited URLs. api.py:723–803 keyword_seo_audit can itself crawl when evidence is absent.
- api.py:920–1006 dashboard_audit defers strategy via request.state, requests fresh automatic full-site crawling, delegates _dashboard_base_audit to audit_site, unified audit or specialist, optionally enriches then attaches strategy. site_audit.py:44–96 _analyze_batch bounds attempts at two, audit_site at 96,122,180–194,266 crawls, batches, compares pages and links, assesses indexability and optionally inspects URLs. automatic_audit.py:47,73,129–130,201–255,261,334–351,443–472 research_with_recovery, enrich_automatic and enrich_providers can save research batches, measure performance, read history, qualify competitors and collect links/outreach evidence. research_with_recovery retries once only on HTTP 409, 500, 503 or 504. enrich_automatic.failed at 80 retains partial or unavailable module status. These composites conceal multiple costs and effects from a naive wrapper.
- history.py:566–625 create_run authorizes, persists a running row, starts asyncio.create_task. execute_run at 503–561 calls app.state.run_workflow = dashboard_audit or retry_saved_checks (check_retries.py:33,254) or verify_handoff (handoff_verification.py:31,213). retry_checks and start_handoff_verification at history.py:628,700 authorize saved-run follow-ups. pack_report (report_storage.py:10,27) and final DB update bound report storage and redact unexpected failures. history.py:60,171,222,265,283,301,319,485 scopes list, children, detail and markdown, handoff, view and CSV retrieval. web/dashboard.js:48 polls running rows. No workflow event channel established.
- api.py:1125–1149 lifespan uses single-worker coordination, cancels tasks at shutdown. history.py:93 recover_interrupted changes running rows to interrupted, without continuing the plan. database/service.py:24–69 Database.transaction uses async PostgreSQL/psycopg. database/models.py:456–482 AuditRun constrains status, run kind, hierarchy and 25,000,000-byte report. See persistence proposal in STATE_AND_CONTRACTS.

## MainAgent capability assessment

|Ability|Status|Reason in agents/main_agent.py|
|---|---|---|
|Natural language objective|Absent|96–101 typed SEO payload|
|Deterministic routing|Implemented|627 status and rules|
|LLM routing|Absent|641–673 model selected by software|
|Multi-step objective planning|Absent|121–136 fixed graph|
|Task decomposition|Absent|121–136|
|Dynamic capability selection|Absent|105–135 dependencies fixed|
|Dependency resolution|Absent|125–135 fixed edges only|
|Conditional execution|Implemented|126 binary branch|
|Parallel task execution|Absent|126 exclusive route|
|State management|Partially implemented|96,147 invocation only|
|Evidence acquisition|Absent|627 uses supplied evidence, API crawls separately|
|Clarification|Absent|96 no waiting state|
|Replanning|Absent|134–136 terminal branches|
|Failure recovery|Partially implemented|331 specialist fallback only|
|Resource management|Partially implemented|145–150 audit budget, no workflow ledger|
|Result verification|Partially implemented|496 quote checks, no overall objective gate|
|Human approval|Absent|review instructions do not suspend execution|

The MainAgent is a bounded router with specialist facades. Operational provider availability and restart behavior under real load are not verified.

## Alternatives and decision records

|Criterion|A extend MainAgent|B central typed graph|C autonomous planners per agent|
|---|---|---|---|
|Compatibility|Easy at first, audit paths bypass it|Additive adapters|Rework specialist contracts|
|Reliability|Scattered retries|One bounded state machine|Nested retry multiplication|
|Maintenance|Growing request coupling|Explicit contracts|Planner protocol coordination|
|Security|Many checks to synchronize|One gate plus adapter recheck|Delegation and confused deputy risk|
|Explainability|Path-specific logs|Versioned decision trail|Cross-agent reconstruction|
|Execution control|Fixed handlers|DAG and reservation ledger|Distributed cancellation|
|Cost|Small initial change|Bounded deterministic core|Multiple planning calls|
|Scale|Single slot bottlenecks|Ready batches with limits|Coordination overhead|
|Testing|Many handler combinations|Replay and adapter suites|Interacting stochastic plans|
|Extensibility|Branch edits|Registry entries|Flexible if domains truly independent|
|Migration risk|Low initially, growing coupling|Moderate, feature-gated|High rewrite exposure|

**ADR 01 — Choose B.** Keep MainAgent for existing single-page callers. A leaves history and automatic paths outside the gate. C duplicates authority before separate objectives or budgets are demonstrated. Adopt a logical domain hierarchy with a single plan owner. SEO owns semantic correctness and deterministic engines. AEO and GEO reserve namespaces only, absent from executable discovery until separately reviewed manifests, tests, policy and owners exist.

**ADR 02 — Durable application ledger.** Graph controls transitions. PostgreSQL owns effects and authorizations. A checkpoint alone cannot reconcile a billed call. **ADR 03 — Evidence first.** Use deterministic templates and gates. Optional model interpretation may propose candidates only. **ADR 04 — Additive rollout.** No replacement of historical reports, public categories or existing handlers in place. Revisit distributed scheduling only after measuring queue saturation and proving fencing.

```mermaid
flowchart TD
  UI[Authenticated objectives] --> O[Main Orchestrator]
  O --> G[Independent policy and budget gate]
  G --> SEO[SEO domain adapter]
  SEO --> Tools[Existing deterministic tools and controlled providers]
  O -. reserved .-> AEO[Future AEO]
  O -. reserved .-> GEO[Future GEO]
  O <--> DB[Workflow ledger and evidence references]
  Tools --> V[Verification and synthesis]
  V --> O
```

## Component contracts

Each row is a proposed implementation. O = orchestrator, S = independent platform/security service, SEO = domain adapter. The input column names upstream dependencies. Only S can mint authority.

|Owner and component|Inputs → output|Failure and trust boundary|Reuse → new work|
|---|---|---|---|
|O interpreter|authenticated text + scope → Objective|ambiguous → clarify, ignore embedded permissions|schemas.py:23 StrictModel → candidate parser|
|O decomposition|Objective + templates → task goals|unknown objective → blocked, no code generation|audit_workflow.py:130 → objective templates|
|O registry|signed release manifest + health → scoped specs|duplicate/version mismatch deny, no plugins from prompts|specialists.py:70 → immutable index|
|O planner|goals + allowed specs + gaps → ExecutionPlan|infeasible → partial proposal, no execution|api.py:837 module order → bounded compiler|
|O resolver|plan + evidence/approval edges → ready set|cycle or missing producer → reject, typed predicates only|site_audit.py:44 batch precedent → DAG validation|
|O scheduler|ready set + leases + permits → ExecutionResult|timeout isolate, reject stale fence|api.py:825 semaphore → bounded dispatch|
|O requirements|spec + objective + repository → gaps or reusable refs|stale/conflict → hold, scoped reads only|keyword_audit/alignment.py:122 → evidence matching|
|S state|authorized events + revision → WorkflowState|CAS conflict reload, no raw request|database/service.py:69 → event reducer|
|S policy|principal + spec + target → PolicyDecision|revocation or unknown deny|auth/property_access.py:54 → effect checks|
|S budget|policy + estimate + ledger → reservation|exhaustion stop, no agent overrides|llm/budget.py:94 → multidimensional accounting|
|S approvals|decision + digest + actor → signed disposition|stale or rejected hold, bind scope|auth/router.py:146 → delegation and expiry|
|O verifier with SEO validators|result + requirements → VerificationResult|missing proof reject, no model self-certification|keyword_audit/validation.py:145 → completion predicates|
|O synthesis|verified records + gaps → WorkflowOutcome|conflict suppress edit, scope-filter output|report_summary.py:207 summarize → merge and rank|
|S recovery|checkpoint + durable effects → next safe revision|unknown dispatch quarantine, no blind replay|history.py:93 → reconciliation|
|S observability|transition + usage → redacted events|audit write failure prevents effects, restrict readers|history.py:540 → append-only trace|

## LangGraph fit and topology

Local static inspection under .venv/lib/python3.12/site-packages/langgraph, distribution 1.2.15 with langgraph-checkpoint 4.3.0. graph/state.py:131,667,982,1177–1200 StateGraph, add_node, add_conditional_edges and compile support typed schemas, conditional nodes and saver inheritance for subgraphs. types.py:833,903 Command and interrupt support resume with a saver. pregel/main.py:1489,1554,3154 exposes aget_state, aget_state_history and astream. checkpoint/base/__init__.py:199 BaseCheckpointSaver and checkpoint/memory/__init__.py:34 InMemorySaver are present. No local PostgreSQL saver package identified. These are source checks, not executed durability guarantees.

Use a typed graph projection with immutable IDs and revision. Validate each transition outside graph reducers. Nest only pure subflows. Start with explicit persisted waits and rebuild from the ledger. Native interrupt/resume may be used after saver validation with server-owned thread IDs and replay-safe nodes. Never dispatch before a replayable interrupt in the same node.

```mermaid
flowchart TD
  Start --> Auth --> Interpret
  Interpret -->|ambiguous| Wait
  Interpret --> Compile --> Resolve --> Evidence
  Evidence -->|gap| Wait
  Evidence -->|permitted producer within bounds| Compile
  Evidence --> Gate
  Gate -->|needs approval| Wait
  Gate -->|deny| Block
  Wait -->|valid event| Auth
  Gate -->|reserve| Dispatch --> Join --> Verify
  Verify -->|pending tasks| Resolve
  Verify -->|repairable gap| Evidence
  Verify -->|done or bounded stop| Synthesize --> FinalGate --> End
  Dispatch -->|uncertain effect| Reconcile
  Reconcile -->|known| Verify
  Reconcile -->|unresolved| Wait
```

Auth on resume reloads the saved objective and revision, never resets counters. Every node checks cancellation, deadline and authorization. FinalGate can withhold results. See sibling STATE_AND_CONTRACTS and SECURITY_AND_EVIDENCE for exact guards.
