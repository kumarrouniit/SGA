"""Automatic specialist orchestration, preserving real source failures."""

from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict

from sga.automatic_history import save_research_batch
from sga.automatic_sources import SourceUnavailable, pagespeed_input
from sga.keyword_research_v2.saved_report import (
    research_from_report,
    research_source_batches,
)
from sga.local_performance import lighthouse_input
from sga.provider_dataforseo import DataForSEO
from sga.search_markets import (
    EUROPEAN_MARKETS,
    MARKET_NAMES,
    UNAVAILABLE_EUROPEAN_MARKETS,
)


class AutomaticReport(BaseModel):
    model_config = ConfigDict(extra="allow")
    status: str
    source_status: dict


def research_findings(value):
    return [
        dict(
            item,
            title=item.get("title")
            or item.get("kind")
            or item.get("classification")
            or "Research recommendation",
            recommendation=item.get("editorial_or_technical_action")
            or item.get("rationale"),
            priority=item.get("priority", "info"),
        )
        for key in ("page_overlap_findings", "topic_gap_findings", "recommendations")
        for item in value.get(key, [])
    ]


async def research_with_recovery(source, request, research):
    """Retry one transient offline worker failure, retaining all sandbox limits."""
    for attempt in range(2):
        try:
            return await research(source.contract(), request)
        except HTTPException as exc:
            if attempt or exc.status_code not in {409, 500, 503, 504}:
                raise


def research_batch_failure(batch_index, source, status_code):
    reason = {
        409: "The isolated keyword worker was busy after bounded recovery.",
        413: "The research batch exceeded an isolated worker resource limit.",
        422: "Saved evidence did not satisfy the research contract.",
        503: "The isolated keyword worker remained unavailable after bounded recovery.",
        504: "The isolated keyword worker timed out after bounded recovery.",
    }.get(status_code, "The isolated keyword worker did not complete this batch.")
    return {
        "batch_index": batch_index,
        "source_url": source.get("requested_url"),
        "status_code": status_code,
        "reason": reason,
    }


async def enrich_automatic(
    base, payload, request, performance, research, competitors, backlinks
):
    report = base.model_dump(mode="json")
    states = {}
    failures = report.setdefault("failures", [])

    def failed(module, reason, code=503):
        states[module] = {
            **states.get(module, {}),
            "status": "partial" if report.get(module) else "unavailable",
            "reason": reason,
        }
        failures.append({"module": module, "status_code": code, "reason": reason})

    url = (
        payload.crawl_request.url
        if payload.crawl_request
        else payload.crawl_evidence.requested_url
    )
    if payload.crawl_request and payload.crawl_request.full_site:
        coverage = report.get("coverage", {})
        root_host = urlsplit(url).hostname
        verified_robots = any(
            urlsplit(policy["url"]).hostname == root_host
            for policy in coverage.get("robots_policies", [])
        )
        if not report.get("pages_collected") or not verified_robots:
            reason = (
                "Automatic audit stopped before specialist checks and paid requests. "
                "A verified robots.txt policy and at least one crawled page are required."
            )
            for module in ("research", "performance", "competitors", "backlinks"):
                failed(module, reason)
            report.update(status="failed", automatic_specialists=True)
            return AutomaticReport(**report, source_status=states)
    keyword = report.get("keywords")
    if not keyword:
        failed(
            "research",
            "Keyword extraction must complete before automatic research can run.",
        )
    else:
        batches = []
        findings = []
        research_failures = 0
        failed_batches = []
        for batch_index, m5, m6 in research_source_batches(report):
            try:
                source = research_from_report(
                    getattr(request.state, "audit_run_id", None) or uuid4(),
                    {
                        "keywords": m5,
                        "content": m6,
                    },
                )
                result = await research_with_recovery(source, request, research)
                child_id = await save_research_batch(
                    request, result, source.requested_url
                )
                data = result.model_dump(mode="json")
                for item in research_findings(data):
                    findings.append(
                        {
                            key: value
                            for key, value in item.items()
                            if key
                            in {
                                "finding_id",
                                "title",
                                "priority",
                                "recommendation",
                                "description",
                                "rationale",
                                "page_urls",
                            }
                        }
                        | {"evidence_run_id": child_id}
                    )
                batches.append(
                    {
                        "run_id": child_id,
                        "batch_index": batch_index,
                        "source_audit_id": m5["audit_id"],
                        "pages_analyzed": len(
                            source.contract().request.authorized_target_pages
                        ),
                        "candidate_observations": len(
                            result.foundation.source_response.keyword_topic_candidates
                        ),
                        "page_mappings": len(result.foundation.page_mappings),
                    }
                )
            except HTTPException as exc:
                if exc.status_code in (401, 403):
                    raise
                research_failures += 1
                failed_batches.append(
                    research_batch_failure(batch_index, m5, exc.status_code)
                )
            except ValueError:
                research_failures += 1
                failed_batches.append(
                    research_batch_failure(batch_index, m5, 422)
                )
        if batches:
            report["research"] = {
                "batches": batches,
                "findings": findings,
                "limitations": [
                    "Automatic research reuses retained crawl keyword/content evidence. Up to 100 candidates are selected per batch; search demand is not measured."
                ],
            }
        states["research"] = {
            "status": "partial" if research_failures else "completed",
            "source": "SGA crawl → keyword/content specialists → protected Linux worker",
            "completed_batches": len(batches),
            "failed_batches": research_failures,
            "failed_batch_details": failed_batches,
        }
        if research_failures:
            failed(
                "research",
                f"{research_failures} research batches could not complete. Check the protected Linux worker and evidence readiness.",
            )
    lighthouse_diagnostics = []
    try:
        if request.app.state.settings.lighthouse_node:
            source = await lighthouse_input(
                url,
                request.app.state.settings,
                run_id=getattr(getattr(request, "state", None), "audit_run_id", None),
                diagnostics=lighthouse_diagnostics,
            )
            performance_source = "Local Lighthouse mobile measurement"
        else:
            source = await pagespeed_input(url, request.app.state.settings)
            performance_source = "Google PageSpeed Insights"
        measured = await performance(source, request)
        report["performance"] = measured.model_dump(mode="json")
        states["performance"] = {
            "status": "completed",
            "source": performance_source,
            "scope": "requested URL, mobile",
            "measured_pages": 1,
        }
    except TimeoutError:
        failed(
            "performance",
            "Local performance measurement exceeded its 150-second limit.",
        )
    except SourceUnavailable as exc:
        failed("performance", str(exc))
    except HTTPException as exc:
        if exc.status_code in (401, 403):
            raise
        failed(
            "performance",
            "Collected performance evidence could not be analyzed.",
            exc.status_code,
        )
    if lighthouse_diagnostics:
        states["performance"]["diagnostics"] = lighthouse_diagnostics
    await enrich_providers(
        report, states, failures, url, payload, request, competitors, backlinks
    )
    report["automatic_specialists"] = True
    report["limitations"] = [
        note
        for note in report.get("limitations", [])
        if "require separate" not in note and "require separate supplied" not in note
    ]
    report["limitations"].append(
        "Automatic mode records source readiness and failures. A missing provider or quota is not a completed specialist or proof of no issues."
    )
    if report["status"] == "completed" and failures:
        report["status"] = "partial"
    if report.get("full_site") and getattr(request.app.state, "database", None):
        from sga.database import DatabaseConfigurationError, DatabaseOperationError
        from sga.search_console_history import audit_search_history

        try:
            report["search_console_history"] = (await audit_search_history(request, url,payload.keyword_brief.history_days) if getattr(payload,"keyword_brief",None) else await audit_search_history(request,url))
        except (DatabaseConfigurationError, DatabaseOperationError):
            report["limitations"].append("Saved Search Console history could not be read.")
    return AutomaticReport(**report, source_status=states)


