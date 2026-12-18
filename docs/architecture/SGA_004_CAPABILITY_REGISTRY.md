# SGA-004 • SEO capability registry

Design only. Source paths relative to src/sga. Inventory describes existing code, not registered runtime tools. Each row proposes the stable ID seo.<key> at 1.0.0, owner SEO. A = available supplied-data path by inspection, C = conditional on listed prerequisites, I = incomplete for stated objective, U = unavailable. Only A and satisfied C may be considered, and neither grants permission. Unknown health for a required service closes that path. Never substitute a broader capability silently.

## Registry and adapters

Release-controlled manifests implement CapabilitySpec in STATE_AND_CONTRACTS. Resolve exact ID, version and schema digest from a read-only deployment table, validate unique IDs, handler binding and authorization coverage at startup. Plan against an immutable filtered snapshot. Pin version and digest through resume. Changed binding requires validation, new revision and fresh approvals. Breaking semantics require major version, additions minor, equivalent corrections patch. Retain old readers for history. No dynamic imports, user callbacks or model-provided handler strings.

Adapter input is a validated domain envelope plus scoped evidence handles and an ephemeral execution permit. Adapter returns ExecutionResult with typed output reference, observation lineage, omissions and usage. Pure adapters receive no client, HTTP request, DB connection or crawler. Never auto-call a handler that can silently enrich inputs. Explicit acquisition tasks produce evidence first. Legacy HTTP routes retain their own validated request/response types. Every output is revalidated, then checked against the last column. Missing proof yields a gap.

