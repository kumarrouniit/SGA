"""Website discovery with small specialist batches and explicit coverage."""

from fastapi import HTTPException
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from sga.answer_readiness import AnswerReadiness, assess_answer_readiness
from sga.audit_workflow import AuditWorkflowRequest, ModuleFailure
from sga.keyword_audit.schemas import SearchQueryPageEvidence
from sga.search_console_inspection import inspect_for_audit
from sga.site_comparisons import compare_site
from sga.site_profile import detect_site
from sga.technical_audit.indexability import SUPERSEDED_RULES, audit_indexability
from sga.website_handoff import internal_link_check


class SiteAuditReport(BaseModel):
    site_profile: dict | None = None
    keyword_strategy: dict | None = None
    search_console_history: dict | None = None
    answer_readiness: AnswerReadiness | None = None
    full_site: bool = True
    search_query_page_evidence: list[SearchQueryPageEvidence] = []
    status: str
    pages_collected: int
    crawl_failures: int
    coverage: dict
    site_comparisons: dict
    broken_link_changes: list[dict] | None = None
    internal_link_check: dict | None = None
    canonical_indexability: dict | None = None
    url_inspection_evidence: list[dict] | None = None
    search_console_inspection: dict | None = None
    failures: list
    limitations: list[str]
    technical: dict | None = None
    onpage: dict | None = None
    links: dict | None = None
    keywords: dict | None = None
    content: dict | None = None
    structured: dict | None = None


async def _analyze_batch(batch, modules, request, analyze, query_evidence):
    results, failures = {}, {}
    pending = modules
    for attempt in range(2):
        try:
            result = await analyze(
                AuditWorkflowRequest(
                    crawl_evidence=batch,
                    modules=pending,
                    search_query_page_evidence=query_evidence,
                ),
                request,
            )
        except HTTPException as exc:
            if exc.status_code in (401, 403):
                raise
            batch_failures = {
                module: ModuleFailure(
                    module=module,
                    status_code=exc.status_code,
                    reason="Shared analysis could not start for this batch.",
                )
                for module in pending
            }
        else:
            batch_failures = {item.module: item for item in result.failures}
            for module in pending:
                if module in batch_failures:
                    continue
                value = getattr(result, module, None)
                if value is None:
                    batch_failures[module] = ModuleFailure(
                        module=module,
                        status_code=500,
                        reason="The specialist returned no result for this batch.",
                    )
                else:
                    results[module] = value
        failures.update(batch_failures)
        for module in results:
            failures.pop(module, None)
        pending = [
            module
            for module in pending
            if module in failures
            and failures[module].status_code in {409, 500, 503, 504}
        ]
        if not pending or attempt:
            break
    return results, failures.values()


