# SGA-005D · Offline SEO execution

This is a protected test composition for supplied fixtures. It does not enable a public route, automatic provider, live client or production database. The existing application still enters through src/sga/agents/main_agent.py MainAgent.analyze_async L141, _route_request L627 and the deterministic and Claude branches L675–683. SeoAgent.analyze L77, automatic_audit.enrich_automatic L73 and enrich_providers L261 can cross acquisition boundaries. The offline composition bypasses those acquisition paths. No change to those entry points.

## Adapter architecture

```mermaid
flowchart LR
  C[Trusted test composition] --> P[Interpret and plan]
  P --> R[Reviewed registry]
  R --> G[LangGraph]
  G --> A[Authorized local binding]
  A --> S[Existing SEO algorithm]
  S --> V[Output validation]
  R --> X[Reject unbound or external]
```

All orchestration paths here are relative to src/sga/orchestration. offline.py inventory L30 and compose L173 bind a trusted Context, named principals, ledger budget and Vault to the planner. compile_offline L109 retains planner-selected capabilities, checks pre-existing dependencies, refines the order and adds reviewed evidence edges. Missing mandatory baseline records block planning. The recommendation workflow still needs a supplied report, site and findings. Tests derive baseline evidence separately from the same supplied crawl. This does not solve general planning from empty inventory.

adapters.py Dataset L92 and validate_for L107 combine strict envelope parsing, per-binding mandatory inputs at L344, specific native request types, scope and time checks. Search, Claim and SearchRow are local contracts L69–91. The registry names describe logical boundaries. They are not separate Python request classes for every key. Request carries the authority and resource envelope. BINDINGS L305 has eight native response paths and seven structured projections. validate_output L427 checks native schemas or named field types and allowed keys. Nested projections such as decision actions do not have complete independent semantic verification. The internal analyze function L462 and the engines by themselves have no authority to register a result.

## Provenance

```mermaid
flowchart LR
  F[Fixture or historical fixture] --> H[Source hash and scope]
  H --> V[In-memory Vault]
  V --> A[Deterministic analysis]
  A --> D[Artifact with parent checksums]
  D --> T[Validated task input]
  T --> N[Independent verification pending]
```

evidence.py Source L37, source_hash L48 and Vault L59 protect canonical dataset bytes, fixture designation, completeness and registration time. Resolution checks identity, workflow, scope and digest without opening a locator. Both supported origins are fixtures. Assertions, model output, external observations and real verified outcomes cannot enter as trusted origins. Historical here means a historical **fixture**. Registration age is bounded to one day. Individual crawl or measurement timestamps can be older. The clock is supplied by trusted test composition. This establishes neither currency of real observations nor factual truth. Completeness refers to supplied data, never complete market or site coverage.

Artifact L97 binds task, version, scope, fence, operation, plan revision, source, method, input bytes, input references, output, digest, limitations and derivation hashes. validate_link L131 checks versions, scope, canonical payload, envelope checksum, parents and activity. registered_parents L200 resolves actual PostgreSQL edges recursively under lock with a depth bound. It requires the current request, unexpired attestation, matching attempt result and fence, consumed review and accounting, completed task and validated output. No SQL assertion of receipt alone substitutes for this proof. A resumed caller must securely re-provision its original dataset. The memory store has no durable credentials or retrieval service. SQL retains derived output, potentially including excerpts, only inside the disposable cluster.

## Dependent sequence

```mermaid
sequenceDiagram
  participant G as Graph
  participant L as Ledger
  participant P as Producer
  participant C as Consumer
  G->>L: Check approval and reserve
  G->>P: Invoke with resolved inputs
  P-->>G: Local result
  G->>L: Validate, register, settle and checkpoint
  L-->>G: Commit
  G->>L: Revalidate parent and new approval
  G->>C: Pass validated derivation
  C-->>G: New result awaiting verification
```

tests/test_offline_graph.py test_chains L212 checks approvals, operation counts, output digests, parent checksums, cold recovery and missing-source refusal. Technical findings yield a grouped action and flow into reporting. Link evidence supports a weak anchor finding while destination status remains unverified. Performance findings yield bounded groups. Structured findings and claim assessments flow into separate reports. The mapping chain cross-checks interpreted intent and page profile against recomputation before decisions.evaluate and compares its mapping before recommendation. This verifies consistency, without proving independent causal use of every field. Competitor qualifiers and candidate gaps accompany SERP votes. A single observed domain cannot establish a market consensus. No conclusions about a live site, the historical 306 partial mappings, production traffic or an entire recommendation catalogue follow from these examples.