async def enrich_providers(
    report,
    states,
    failures,
    url,
    payload,
    request,
    competitors,
    backlinks,
    *,
    modules=None,
):
    """Refresh bounded provider checks without repeating crawl specialists."""

    def failed(module, reason, code=503):
        states[module] = {
            **states.get(module, {}),
            "status": "partial" if report.get(module) else "unavailable",
            "reason": reason,
        }
        failures.append({"module": module, "status_code": code, "reason": reason})

    settings = request.app.state.settings
    provider = DataForSEO(settings)
    locations = settings.dataforseo_markets_for_url(url)
    for module, handler in (("competitors", competitors), ("backlinks", backlinks)):
        if modules is not None and module not in modules:
            continue
        try:
            if module == "competitors":
                evidence = (
                    getattr(request.state, "workflow_crawl_evidence", None)
                    or payload.crawl_evidence
                )
                if evidence is None:
                    raise SourceUnavailable(
                        "First-party crawl evidence must be collected before competitor discovery."
                    )
                if locations:
                    business_mode = (
                        getattr(payload, "business_competitors", False)
                        or report.get("site_profile", {}).get("website_type")
                        == "service_business"
                    )
                    market_batches = [
                        batch
                        for batch in getattr(payload, "retained_competitor_batches", [])
                        if batch["discovery_location_code"] in locations
                    ]
                    retained_codes = {
                        b["discovery_location_code"] for b in market_batches
                    }
                    market_failures = []
                    for code in locations:
                        if code in retained_codes:
                            continue
                        try:
                            saved_discovery = getattr(
                                payload, "saved_provider_discovery", {}
                            ).get(code)
                            provider_options = {"location_code": code}
                            if saved_discovery is not None:
                                provider_options["discovery"] = saved_discovery
                            business_mode = (
                                getattr(payload, "business_competitors", False)
                                or report.get("site_profile", {}).get("website_type")
                                == "service_business"
                            )
                            if business_mode:
                                from sga.business_competitors import (
                                    qualify_business_competitors,
                                )

                                provider_input = await qualify_business_competitors(
                                    provider,
                                    url,
                                    evidence,
                                    request.app.state.website_crawler,
                                    **provider_options,
                                )
                            else:
                                provider_input = await provider.competitors(
                                    url,
                                    evidence,
                                    request.app.state.website_crawler,
                                    **provider_options,
                                )
                            provider.competitor_collection["stage"] = (
                                "specialist_analysis"
                            )
                            result = await handler(provider_input, request)
                            market_batches.append(
                                {
                                    **result.model_dump(mode="json"),
                                    "discovery_location_code": code,
                                    "discovery_language": "en",
                                    "homepage_collection": provider.competitor_collection,
                                    "comparison_mode": "business_service_pages"
                                    if business_mode
                                    else "homepage_sample",
                                }
                            )
                        except SourceUnavailable as exc:
                            market_failures.append(
                                {
                                    "location_code": code,
                                    "reason": str(exc),
                                    "homepage_collection": provider.competitor_collection,
                                }
                            )
                        except (HTTPException, ValueError) as exc:
                            if isinstance(exc, HTTPException) and exc.status_code in (
                                401,
                                403,
                            ):
                                raise
                            market_failures.append(
                                {
                                    "location_code": code,
                                    "reason": "Market evidence could not be collected or validated.",
                                    "homepage_collection": provider.competitor_collection,
                                    "validation_fields": [
                                        {"loc": list(e["loc"]), "type": e["type"]}
                                        for e in exc.errors(
                                            include_url=False, include_input=False
                                        )
                                    ][:8]
                                    if hasattr(exc, "errors")
                                    else [],
                                    "error_type": type(exc).__name__,
                                }
                            )
                    if market_batches:
                        report[module] = {
                            "batches": market_batches,
                            "findings": [
                                {
                                    **f,
                                    "discovery_location_code": b[
                                        "discovery_location_code"
                                    ],
                                }
                                for b in market_batches
                                for f in b.get("findings", [])
                            ],
                            "limitations": [
                                "English-language discovery samples up to two evidence-qualified providers and two software development service pages per provider. Website business claims are not independently verified."
                                if business_mode
                                else "Each market uses English-language discovery and up to three public competitor homepages. This is a bounded sample."
                            ],
                        }
                    states[module] = {
                        "status": "completed"
                        if not market_failures
                        else "partial"
                        if market_batches
                        else "unavailable",
                        "source": "DataForSEO API",
                        "requested_markets": locations,
                        "market_names": {
                            str(code): MARKET_NAMES[code]
                            for code in locations
                            if code in MARKET_NAMES
                        },
                        "completed_markets": [
                            b["discovery_location_code"] for b in market_batches
                        ],
                        "failed_markets": market_failures,
                        "scope": "Evidence-qualified business service-page comparisons; English-language discovery."
                        if business_mode
                        else "Up to three competitor homepages per market; English-language discovery.",
                    }
                    if EUROPEAN_MARKETS.keys() <= set(locations):
                        states[module]["unsupported_european_markets"] = list(
                            UNAVAILABLE_EUROPEAN_MARKETS
                        )
                    if market_failures:
                        failed(
                            module,
                            f"{len(market_failures)} of {len(locations)} search markets could not complete; inspect failed_markets for reasons.",
                        )
                    continue
                provider_input = await provider.competitors(
                    url, evidence, request.app.state.website_crawler
                )
            else:
                provider_input = await provider.backlinks(url)
            result = await handler(provider_input, request)
            report[module] = result.model_dump(mode="json")
            if module == "competitors":
                report[module]["homepage_collection"] = provider.competitor_collection
            if module == "backlinks":
                excluded = provider.backlink_collection.get(
                    "excluded_out_of_property_records", 0
                )
                unsupported = provider.backlink_collection.get(
                    "unsupported_destination_records", 0
                )
                if excluded or unsupported:
                    report[module].setdefault("limitations", []).append(
                        f"Excluded {excluded} records outside the assigned property and "
                        f"{unsupported} records with unsupported destinations. Coverage "
                        "is limited to eligible HTTPS destinations on assigned hosts."
                    )
                if report.get("full_site"):
                    from sga.backlink_outreach import collect_outreach

                    crawl = (
                        getattr(request.state, "workflow_crawl_evidence", None)
                        or payload.crawl_evidence
                    )
                    report[module]["outreach"] = await collect_outreach(
                        report,
                        provider,
                        request.app.state.website_crawler,
                        crawl,
                        getattr(request.state, "audit_property_name", None),
                        next(
                            iter(locations),
                            settings.dataforseo_location_code,
                        ),
                    )
            states[module] = {
                "status": "completed",
                "source": "DataForSEO API",
                **(provider.backlink_collection if module == "backlinks" else {}),
                "scope": "up to 3 competitor homepages / up to 100 referring-domain backlink observations; provider coverage is not exhaustive",
            }
        except SourceUnavailable as exc:
            failed(module, str(exc))
        except HTTPException as exc:
            if exc.status_code in (401, 403):
                raise
            failed(module, "Provider evidence could not be analyzed.", exc.status_code)
        except ValueError:
            failed(
                module,
                "Provider evidence did not satisfy the specialist input contract.",
                422,
            )