async def audit_site(payload, request, crawl, analyze):
    evidence = await crawl(payload.crawl_request, request)
    results = {}
    failures = []
    batch_scope = {}
    module_coverage = {
        name: {
            "requested_page_responses": len(evidence.pages),
            "processed_page_responses": 0,
            "successful_batches": 0,
            "failed_batches": 0,
            "successful_batch_indices": [],
        }
        for name in payload.modules
    }
    for offset in range(0, len(evidence.pages), 10):
        batch = evidence.model_copy(
            update={
                "pages": evidence.pages[offset : offset + 10],
                "requested_url": str(
                    evidence.pages[offset].requested_url
                    or evidence.pages[offset].final_url
                ),
            }
        )
        urls = {str(page.final_url) for page in batch.pages}
        values, batch_failures = await _analyze_batch(
            batch,
            payload.modules,
            request,
            analyze,
            [
                row
                for row in payload.search_query_page_evidence
                if str(row.page_url) in urls
            ],
        )
        batch_index = offset // 10 + 1
        batch_scope[str(batch_index)] = [str(page.final_url) for page in batch.pages]
        for item in batch_failures:
            failures.append(
                item.model_dump(mode="json")
                | {
                    "batch_index": batch_index,
                    "page_urls": batch_scope[str(batch_index)],
                }
            )
            module_coverage[item.module]["failed_batches"] += 1
        for module, value in values.items():
            module_coverage[module]["processed_page_responses"] += len(batch.pages)
            module_coverage[module]["successful_batches"] += 1
            module_coverage[module]["successful_batch_indices"].append(batch_index)
            data = value.model_dump(mode="json")
            combined = results.setdefault(
                module,
                {
                    "findings": [],
                    "batches": [],
                    "summary": "Page checks plus comparisons across all collected pages.",
                },
            )
            # These local findings are superseded by the global pass. Keeping
            # batch orphan candidates would produce false positives for links
            # coming from other batches.
            global_rules = {
                "TITLE_DUPLICATE",
                "META_DESCRIPTION_DUPLICATE",
                "M6_CROSS_PAGE_DUPLICATION",
                "LINK_ORPHAN_CANDIDATE",
                "LINK_CONFIRMED_ORPHAN",
                "LINK_AMBIGUOUS_REPEATED_ANCHOR",
                "LINK_ANCHOR_NATURAL_VARIATION_REVIEW",
                "M5_POTENTIAL_PAGE_OVERLAP",
            }
            batch_findings = data.pop("findings", [])
            combined["findings"].extend(
                f for f in batch_findings if f.get("rule_id") not in global_rules
            )
            if module in {"keywords", "content"}:
                # Retain typed source reports for automatic research provenance.
                data["findings"] = batch_findings
            combined["batches"].append(data)
    if request is not None:
        request.state.workflow_crawl_evidence = evidence
    comparisons = await run_in_threadpool(compare_site, evidence, results)
    for finding in comparisons["findings"]:
        results[finding["module"]]["findings"].append(finding)
    changes, link_findings, link_coverage = await run_in_threadpool(
        internal_link_check, evidence
    )
    if "links" in results:
        results["links"]["findings"].extend(link_findings)
    elif "technical" in results:
        results["technical"]["findings"].extend(link_findings)
    indexability = None
    if "technical" in results or (
        "technical" in payload.modules and not evidence.pages
    ):
        indexability, indexability_findings = await run_in_threadpool(
            audit_indexability, evidence, payload.indexability_intent
        )
        if "technical" in results:
            declared = {
                row["declaring_url"]
                for row in indexability["observations"]
                if row["canonical_declarations"]
            }
            results["technical"]["findings"] = [
                finding
                for finding in results["technical"]["findings"]
                if finding.get("rule_id") not in SUPERSEDED_RULES
                and not (
                    finding.get("rule_id") == "CANONICAL_MISSING_ADVISORY"
                    and finding.get("affected_url") in declared
                )
            ] + indexability_findings
    complete = evidence.stop_reason == "discovery_exhausted" and not evidence.failures
    report = SiteAuditReport(
        site_profile=detect_site(evidence.pages),
        search_query_page_evidence=payload.search_query_page_evidence,
        answer_readiness=assess_answer_readiness(evidence),
        status="failed"
        if not results
        else "completed"
        if complete and not failures
        else "partial",
        pages_collected=len(evidence.pages),
        crawl_failures=len(evidence.failures),
        site_comparisons=comparisons,
        broken_link_changes=changes,
        internal_link_check=link_coverage,
        canonical_indexability=indexability,
        url_inspection_evidence=[
            row.model_dump(mode="json") for row in payload.url_inspection_evidence
        ],
        coverage={
            "modules": module_coverage,
            "batches": batch_scope,
            "robots_policies": [
                item.model_dump(mode="json") for item in evidence.robots_evidence
            ],
            "robots_attempts": [
                item.model_dump(mode="json") for item in evidence.robots_attempts
            ],
            "page_attempts": [
                item.model_dump(mode="json") for item in evidence.page_attempts
            ],
            "sitemap_documents": [
                item.model_dump(mode="json") for item in evidence.sitemap_documents
            ],
            "stop_reason": evidence.stop_reason,
            "discovered_urls": evidence.discovered_count,
            "attempted_urls": evidence.attempted_count,
            "audited_urls": [str(p.final_url) for p in evidence.pages],
            "crawl_failures": [f.model_dump(mode="json") for f in evidence.failures],
            "page_limit": payload.crawl_request.max_pages,
            "depth_limit": payload.crawl_request.max_depth,
        },
        failures=failures,
        limitations=[
            f"Website discovery stopped: {evidence.stop_reason}. Audited {len(evidence.pages)} pages from {evidence.discovered_count} discovered URLs.",
            "Full website mode follows public internal links and sitemaps; unlinked URLs, login-only pages and JavaScript-only links may be undiscoverable.",
            "Local crawl limits: 500 pages, 1,000 attempted URLs, depth 50 and 15 minutes. Robots exclusions and request failures are reported as incomplete coverage.",
            "Discovery is bounded to 200 internal links per page, five sitemap files and 2,000 discovered URLs.",
            "Page checks run in batches of 10. A separate global pass compares metadata, identical content, paragraph fingerprints, link relationships and observed keywords across all collected pages.",
            "Competitor, backlink, measured performance and advanced keyword research require separate evidence. No paid AI calls are made.",
        ],
        **results,
    )
    if request is not None and "technical" in payload.modules:
        report.search_console_inspection = await inspect_for_audit(
            {
                "requested_url": str(payload.crawl_request.url),
                "coverage": report.coverage,
                "technical": report.technical,
            },
            str(payload.crawl_request.url),
            request,
        )
    return report