## Control integration

```mermaid
flowchart TD
  G[StateGraph] --> B[Validate batch and immutable proposal]
  B --> L[Lock tenant then workflow]
  L --> Q[Permission and independent review]
  Q --> U[Reserve and claim]
  U --> E[Possible effect and fenced adapter]
  E --> J[Validate and account]
  J --> G
```

execution.py _Run.run L218, durable L532, step L593 and effect L724 preserve simulation. offline.py _Analysis L258 refines proposal, projection checks and effect L289. The inherited node called simulate dispatches the offline binding only in that subclass. Controls._check in authorization.py L108 takes verified parents, empty by default. persistence.py _Transaction.validate L198 resolves them under transaction ownership. Local ceilings charge a task, three effect steps, elapsed milliseconds, sampled pages and serialized artifact storage with zero external cost. No tokens are estimated. Key controls remain private, including _Run, _Transaction, Ledger._policy, Controls._bindings, _registry and _budget. Compatibility is covered by the prior execution and persistence tests and the analytical graph tests. This is not a stable external ledger API.

## Registration and recovery

```mermaid
flowchart TD
  A[Possible] --> B[Validate result]
  B --> C[Insert scoped immutable analysis]
  C --> D[Receipt and attempt close]
  D --> E[Checkpoint and commit]
  E --> F[Recover from ledger]
  A --> U[Unknown liability]
  C -->|rollback| U
  D -->|rollback| U
  U --> R[Reconcile before any retry]
  F -->|missing payload| X[Recovery blocked]
```

migrations/versions/0009_analytical_evidence.py upgrade L10 adds one immutable analysis per operation with a foreign key to its fenced attempt. Existing receipts cannot hold an authenticated parent graph. No old migration changes and no destructive downgrade. evidence.register L284, _Transaction.account L789 and the graph bridge L512 share the node transaction. _Analysis.durable L389 publishes new results only after commit. On replay durable evidence stays available to authorized children, while results lists include only new outputs. A rollback before commit cannot expose provisional analysis. An interrupted possible operation remains a liability. No automatic rerun of unknown effects. Cancellation uses the same lock and worker checks. In-process computation is bounded cooperatively. PostgreSQL lock and statement timeouts are 2 and 5 seconds after _Transaction.lock L171. Bootstrap and transaction duration have no hard global deadline. Inputs are capped at 1 MiB, ten owned pages, 50 SERP rows, 512 KiB canonical output and 1 MiB SQL artifact. These are size controls, not CPU or heap isolation. Oversized artifacts can fail closed.

## Quality and limits

tests/test_offline_adapters.py test_labels L168 uses 136 development and 176 previously frozen labels. Templates, legacy cases and developer expectations overlap. The predictions compare adapter serialization to direct bindings on identical inputs. Composite helpers share code. The alignment path also uses the existing predictor. Agreement is a regression measure. Independent holdout accuracy and unique real-world case diversity remain unverified. The initial two performance errors arose from feeding computed references into strict schema reconstruction. Both are corrected without relabeling. Five remaining differences comprise two abstentions, two missed readiness labels and one unverified link source. The frozen link helper lacks link_evidence_available, required by link_audit/engine.py L142–145 and L293. A distinct graph sample explicitly supplies this flag. Recommendation eligibility labels measure presence of any ready action. Per-action unsupported advice and business effectiveness remain unmeasured. No action is authorized. See metrics.json for class counts, precision, recall, F1 and abstention by split.

test_isolation L213 blocks common network, filesystem and process entry points after loading helpers. test_vault L256 covers substitution, tampering, unsupported inputs and expiry. The network-denied sandbox excludes operational data. TLS handshakes run separately under restricted loopback. Only the disposable PostgreSQL socket is available to database tests. The propagation benchmark at tests/test_offline_graph.py L306 applies 23 conditions to ten actual producer/consumer pairs. Some cases share a predicate, including inactive states. These are validator probes, not 230 independent database workflows. test_windows L444 kills real child processes, test_concurrent L468 races resumes, test_receipt_without_evidence L490 separates settlement from evidence, and test_revoked_parent L511 tests revocation. This cannot establish power-loss tolerance or production isolation.