|Key / readiness|Input → output and dependencies|Actual source symbol|Supported conclusion / limit and verification|
|---|---|---|---|
|crawl C|CrawlRequest → CrawlResponse, authorized network|api.py:221 crawl_website, 1083 _require_local_crawler_caller, crawler/service.py:129 WebsiteCrawler.crawl, 439 _robots_parser, 536 _read_sitemaps, 618 _fetch, 730 _extract, crawler/urls.py:158 resolve_public_addresses|Observed pages only. Recheck hosts, denial, redirect chain and coverage before consuming|
|technical A|CrawlResponse → TechnicalAuditResponse|technical_audit/engine.py:64 TechnicalAuditEngine.analyze, 699, technical_audit/indexability.py:20 _canonical_declarations|Declaration evidence, no indexing guarantee. Compare resolved header and HTML targets and completeness|
|onpage A|CrawlResponse + OnPageAuditRequest options → OnPageAuditResponse|api.py:466 onpage_seo_audit, onpage_audit/engine.py:127 OnPageContentEngine.analyze|Observed page signals only. Check URL set and extraction gaps|
|content C|AdvancedContentAuditRequest → AdvancedContentAuditResponse, isolate optional inference|api.py:524 advanced_content_seo_audit, agents/main_agent.py:180 analyze_advanced_content_async, advanced_content/agent.py:82 analyze|Content observations, no truth guarantee. Validate cited excerpts and model mode|
|page C|SeoAnalysisRequest → SeoAnalysisResponse, status or paid model route|agents/main_agent.py:627 _route_request, agents/seo_agent.py:77 analyze|Only supplied page. Require validated output and claim review before display|
|keywords A|crawl + KeywordAuditRequest with model advisory disabled → KeywordAuditResponse|keyword_audit/engine.py:149–175 KeywordIntelligenceEngine.analyze|Candidates, mapped pages, clusters and extracted entities. Validate sources. No inferred search volumes|
|research C|KeywordResearchV23RequestEnvelope and M5/M6/M7 inputs → validated research result, isolated worker required|specialists.py:22, api.py:1009 keyword_research_v23, keyword_research_v2/topic_intelligence_worker.py:312 IsolatedKeywordResearchSupervisor.analyze, keyword_research_v2/topic_intelligence.py:156 analyze_keyword_research_v23, keyword_research_v2/adapter.py:474 validate_keyword_research_v2_source_references|Check worker readiness, quotas and input/output provenance. No implied live demand|
|intent A|query + brand context → Interpretation|keyword_audit/intent.py:86,104 interpret, keyword_audit/strategy.py:68 classify|Primary and secondary objectives may be unknown. Preserve abstention|
|purpose A|indexed page sections → profile|keyword_audit/purpose.py:79 profile, 372 index_page|Page-side purpose only. Check primary evidence|
|alignment A|mapping + page index + scoped markets + entity aliases → alignment dimensions|keyword_audit/decisions.py:238 evaluate calls keyword_audit/purpose.py:419 align, 514 delegates keyword_audit/alignment.py:122 assess, 89 commercial_support|Check topic, entity, task, capability and contradictions separately. No completion from CTA|
|competitors A|CompetitorAuditRequest → deterministic CompetitorAuditResponse|competitor_intelligence/engine.py:37 CompetitorIntelligenceEngine.analyze, api.py:595 competitor_intelligence_audit|Compare supplied cohort only. Leave optional semantic calls outside pure path. Verify comparable pages|
|serp A|report, site, supplied observations → scoped result groups|keyword_audit/strategy.py:181 competition, 265 rivalry|Separate query, language, market and snapshot. Check result type and URLs. No global ranking claim|
|discover C|market + URL + crawl → competitor evidence, paid DataForSEO and guarded fetches|provider_dataforseo.py:193 DataForSEO.competitors, automatic_audit.py:334–351 enrich_providers|Require location, cost and separate third-party scope. Deny composite until every effect is bounded|
|links A|crawl + LinkAuditRequest options → LinkAuditResponse|api.py:625 internal_link_seo_audit, link_audit/engine.py:94 LinkIntelligenceEngine.analyze|Observed edges, not a complete graph. Check crawl denominator|
|backlinks A|BacklinkAuditRequest with snapshots → BacklinkAuditResponse|backlink_audit/engine.py:113 BacklinkIntelligenceEngine.analyze, 218 _validate_records, 492 _compare_snapshots|Check comparable coverage before calling a loss. No automatic disavow|
|linksource C|URL → paid observations|provider_dataforseo.py:132 DataForSEO.backlinks, automatic_audit.py:447 enrich_providers|Require permitted target, quota and acquisition timestamp|
|performance A|PerformanceAuditRequest → PerformanceAuditResponse|performance/engine.py:157 PerformanceEvidenceEngine.analyze, agents/seo_agent.py:71 analyze_performance_evidence|Compare like device, source and window. Lab results alone cannot prove user outcomes|
|measure C|URL → local Lighthouse or PageSpeed evidence|local_performance.py:29 lighthouse_input, automatic_sources.py:16 pagespeed_input, automatic_audit.py:201–211 enrich_automatic|Local browser still needs network controls. Record mode, redirect policy, device and time|
|structured A|crawl plus optional on-page and content evidence → StructuredDataAuditResponse|api.py:382 structured_data_seo_audit, structured_data/agent.py:102 StructuredDataAgent.analyze_async gates optional Claude, structured_data/engine.py:67 StructuredDataEngine.analyze|Check syntax and captured declarations. No rich-result promise|
|history C|property + interval → saved search rows, authorized DB read|search_console_history.py:145 read_history, 446 audit_search_history, 420 coverage|Check properties, dimensions, completeness and comparable periods. Association only|
|search C|property grant + dates → acquired rows or inspection, scoped egress|search_console_auth.py:126 Connection.request, 150 connection_for, search_console_history.py:217 fetch_daily_rows, 287 refresh_history, 405 fetch_segmented, search_console_inspection.py:260 inspect_for_audit|Separate external read from saving at search_console_history.py:105 _save. No implied causal attribution|
|recommend A|report + site + crawl + brief → strategy and decision register|keyword_audit/strategy.py:381 build_strategy, 619 evaluate call, 726 attach_strategy also reads history. keyword_audit/decisions.py:202 evaluate, 294 add, 734 attach, keyword_audit/context_review.py:299 attach, keyword_audit/recommendations.py:71 document|Use supplied report, isolate history. Validate each action, exceptions, owner and references. Readiness confers no authority|
|claims A|claim + typed evidence → validation disposition|keyword_audit/validation.py:145 check_claim, 282 validate_review, 304 structured_claim, 466 validate_page_analysis|Verify target, excerpt and measure. A quoted claim does not establish causation|
|report A|validated report → digest, review rows and presentation|report_summary.py:207 summarize, keyword_audit/decision_reports.py:70 action_rows, history.py:283 download_markdown, 485 action_csv|Render only allowed references. Verify omissions, counts and escaping. Saved downloads require separate history permission|
|recheck C|approved earlier handoff + new observations → check deltas|handoff_verification.py:31 verification_plan, 213 verify_handoff, history.py:700 start_handoff_verification|Requires new authorized crawl or measurements. Compare exact original acceptance conditions, no automatic attribution|
|conversion I|business events and sessions → funnel diagnosis|audit_workflow.py:105 SeoBusinessContext and search_console_history.py:37 DailySearchRow lack a complete conversion event workflow|Request owner-supplied evidence. Do not schedule a conversion engine|
|publish U|website change|api.py:1150–1156 read-only service description, no corresponding specialist in specialists.py:70 catalog|Forbidden. Produce handoff only|

## Example spec, illustrative only

```
id seo.alignment    version 1.0.0    owner SEO    availability available
description Evaluate supplied query and candidate landing page
objectives [map_query, investigate_mismatch]
input MappingEnvelope@1    output AlignmentAssessment@1
requires [query_source, scoped_page]    optional [market_sample, owner_context, query_page_association]
preconditions [same_property, valid_time, page_index_available]
supports [topic, entity_overlap, conditional_task_fit, unknown]
excludes [guaranteed_conversion, functional_completion, inferred_global_intent]
permissions [property.read, seo.analyze]    external []    effects [local_read]
resources [1 CPU slot, 0 external calls, 0 tokens, 0 USD]
retry 0    timeout 5s    failures [invalid_input, missing_evidence, timeout, schema]
verify [page_binding, evidence_refs, no_task_from_topic, preserve_scope]
complete valid classified or explicit insufficient assessment with reason
```

A valid insufficient assessment completes the classification task. An objective asking for a verified destination remains unresolved. Input envelope binds query text, language, candidate URL, index ref and context refs. Output preserves the original decision and all dimensions rather than replacing them with one score. Execution requires actual schema bindings and tests in 005. Unspecified timeouts, worker isolation, unclassified embedded effects or missing validators disable registration.