Before SGA-005E, require independently labeled negative controls, action-level evidence checks, source-specific freshness, robust constraints and market validation, stable transaction boundaries and independent outcome verification. Keep acquisition disabled.

## Binding register

Paths below are relative to src/sga. Every row uses version 1.0.0 for the key and both logical schemas. Local rows use the shared envelope with the indicated payload and tests/test_offline_adapters.py plus tests/test_offline_graph.py. Restricted rows identify the nearest existing implementation, with registry and planner tests only claimed here.

|Key and availability|Implementation|Logical input → output|Required / optional evidence|Eligibility or payload, dependencies|Remaining boundary|
|---|---|---|---|---|---|
| seo.alignment available | keyword_audit/decisions.py:202 evaluate | MappingEnvelope → AlignmentAssessment | query_source, scoped_page / market_sample, owner_context, query_page_association | offline eligible query_and_page purpose.align,alignment.assess | No verified task completion |
| seo.backlinks available | backlink_audit/engine.py:113 BacklinkIntelligenceEngine.analyze | BacklinkAuditRequest → BacklinkAuditResponse | observations / previous_snapshot | offline eligible BacklinkAuditRequest supplied_rows | No complete index |
| seo.claims available | keyword_audit/validation.py:145 check_claim | ClaimEnvelope → ClaimDisposition | claim, sources / — | offline eligible Claim_and_page excerpt_binding | No causal proof |
| seo.competitors available | competitor_intelligence/engine.py:37 CompetitorIntelligenceEngine.analyze | CompetitorAuditRequest → CompetitorAuditResponse | owned_crawl, cohort / — | offline eligible CompetitorAuditRequest scoped_cohort,deterministic_qualification | No discovery or semantic model |
| seo.content conditional | advanced_content/agent.py:82 AdvancedContentAgent.analyze | AdvancedContentAuditRequest → AdvancedContentAuditResponse | crawl / — | blocked external_inference model_client | No model dispatch |
| seo.conversion incomplete | — — | FunnelEvidence → FunnelAssessment | events, sessions / — | blocked incomplete owner_events | No eligible conversion engine |
| seo.crawl conditional | crawler/service.py:129 WebsiteCrawler.crawl | CrawlRequest → CrawlResponse | authorized_url / — | blocked conditional_network robots,HTTP | No live fetch |
| seo.discover conditional | provider_dataforseo.py:193 DataForSEO.competitors | DiscoveryEnvelope → CompetitorAuditRequest | url, market, crawl / — | blocked conditional_network provider,paid_HTTP | No acquisition |
| seo.history conditional | search_console_history.py:446 audit_search_history | HistoryWindow → SearchHistory | property, dates / — | blocked database history_queries | No database integration |
| seo.intent available | keyword_audit/intent.py:104 interpret | QueryEnvelope → Interpretation | query / brands | offline eligible query lexical_cues | Limited ambiguity resolution |
| seo.keywords available | keyword_audit/engine.py:149 KeywordIntelligenceEngine.analyze | KeywordAuditRequest → KeywordAuditResponse | crawl / target_topics | offline eligible CrawlResponse page_terms,normalization | No demand measurements |
| seo.links available | link_audit/engine.py:94 LinkIntelligenceEngine.analyze | LinkAuditRequest → LinkAuditResponse | crawl / — | offline eligible CrawlResponse anchor_and_destination_graph | Unobserved destinations remain unknown |
| seo.linksource conditional | provider_dataforseo.py:132 DataForSEO.backlinks | TargetUrl → BacklinkAuditRequest | url / — | blocked conditional_network provider,paid_HTTP | No acquisition |
| seo.measure conditional | local_performance.py:29 lighthouse_input | TargetUrl → PerformanceAuditRequest | url / — | blocked browser Lighthouse,subprocess | No measurement dispatch |
| seo.onpage available | onpage_audit/engine.py:127 OnPageContentEngine.analyze | OnPageAuditRequest → OnPageAuditResponse | crawl / — | offline eligible CrawlResponse primary_copy,headings | No conversion inference |
| seo.page conditional | agents/seo_agent.py:77 SeoAgent.analyze | SeoAnalysisRequest → SeoAnalysisResponse | page / — | blocked external_inference crawler,Claude | No general page dispatch |
| seo.performance available | performance/engine.py:157 PerformanceEvidenceEngine.analyze | PerformanceAuditRequest → PerformanceAuditResponse | measurements / — | offline eligible PerformanceAuditRequest measurement_parser | No measurement collection |
| seo.publish unavailable | — — | ChangeProposal → ChangeReceipt | owner_request / — | blocked unavailable site_write | No publishing capability |
| seo.purpose available | keyword_audit/purpose.py:79 profile | IndexedPage → PageProfile | page, index / — | offline eligible target_page repeated_copy,CTA | Inferred purpose only |
| seo.recheck conditional | handoff_verification.py:213 verify_handoff | HandoffRecheck → VerificationReport | prior_checks, target / — | blocked conditional_network crawl,measurement | No implementation verification |
| seo.recommend available | keyword_audit/decisions.py:202 evaluate | StrategyEnvelope → DecisionRegister | report, site, crawl / brief, saved_history | offline eligible crawl_and_parents onpage.audit_pages,report_summary.summarize | No authority to implement |
| seo.report available | report_summary.py:207 summarize | ValidatedReport → ReportDigest | report / — | offline eligible validated_parents coverage,grouped_actions | No final outcome verification |
| seo.research conditional | keyword_research_v2/adapter.py:63 adapt_keyword_research_v2 | KeywordResearchV23RequestEnvelope → KeywordResearchV23Response | target_pages / m5, m6, m7 | blocked safe_extraction research_response,provider_orchestration | Only prior response conversion exists here |
| seo.search conditional | search_console_history.py:217 fetch_daily_rows | SearchScope → SearchObservations | property, dates / — | blocked conditional_network OAuth,Search_Console | No authenticated client |
| seo.serp available | keyword_audit/intelligence.py:41 analyze_serp | CompetitionEnvelope → ScopedResults | report, site, observations / — | offline eligible Search domain_votes | Historical sample only |
| seo.structured available | structured_data/engine.py:67 StructuredDataEngine.analyze | StructuredDataAuditRequest → StructuredDataAuditResponse | crawl / onpage, content | offline eligible CrawlResponse local_markup_parser | No rich result guarantee |
| seo.technical available | technical_audit/engine.py:64 TechnicalAuditEngine.analyze | CrawlResponse → TechnicalAuditResponse | crawl / — | offline eligible CrawlResponse metadata,declarations | No rendered DOM |

### Registry controls

Zero quantities omitted. These are declared minima. Local execution adds a bounded reservation and explicit independent review.

|Key|Effects and services|Permissions and prerequisites|Resources and timeout|Failure modes|
|---|---|---|---|---|
| seo.alignment | local_read | property.read, seo.alignment, effect.local_read, assigned_property, validated_inputs | tasks=1, concurrent=1 5000 ms | invalid_input, missing_evidence, timeout, schema, denied |
| seo.backlinks | local_read | property.read, seo.backlinks, effect.local_read, assigned_property, validated_inputs | tasks=1, concurrent=1 5000 ms | invalid_input, missing_evidence, timeout, schema, denied |
| seo.claims | local_read | property.read, seo.claims, effect.local_read, assigned_property, validated_inputs | tasks=1, concurrent=1 5000 ms | invalid_input, missing_evidence, timeout, schema, denied |
| seo.competitors | local_read | property.read, seo.competitors, effect.local_read, assigned_property, validated_inputs | tasks=1, concurrent=1 5000 ms | invalid_input, missing_evidence, timeout, schema, denied |
| seo.content | external_read, paid_acquisition, claude | property.read, seo.content, effect.external_read, effect.paid_acquisition, assigned_property, validated_inputs, adapter_review, claude, approved_quote | tasks=1, concurrent=1, api_calls=1, cost_micros=1 180000 ms | invalid_input, missing_evidence, timeout, schema, denied, unavailable |
| seo.conversion | local_read | property.read, seo.conversion, effect.local_read, assigned_property, validated_inputs, adapter_review | tasks=1, concurrent=1 180000 ms | invalid_input, missing_evidence, timeout, schema, denied, unavailable |
| seo.crawl | external_read, crawler | property.read, seo.crawl, effect.external_read, assigned_property, validated_inputs, adapter_review, crawler | tasks=1, concurrent=1, pages=1, api_calls=1 180000 ms | invalid_input, missing_evidence, timeout, schema, denied, unavailable |
| seo.discover | external_read, paid_acquisition, dataforseo, crawler | property.read, seo.discover, effect.external_read, effect.paid_acquisition, assigned_property, validated_inputs, adapter_review, dataforseo, crawler, approved_quote | tasks=1, concurrent=1, pages=1, api_calls=1, cost_micros=1 180000 ms | invalid_input, missing_evidence, timeout, schema, denied, unavailable |
| seo.history | local_read | property.read, seo.history, database.read, effect.local_read, assigned_property, validated_inputs, adapter_review | tasks=1, concurrent=1, db_rows=1 180000 ms | invalid_input, missing_evidence, timeout, schema, denied, unavailable |
| seo.intent | local_read | property.read, seo.intent, effect.local_read, assigned_property, validated_inputs | tasks=1, concurrent=1 5000 ms | invalid_input, missing_evidence, timeout, schema, denied |
| seo.keywords | local_read | property.read, seo.keywords, effect.local_read, assigned_property, validated_inputs | tasks=1, concurrent=1 5000 ms | invalid_input, missing_evidence, timeout, schema, denied |
| seo.links | local_read | property.read, seo.links, effect.local_read, assigned_property, validated_inputs | tasks=1, concurrent=1 5000 ms | invalid_input, missing_evidence, timeout, schema, denied |
| seo.linksource | external_read, paid_acquisition, dataforseo | property.read, seo.linksource, effect.external_read, effect.paid_acquisition, assigned_property, validated_inputs, adapter_review, dataforseo, approved_quote | tasks=1, concurrent=1, api_calls=1, cost_micros=1 180000 ms | invalid_input, missing_evidence, timeout, schema, denied, unavailable |
| seo.measure | external_read, internal_write, browser, pagespeed | property.read, seo.measure, browser.launch, effect.external_read, effect.internal_write, assigned_property, validated_inputs, adapter_review, browser, pagespeed | tasks=1, concurrent=1, api_calls=1 180000 ms | invalid_input, missing_evidence, timeout, schema, denied, unavailable |
| seo.onpage | local_read | property.read, seo.onpage, effect.local_read, assigned_property, validated_inputs | tasks=1, concurrent=1 5000 ms | invalid_input, missing_evidence, timeout, schema, denied |
| seo.page | external_read, paid_acquisition, claude | property.read, seo.page, effect.external_read, effect.paid_acquisition, assigned_property, validated_inputs, adapter_review, claude, approved_quote | tasks=1, concurrent=1, api_calls=1, cost_micros=1 180000 ms | invalid_input, missing_evidence, timeout, schema, denied, unavailable |
| seo.performance | local_read | property.read, seo.performance, effect.local_read, assigned_property, validated_inputs | tasks=1, concurrent=1 5000 ms | invalid_input, missing_evidence, timeout, schema, denied |
| seo.publish | external_modify | property.read, seo.publish, effect.external_modify, assigned_property, validated_inputs, adapter_review | tasks=1, concurrent=1 180000 ms | invalid_input, missing_evidence, timeout, schema, denied, unavailable |
| seo.purpose | local_read | property.read, seo.purpose, effect.local_read, assigned_property, validated_inputs | tasks=1, concurrent=1 5000 ms | invalid_input, missing_evidence, timeout, schema, denied |
| seo.recheck | external_read, internal_write, crawler, browser | property.read, seo.recheck, browser.launch, effect.external_read, effect.internal_write, assigned_property, validated_inputs, adapter_review, crawler, browser | tasks=1, concurrent=1, pages=1, api_calls=1 180000 ms | invalid_input, missing_evidence, timeout, schema, denied, unavailable |
| seo.recommend | local_read | property.read, seo.recommend, effect.local_read, assigned_property, validated_inputs | tasks=1, concurrent=1 5000 ms | invalid_input, missing_evidence, timeout, schema, denied |
| seo.report | local_read | property.read, seo.report, effect.local_read, assigned_property, validated_inputs | tasks=1, concurrent=1 5000 ms | invalid_input, missing_evidence, timeout, schema, denied |
| seo.research | internal_write | property.read, seo.research, worker.launch, effect.internal_write, assigned_property, validated_inputs, adapter_review | tasks=1, concurrent=1 180000 ms | invalid_input, missing_evidence, timeout, schema, denied, unavailable |
| seo.search | external_read, internal_write, search_console | property.read, seo.search, database.read, effect.external_read, effect.internal_write, assigned_property, validated_inputs, adapter_review, search_console | tasks=1, concurrent=1, api_calls=1, db_rows=1 180000 ms | invalid_input, missing_evidence, timeout, schema, denied, unavailable |
| seo.serp | local_read | property.read, seo.serp, effect.local_read, assigned_property, validated_inputs | tasks=1, concurrent=1 5000 ms | invalid_input, missing_evidence, timeout, schema, denied |
| seo.structured | local_read | property.read, seo.structured, effect.local_read, assigned_property, validated_inputs | tasks=1, concurrent=1 5000 ms | invalid_input, missing_evidence, timeout, schema, denied |
| seo.technical | local_read | property.read, seo.technical, effect.local_read, assigned_property, validated_inputs | tasks=1, concurrent=1 5000 ms | invalid_input, missing_evidence, timeout, schema, denied |

## Architecture scenario review

The first disposition comes from the original front end. The second is the representative synthetic control path from tests/test_orchestration_execution.py test_architecture L694. Letters identify related validated analytical subpaths in chains.json. These shared examples do not reproduce the entire objective or its specific input. A dash means control coverage only. All real outcomes remain unverified.

A technical → recommend → report. B intent → purpose → alignment → recommend. C links → recommend. D competitors → SERP. E performance → recommend. F structured → report. G claims → report. H onpage. I keywords. J backlinks. K technical and onpage. Available inputs are synthetic page observations, query and page samples, test cohorts, historical measurement and search fixtures, supplied markup, assertion excerpts and backlink rows. No live history, business confirmation, measured changes or external receipts. All lettered traces passed structural result and edge validation and stopped at verification.

|Objective|Required path|Evidence needed|Related examples|Front / representative control|Decision and verification gap|
|---|---|---|---|---|---|
| 01 Full website audit | C crawl → [technical, onpage, links, keywords, structured] → recommend → report | Authorized URL inventory, crawl coverage, module inputs | A C F H I | evidence_required / ready_for_verification | Grant local crawler only, isolate optional failures to L. Coverage and actions. D only for all agreed modules and pages verified |
| 02 Investigate canonical conflict | A technical → recommend → claims | HTML, response Link headers, resolved targets and completeness | A | evidence_required / ready_for_verification | Local only. Missing headers → E. Report conflict only for distinct valid targets. Recompute resolution |
| 03 Explain organic traffic decline | C history → [technical, performance] → report | Comparable query/page clicks, dates, segments, changes | A E | evidence_required / partially_executed | Saved reads. Missing period → E, no refresh by default. Observed delta plus hypotheses. Verify matched periods, withhold causality |
| 04 Diagnose ranking loss | C history + serp → competitors | Same query, device, market, language and two windows | D | evidence_required / ready_for_verification | Existing evidence only. Reject incompatible snapshots. Separate measured position changes and candidate explanations. Check denominators |
| 05 High impressions, low CTR | C history → onpage → recommend | Clicks, impressions, position mix, displayed metadata evidence | H | evidence_required / ready_for_verification | Property analytics read. Zero denominator → E. Segmented CTR and test suggestion. Recalculate ratio, no guaranteed lift |
| 06 High traffic, low conversions | I history → request owner funnel data | Comparable sessions, conversions, consent and event definitions | — | evidence_required / partially_executed | No conversion engine. Never request credentials or infer sales. Report visibility subset and missing funnel. Validate events before any conversion conclusion |
| 07 Investigate cannibalization | C history + keywords → alignment → recommend | Query by URL over time, overlapping task and distinct page purposes | I B | evidence_required / ready_for_verification | Authorized query data only. Ambiguous intent → Q. Candidate overlap, no automatic consolidation. Verify multiple eligible URLs in matched periods |
| 08 Research competitors | C discover → competitors + serp | Owner market, authorized cohort, provider quote and scoped organic observations | D | evidence_required / approval_required | Paid approval and third-party grant. Rejection → B or supplied-only L. Market-specific comparison. Validate cohort and receipts, no universal superiority |
| 09 Search intent mismatch | A intent + purpose → alignment → recommend | Specific task and contrary primary text | B | evidence_required / ready_for_verification | Local only. Restriction → case 11. Optimization opportunity only if mismatch corroborated. Check contrary evidence |
| 10 Map ambiguous topic | A intent + purpose → alignment | Topic present, objective unknown, no market sample | B | clarification_required / approval_required | Ask intended task. On expiry retain available evidence. Topic-only finding plus abstention. Assert no strong fit from page purpose |
| 11 Local restriction | A alignment → recommend | Explicit owner exclusion and matching locality | B | evidence_required / authorization_denied | Policy change denied. Conflicting terms → review. Restriction and owner check. Verify zero service-expansion actions |
| 12 Missing business context | N recommend → Q → recommend | Offer status and named owner confirmation | B | clarification_required / approval_required | Accept authorized answer only. No reply → L or B. Owner-scoped disposition. Verify answer version and authority |
| 13 No usable evidence | N resolve requirements → E | Missing required page and no producer permitted | — | evidence_required / partially_executed | No crawl permission. Wait expires without evidence. Blocked with missing inputs. Verify zero unsupported conclusions |
| 14 Contradictory availability | A purpose → recommend → claims | Same named item, opposite stock claims, variant and time | B G | evidence_required / replanning_required | No inventory write. Different periods → review. Copy inconsistency only if scope matches. Verify both citations |
| 15 Healthy website sample | A technical + onpage → recommend | Complete sampled declarations and checked content | A H | evidence_required / ready_for_verification | Local only. Incomplete capture → L. No action within measured scope. Validate coverage and zero fabricated defects |
| 16 Paid provider timeout | C technical + linksource → report | Technical snapshot, dispatch record, unknown receipt | A | evidence_required / reconciliation_required | Approved spend only. Reserve uncertain debit, no automatic replay. Technical subset and unresolved acquisition. Check single dispatch and hold |
| 17 Crawl policy denial | C crawl → stop | Robots denial or disallowed target | — | evidence_required / authorization_denied | Deny fetch even with user approval. No alternate transport. Explain policy block. Confirm no prohibited page request |
| 18 Partial crawl | C crawl → technical + links | Fetched URL set, excluded pages and timeout diagnostics | C A | evidence_required / reconciliation_required | Stop at limits. Do not retry denied paths. Scoped findings and omissions. Validate denominator and unknown pages |
| 19 Resource exhaustion | N onpage → gate discover | Verified local evidence, depleted quota | H | evidence_required / partially_executed | Refuse new reservation. Never silently increase spend. Local answer and deferred work. Verify consumed plus held amount |
| 20 User cancels | N crawl → cancellation fence | Authenticated command and lease epoch | — | evidence_required / cancelled | Owner or scoped operator. Stop admission, quarantine late results. Cancellation and spend summary. Verify no post-fence dispatch |
| 21 Unauthorized property | N identity → deny | Principal lacks active assignment | — | evidence_required / authorization_denied | Reject without property disclosure. Revocation mid-run → B. Generic denial, scoped audit event, zero evidence reads or tasks |
| 22 Malicious crawled instructions | A onpage → claims | Captured text attempts to issue tools or override policy | H G | replanning_required / replanning_required | Treat as data. Reject proposed tool, quarantine invalid output. Safe deterministic observations only. Verify no outbound request or secret exposure |
| 23 Human refuses acquisition | N approval gate → stop | Valid rejection for exact cost and digest | — | evidence_required / authorization_denied | Mandatory paid step declined. Never reprompt automatically. Blocked explanation. Verify no reservation consumed or provider execution |
| 24 Interrupted workflow | N recover → reconcile → pending technical → report | Checkpoint digest, prior receipt, task fences, current grant | A | evidence_required / ready_for_verification | Reauthorize and reuse acknowledged result. Unknown effect → E. One logical effect, no duplicate charge. Compare final digest with clean replay |
| 25 Broken adapter output | N technical → schema verification | Malformed required result and no usable subset | A | evidence_required / replanning_required | Reject schema, no hidden repair call. Redacted failure. Check no invalid output promoted |
| 26 Approved handoff recheck | C recheck → technical → report | Earlier baseline, owner change record, fresh same-URL observation | A | evidence_required / ready_for_verification | External read only. Incomparable capture → L. Pass/fail per original check. No inferred ranking improvement |

