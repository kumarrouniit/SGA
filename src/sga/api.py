import asyncio
import ipaddress
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import BoundedSemaphore

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from sga.advanced_content.schemas import (
    AdvancedContentAuditRequest,
    AdvancedContentAuditResponse,
)
from sga.agents.main_agent import MainAgent
from sga.agents.seo_agent import SeoAgent
from sga.audit_workflow import (
    AuditWorkflowRequest,
    AuditWorkflowResponse,
    ModuleFailure,
)
from sga.auth.cache_middleware import AuthNoStoreMiddleware
from sga.auth.property_access import crawl_property_urls, require_property_assignment
from sga.auth.router import (
    get_authenticated_account,
    validate_browser_request,
)
from sga.auth.router import router as auth_router
from sga.auth.service import AuthService
from sga.backlink_audit.engine import BacklinkIntelligenceEngine
from sga.backlink_audit.schemas import BacklinkAuditRequest, BacklinkAuditResponse
from sga.competitor_intelligence.engine import CompetitorIntelligenceEngine
from sga.competitor_intelligence.schemas import (
    CompetitorAuditRequest,
    CompetitorAuditResponse,
)
from sga.config import Settings, get_settings
from sga.crawler.errors import DnsRejected, UrlRejected
from sga.crawler.schemas import CrawlRequest, CrawlResponse
from sga.crawler.service import WebsiteCrawler
from sga.crawler.urls import active_hosts, canonicalize_url
from sga.dashboard import router as dashboard_router
from sga.database import Database, DatabaseConfigurationError, DatabaseOperationError
from sga.errors import (
    ClaudeAuthenticationError,
    ClaudeBudgetExceededError,
    ClaudeConfigurationError,
    ClaudeRateLimitError,
    ClaudeTimeoutError,
    ClaudeUnavailableError,
    InferenceBusyError,
    ModelOutputError,
)
from sga.history import recover_interrupted
from sga.history import router as history_router
from sga.keyword_audit.engine import KeywordIntelligenceEngine
from sga.keyword_audit.schemas import KeywordAuditRequest, KeywordAuditResponse
from sga.keyword_research_v2.adapter import (
    validate_keyword_research_v2_source_references,
)
from sga.keyword_research_v2.topic_intelligence_schemas import (
    KeywordResearchV23Response,
)
from sga.keyword_research_v2.topic_intelligence_worker import (
    IsolatedKeywordResearchSupervisor,
    KeywordResearchWorkerError,
)
from sga.link_audit.engine import LinkIntelligenceEngine
from sga.link_audit.middleware import LinkAuditBodyLimitMiddleware
from sga.link_audit.schemas import LinkAuditRequest, LinkAuditResponse
from sga.llm.anthropic_client import AnthropicClaudeClient, ClaudeJsonClient
from sga.llm.budget import BudgetCoordinator
from sga.observability import configure_logging
from sga.onpage_audit.engine import OnPageContentEngine
from sga.onpage_audit.schemas import OnPageAuditRequest, OnPageAuditResponse
from sga.performance.engine import PerformanceEvidenceError
from sga.performance.reports import AUDIT_JSON, AUDIT_MARKDOWN, write_reports
from sga.performance.schemas import PerformanceAuditRequest, PerformanceAuditResponse
from sga.process_coordination import single_worker_operation
from sga.schemas import (
    ClaudeStatus,
    SeoAnalysisRequest,
    SeoAnalysisResponse,
    SystemStatus,
)
from sga.search_console_history import router as search_console_router
from sga.specialists import (
    KeywordResearchV23RequestEnvelope,
    SpecialistRunRequest,
    submission_urls,
)
from sga.structured_data.engine import StructuredDataEngine
from sga.structured_data.schemas import (
    StructuredDataAuditRequest,
    StructuredDataAuditResponse,
)
from sga.technical_audit.engine import TechnicalAuditEngine
from sga.technical_audit.schemas import (
    TechnicalAuditRequest,
    TechnicalAuditResponse,
)

logger = logging.getLogger(__name__)
public_router = APIRouter()
router = APIRouter(
    dependencies=[
        Depends(validate_browser_request),
        Depends(get_authenticated_account),
    ]
)


@public_router.get("/health", tags=["health"])
def health() -> dict[str, str]:
    return {"status": "ok"}


def _crawl_scope_urls(
    crawl_evidence: CrawlResponse | None,
    crawl_request: CrawlRequest | None,
) -> list[str]:
    if crawl_evidence is not None:
        return crawl_property_urls(crawl_evidence)
    if crawl_request is not None:
        return [crawl_request.url]
    return []


@router.get(
    "/api/v1/system/status",
    response_model=SystemStatus,
    tags=["system"],
)
def system_status(request: Request) -> SystemStatus:
    settings: Settings = request.app.state.settings
    configured = settings.anthropic_api_key is not None
    logger.info(
        "system_status_checked",
        extra={
            "event": "system_status_checked",
            "claude_status": "configured" if configured else "unconfigured",
        },
    )
    return SystemStatus(
        claude=ClaudeStatus(
            status="configured" if configured else "unconfigured",
            models=[
                settings.claude_fast_model,
                settings.claude_balanced_model,
                settings.claude_advanced_model,
            ],
        )
    )


@router.post(
    "/api/v1/seo/analyze",
    response_model=SeoAnalysisResponse,
    response_model_exclude_none=True,
    tags=["seo"],
)
async def analyze_seo(
    payload: SeoAnalysisRequest,
    request: Request,
) -> SeoAnalysisResponse:
    await require_property_assignment(request, [str(payload.url)])
    agent: MainAgent = request.app.state.main_agent
    try:
        return await agent.analyze_async(payload)
    except InferenceBusyError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="SEO analysis is busy; retry shortly",
        ) from exc
    except ClaudeTimeoutError as exc:
        logger.warning("claude_request_timed_out")
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Claude request timed out",
        ) from exc
    except ClaudeAuthenticationError as exc:
        logger.warning("claude_authentication_failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Claude authentication is not configured or was rejected",
        ) from exc
    except ClaudeRateLimitError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Claude rate limit persisted after bounded retries",
        ) from exc
    except (ClaudeUnavailableError, ClaudeConfigurationError) as exc:
        logger.warning("claude_request_failed")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
        ) from exc
    except ClaudeBudgetExceededError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
        ) from exc
    except ModelOutputError as exc:
        logger.warning("model_output_rejected", extra={"reason": str(exc)})
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc


@router.post(
    "/api/v1/crawl",
    response_model=CrawlResponse,
    tags=["crawler"],
    summary="Crawl an authorized Guava Trees site (opt-in, read-only)",
)
async def crawl_website(payload: CrawlRequest, request: Request) -> CrawlResponse:
    await require_property_assignment(request, [payload.url])
    settings: Settings = request.app.state.settings
    if not settings.crawler_enabled:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Website crawling is disabled",
        )

    _require_local_crawler_caller(request)

    try:
        canonicalize_url(payload.url)
    except UrlRejected as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    crawler: WebsiteCrawler = request.app.state.website_crawler
    try:
        return await crawler.crawl(payload)
    except DnsRejected:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Authorized host DNS validation failed",
        ) from None


@router.post(
    "/api/v1/seo/technical-audit",
    response_model=TechnicalAuditResponse,
    tags=["technical SEO"],
    summary="Run deterministic checks over supplied crawl evidence",
)
async def technical_seo_audit(
    payload: TechnicalAuditRequest,
    request: Request,
) -> TechnicalAuditResponse:
    await require_property_assignment(
        request,
        _crawl_scope_urls(payload.crawl_evidence, payload.crawl_request),
    )
    audit_slot: BoundedSemaphore = request.app.state.technical_audit_slot
    if not audit_slot.acquire(blocking=False):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="A technical SEO audit is already running",
        )
    try:
        if payload.crawl_evidence is not None:
            crawl_evidence = payload.crawl_evidence
        else:
            settings: Settings = request.app.state.settings
            if not settings.crawler_enabled:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Website crawling is disabled",
                )
            _require_local_crawler_caller(request)
            crawl_request = payload.crawl_request
            if crawl_request is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="A crawl request is required",
                )
            try:
                canonicalize_url(crawl_request.url)
            except UrlRejected as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=str(exc),
                ) from exc
            crawler: WebsiteCrawler = request.app.state.website_crawler
            try:
                crawl_evidence = await crawler.crawl(crawl_request)
            except DnsRejected:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Authorized host DNS validation failed",
                ) from None
        engine: TechnicalAuditEngine = request.app.state.technical_audit_engine
        return await run_in_threadpool(engine.analyze, crawl_evidence)
    finally:
        audit_slot.release()


@router.post(
    "/api/v1/seo/performance-evidence-audit",
    response_model=PerformanceAuditResponse,
    tags=["performance"],
    summary="Audit caller-supplied Lighthouse, PageSpeed, and CrUX evidence offline",
)
async def performance_evidence_audit(
    payload: PerformanceAuditRequest,
    request: Request,
) -> PerformanceAuditResponse:
    await require_property_assignment(
        request,
        [
            payload.requested_url,
            *(
                source.audited_url
                for source in payload.evidence_sources
                if source.audited_url is not None
            ),
        ],
    )
    audit_slot: BoundedSemaphore = request.app.state.performance_audit_slot
    if not audit_slot.acquire(blocking=False):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="A performance evidence audit is already running",
        )
    try:
        main_agent: MainAgent = request.app.state.main_agent
        try:
            result = await run_in_threadpool(
                main_agent.analyze_performance_evidence,
                payload,
            )
        except PerformanceEvidenceError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc
        if payload.write_reports:
            settings: Settings = request.app.state.settings
            if settings.report_output_root is None:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Report writing requires an explicitly configured output root",
                )
            output_dir = Path("performance-evidence") / result.audit_id
            report_files = {
                AUDIT_JSON: str(output_dir / AUDIT_JSON),
                AUDIT_MARKDOWN: str(output_dir / AUDIT_MARKDOWN),
            }
            result = result.model_copy(update={"report_files": report_files})
            paths = await run_in_threadpool(
                lambda: write_reports(
                    result,
                    output_dir,
                    approved_root=settings.report_output_root,
                )
            )
            if len(paths) != 2:
                raise RuntimeError(
                    "Performance report writer returned an incomplete result"
                )
        return result
    finally:
        audit_slot.release()


@router.post(
    "/api/v1/seo/structured-data-audit",
    response_model=StructuredDataAuditResponse,
    tags=["structured data"],
    summary="Validate structured data from supplied saved crawl evidence",
)
async def structured_data_seo_audit(
    payload: StructuredDataAuditRequest,
    request: Request,
) -> StructuredDataAuditResponse:
    await require_property_assignment(
        request,
        _crawl_scope_urls(payload.crawl_evidence, payload.crawl_request),
    )
    audit_slot: BoundedSemaphore = request.app.state.structured_data_audit_slot
    if not audit_slot.acquire(blocking=False):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="A structured-data audit is already running",
        )
    try:
        if payload.crawl_evidence is not None:
            crawl_evidence = payload.crawl_evidence
        else:
            settings: Settings = request.app.state.settings
            if not settings.crawler_enabled:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Website crawling is disabled",
                )
            _require_local_crawler_caller(request)
            crawl_request = payload.crawl_request
            if crawl_request is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="A crawl request is required",
                )
            try:
                canonicalize_url(crawl_request.url)
            except UrlRejected as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=str(exc),
                ) from exc
            crawler: WebsiteCrawler = request.app.state.website_crawler
            try:
                crawl_evidence = await crawler.crawl(crawl_request)
            except DnsRejected:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Authorized host DNS validation failed",
                ) from None
        if payload.use_claude_semantics:
            main_agent: MainAgent = request.app.state.main_agent
            request_payload = StructuredDataAuditRequest(
                crawl_evidence=crawl_evidence,
                onpage_evidence=payload.onpage_evidence,
                advanced_content_evidence=payload.advanced_content_evidence,
                use_claude_semantics=True,
            )
            try:
                return await main_agent.analyze_structured_data_async(request_payload)
            except ValueError as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=str(exc),
                ) from exc
        engine: StructuredDataEngine = request.app.state.structured_data_engine
        try:
            return await run_in_threadpool(
                engine.analyze,
                crawl_evidence,
                onpage_evidence=payload.onpage_evidence,
                advanced_content_evidence=payload.advanced_content_evidence,
            )
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc
    finally:
        audit_slot.release()


@router.post(
    "/api/v1/seo/onpage-audit",
    response_model=OnPageAuditResponse,
    tags=["on-page SEO"],
    summary="Analyze supplied page-content evidence deterministically",
)
async def onpage_seo_audit(
    payload: OnPageAuditRequest,
    request: Request,
) -> OnPageAuditResponse:
    await require_property_assignment(
        request,
        _crawl_scope_urls(payload.crawl_evidence, payload.crawl_request),
    )
    audit_slot: BoundedSemaphore = request.app.state.onpage_audit_slot
    if not audit_slot.acquire(blocking=False):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="An on-page SEO audit is already running",
        )
    try:
        if payload.crawl_evidence is not None:
            crawl_evidence = payload.crawl_evidence
        else:
            settings: Settings = request.app.state.settings
            if not settings.crawler_enabled:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Website crawling is disabled",
                )
            _require_local_crawler_caller(request)
            crawl_request = payload.crawl_request
            if crawl_request is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="A crawl request is required",
                )
            try:
                canonicalize_url(crawl_request.url)
            except UrlRejected as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=str(exc),
                ) from exc
            crawler: WebsiteCrawler = request.app.state.website_crawler
            try:
                crawl_evidence = await crawler.crawl(crawl_request)
            except DnsRejected:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Authorized host DNS validation failed",
                ) from None
        engine: OnPageContentEngine = request.app.state.onpage_content_engine
        return await run_in_threadpool(engine.analyze, crawl_evidence, payload)
    finally:
        audit_slot.release()


@router.post(
    "/api/v1/seo/advanced-content-audit",
    response_model=AdvancedContentAuditResponse,
    tags=["advanced content"],
    summary="Run evidence-first advanced content intelligence",
)
async def advanced_content_seo_audit(
    payload: AdvancedContentAuditRequest,
    request: Request,
) -> AdvancedContentAuditResponse:
    await require_property_assignment(
        request,
        _crawl_scope_urls(payload.crawl_evidence, payload.crawl_request),
    )
    audit_slot: BoundedSemaphore = request.app.state.advanced_content_audit_slot
    if not audit_slot.acquire(blocking=False):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="An advanced content audit is already running",
        )
    try:
        if payload.crawl_evidence is not None:
            crawl_evidence = payload.crawl_evidence
        else:
            settings: Settings = request.app.state.settings
            if not settings.crawler_enabled:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Website crawling is disabled",
                )
            _require_local_crawler_caller(request)
            crawl_request = payload.crawl_request
            if crawl_request is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="A crawl request is required",
                )
            try:
                canonicalize_url(crawl_request.url)
            except UrlRejected as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=str(exc),
                ) from exc
            crawler: WebsiteCrawler = request.app.state.website_crawler
            try:
                crawl_evidence = await crawler.crawl(crawl_request)
            except DnsRejected:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Authorized host DNS validation failed",
                ) from None

        if payload.crawl_request is not None:
            values = payload.model_dump(mode="python", exclude={"crawl_request"})
            values["crawl_evidence"] = crawl_evidence
            payload = AdvancedContentAuditRequest.model_validate(values)
        main_agent: MainAgent = request.app.state.main_agent
        return await main_agent.analyze_advanced_content_async(
            crawl_evidence,
            payload,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    finally:
        audit_slot.release()


@router.post(
    "/api/v1/seo/competitor-audit",
    response_model=CompetitorAuditResponse,
    tags=["competitor intelligence"],
    summary="Compare supplied Guava Trees and competitor evidence offline",
)
async def competitor_intelligence_audit(
    payload: CompetitorAuditRequest,
    request: Request,
) -> CompetitorAuditResponse:
    await require_property_assignment(
        request,
        crawl_property_urls(payload.guava_crawl_evidence),
    )
    audit_slot: BoundedSemaphore = request.app.state.competitor_audit_slot
    if not audit_slot.acquire(blocking=False):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="A competitor intelligence audit is already running",
        )
    try:
        agent: MainAgent = request.app.state.main_agent
        engine: CompetitorIntelligenceEngine = (
            request.app.state.competitor_intelligence_engine
        )
        return await agent.analyze_competitor_async(payload, engine)
    finally:
        audit_slot.release()


@router.post(
    "/api/v1/seo/link-audit",
    response_model=LinkAuditResponse,
    tags=["internal-link SEO"],
    summary="Analyze internal links from supplied crawl evidence",
)
async def internal_link_seo_audit(
    payload: LinkAuditRequest,
    request: Request,
) -> LinkAuditResponse:
    await require_property_assignment(
        request,
        _crawl_scope_urls(payload.crawl_evidence, payload.crawl_request),
    )
    audit_slot: BoundedSemaphore = request.app.state.link_audit_slot
    if not audit_slot.acquire(blocking=False):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="An internal-link audit is already running",
        )
    try:
        if payload.crawl_evidence is not None:
            crawl_evidence = payload.crawl_evidence
        else:
            settings: Settings = request.app.state.settings
            if not settings.crawler_enabled:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Website crawling is disabled",
                )
            _require_local_crawler_caller(request)
            crawl_request = payload.crawl_request
            if crawl_request is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="A crawl request is required",
                )
            try:
                canonicalize_url(crawl_request.url)
            except UrlRejected as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=str(exc),
                ) from exc
            crawler: WebsiteCrawler = request.app.state.website_crawler
            try:
                crawl_evidence = await crawler.crawl(crawl_request)
            except DnsRejected:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Authorized host DNS validation failed",
                ) from None
        engine: LinkIntelligenceEngine = request.app.state.link_intelligence_engine
        return await run_in_threadpool(engine.analyze, crawl_evidence, payload)
    finally:
        audit_slot.release()


@router.post(
    "/api/v1/seo/backlink-audit",
    response_model=BacklinkAuditResponse,
    tags=["external-link SEO"],
    summary="Analyze validated external backlink evidence offline",
)
async def external_backlink_seo_audit(
    payload: BacklinkAuditRequest,
    request: Request,
) -> BacklinkAuditResponse:
    observations = list(payload.observations or ())
    for snapshot in (payload.current_snapshot, payload.previous_snapshot):
        if snapshot is not None:
            observations.extend(snapshot.observations)
    property_urls = [str(item.destination_url) for item in observations]
    for snapshot in (payload.current_snapshot, payload.previous_snapshot):
        if snapshot is not None:
            property_urls.extend(
                str(item.destination_url) for item in snapshot.confirmed_removals
            )
    property_urls.extend(str(item.url) for item in payload.target_topic_mappings)
    await require_property_assignment(request, property_urls)
    audit_slot: BoundedSemaphore = request.app.state.backlink_audit_slot
    if not audit_slot.acquire(blocking=False):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="An external-backlink audit is already running",
        )
    try:
        engine = BacklinkIntelligenceEngine(active_hosts())
        return await run_in_threadpool(engine.analyze, payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    finally:
        audit_slot.release()


@router.post(
    "/api/v1/seo/keyword-audit",
    response_model=KeywordAuditResponse,
    tags=["keyword and semantic SEO"],
    summary="Analyze supplied keyword and semantic evidence",
)
async def keyword_seo_audit(
    payload: KeywordAuditRequest,
    request: Request,
) -> KeywordAuditResponse:
    await require_property_assignment(
        request,
        _crawl_scope_urls(payload.crawl_evidence, payload.crawl_request)
        + [str(row.page_url) for row in payload.search_query_page_evidence],
    )
    audit_slot: BoundedSemaphore = request.app.state.keyword_audit_slot
    if not audit_slot.acquire(blocking=False):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="A keyword intelligence audit is already running",
        )
    try:
        if payload.crawl_evidence is not None:
            crawl_evidence = payload.crawl_evidence
        else:
            settings: Settings = request.app.state.settings
            if not settings.crawler_enabled:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Website crawling is disabled",
                )
            _require_local_crawler_caller(request)
            crawl_request = payload.crawl_request
            if crawl_request is None:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail="A crawl request is required",
                )
            try:
                canonicalize_url(crawl_request.url)
            except UrlRejected as exc:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                    detail=str(exc),
                ) from exc
            crawler: WebsiteCrawler = request.app.state.website_crawler
            try:
                crawl_evidence = await crawler.crawl(crawl_request)
            except DnsRejected:
                raise HTTPException(
                    status_code=status.HTTP_502_BAD_GATEWAY,
                    detail="Authorized host DNS validation failed",
                ) from None
        engine: KeywordIntelligenceEngine = (
            request.app.state.keyword_intelligence_engine
        )
        return await run_in_threadpool(engine.analyze, crawl_evidence, payload)
    except InferenceBusyError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Analysis is busy; retry shortly",
        ) from exc
    except ClaudeTimeoutError as exc:
        raise HTTPException(
            status_code=504, detail="Claude intent advisory timed out"
        ) from exc
    except ClaudeAuthenticationError as exc:
        raise HTTPException(
            status_code=503,
            detail="Claude authentication is not configured or was rejected",
        ) from exc
    except ClaudeRateLimitError as exc:
        raise HTTPException(
            status_code=503,
            detail="Claude rate limit persisted after bounded retries",
        ) from exc
    except (ClaudeUnavailableError, ClaudeConfigurationError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ClaudeBudgetExceededError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except ModelOutputError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc
    finally:
        audit_slot.release()


@router.post(
    "/api/v1/seo/audit", response_model=AuditWorkflowResponse, tags=["SEO workflow"]
)
async def unified_seo_audit(
    payload: AuditWorkflowRequest, request: Request
) -> AuditWorkflowResponse:
    if payload.automatic_specialists or (
        payload.crawl_request and payload.crawl_request.full_site
    ):
        raise HTTPException(
            422,
            "Start full website audits through /api/v1/audit-runs so the report is saved durably",
        )
    await require_property_assignment(request, submission_urls(payload))
    slot = request.app.state.audit_workflow_slot
    if not slot.acquire(blocking=False):
        raise HTTPException(
            status_code=503, detail="An SEO workflow is already running"
        )
    try:
        evidence = payload.crawl_evidence
        if evidence is None:
            evidence = await crawl_website(payload.crawl_request, request)
        request.state.workflow_crawl_evidence = evidence
        # Authorize the complete returned evidence before any engine runs.
        await require_property_assignment(request, crawl_property_urls(evidence))
        results = {}
        failures = []
        audited_urls = {str(page.final_url) for page in evidence.pages}
        modules = [
            ("technical", technical_seo_audit, TechnicalAuditRequest),
            ("onpage", onpage_seo_audit, OnPageAuditRequest),
            ("links", internal_link_seo_audit, LinkAuditRequest),
            ("keywords", keyword_seo_audit, KeywordAuditRequest),
            ("content", advanced_content_seo_audit, AdvancedContentAuditRequest),
            ("structured", structured_data_seo_audit, StructuredDataAuditRequest),
        ]
        for name, handler, contract in modules:
            if name not in payload.modules:
                continue
            try:
                options = (
                    {
                        "audited_at": datetime.now(UTC),
                        "search_query_page_evidence": [
                            row
                            for row in payload.search_query_page_evidence
                            if str(row.page_url) in audited_urls
                        ],
                    }
                    if name == "keywords"
                    else {}
                )
                results[name] = await handler(
                    contract(crawl_evidence=evidence, **options), request
                )
            except ValidationError:
                failures.append(
                    ModuleFailure(
                        module=name,
                        status_code=422,
                        reason="Supplied evidence does not satisfy this module's input contract.",
                    )
                )
            except HTTPException as exc:
                # Authorization failures terminate the workflow, including a
                # property revoked between module calls.
                if exc.status_code in (401, 403):
                    raise
                failures.append(
                    ModuleFailure(
                        module=name,
                        status_code=exc.status_code,
                        reason="Module unavailable; retry its individual audit endpoint.",
                    )
                )
        from sga.answer_readiness import assess_answer_readiness
        from sga.site_profile import detect_site

        result = AuditWorkflowResponse(
            site_profile=detect_site(evidence.pages),
            answer_readiness=assess_answer_readiness(evidence),
            search_query_page_evidence=payload.search_query_page_evidence,
            status="failed" if not results else "partial" if failures else "completed",
            pages_collected=len(evidence.pages),
            crawl_failures=len(evidence.failures),
            coverage={
                "robots_attempts": [
                    item.model_dump(mode="json") for item in evidence.robots_attempts
                ],
                "page_attempts": [
                    item.model_dump(mode="json") for item in evidence.page_attempts
                ],
                "crawl_failures": [
                    item.model_dump(mode="json") for item in evidence.failures
                ],
            },
            failures=failures,
            **results,
        )
        if "keywords" in results and evidence.pages and not getattr(request.state, "defer_strategy", False):
            from sga.keyword_audit.strategy import attach_strategy

            await attach_strategy(result, payload, request)
        return result
    finally:
        slot.release()


async def dashboard_audit(payload, request):
    automatic = (
        isinstance(payload, AuditWorkflowRequest) and payload.automatic_specialists
    )
    base_payload = (
        payload.model_copy(update={"automatic_specialists": False})
        if automatic
        else payload
    )
    if (
        automatic
        and base_payload.crawl_request
        and base_payload.crawl_request.full_site
    ):
        base_payload = base_payload.model_copy(
            update={
                "crawl_request": base_payload.crawl_request.model_copy(
                    update={"fresh": True}
                )
            }
        )
    request.state.defer_strategy = True
    try:
        result = await _dashboard_base_audit(base_payload, request)
    finally:
        request.state.defer_strategy = False
    if automatic:
        from sga.automatic_audit import enrich_automatic

        result = await enrich_automatic(
            result,
            payload,
            request,
            performance_evidence_audit,
            keyword_research_v23,
            competitor_intelligence_audit,
            external_backlink_seo_audit,
        )
    if isinstance(payload, AuditWorkflowRequest) and "keywords" in payload.modules and result.pages_collected:
        from sga.keyword_audit.strategy import attach_strategy

        await attach_strategy(result, payload, request)
    return result


async def _dashboard_base_audit(payload, request):
    if not isinstance(payload, SpecialistRunRequest):
        if payload.crawl_request and payload.crawl_request.full_site:
            from sga.site_audit import audit_site

            return await audit_site(payload, request, crawl_website, unified_seo_audit)
        return await unified_seo_audit(payload, request)
    await require_property_assignment(request, submission_urls(payload))
    handlers = {
        "competitors": competitor_intelligence_audit,
        "backlinks": external_backlink_seo_audit,
        "performance": performance_evidence_audit,
        "research": keyword_research_v23,
    }
    result = await handlers[payload.module](payload.contract(), request)
    return AuditWorkflowResponse(
        status="completed",
        source_run_id=payload._source_run_id,
        pages_collected=len(payload.contract().request.authorized_target_pages)
        if payload.module == "research"
        else 0,
        crawl_failures=0,
        **{payload.module: result},
        limitations=[
            *([payload._coverage_note] if payload._coverage_note else []),
            "This specialist report uses supplied evidence only; no live measurements or discovery were performed.",
            "Missing evidence is not proof of absence. Review module coverage and unavailable checks.",
            "No Claude inference is used by dashboard audits.",
        ],
    )


@router.post(
    "/api/v1/seo/keyword-research/v2.3",
    response_model=KeywordResearchV23Response,
    tags=["keyword and semantic SEO"],
    summary="Analyze supplied M5-M7 evidence in an isolated worker",
    description=(
        "Runs offline M10.3 analysis in a resource-limited Linux systemd worker. "
        "Caller-supplied M5/M6/M7 responses are structurally and cross-reference "
        "validated, but their provenance is not independently authenticated by "
        "this API."
    ),
)
async def keyword_research_v23(
    payload: KeywordResearchV23RequestEnvelope,
    request: Request,
) -> KeywordResearchV23Response:
    await require_property_assignment(
        request,
        [
            payload.request.canonical_property_url,
            *payload.request.authorized_target_pages,
        ],
    )
    supervisor: IsolatedKeywordResearchSupervisor = (
        request.app.state.keyword_research_v23_supervisor
    )
    try:
        validate_keyword_research_v2_source_references(
            payload.request,
            m5=payload.m5,
            m6=payload.m6,
            m7=payload.m7,
            m7_request=payload.m7_request,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Upstream audit references are inconsistent with supplied audit data",
        ) from exc

    try:
        return await run_in_threadpool(
            supervisor.analyze,
            payload.request,
            m5=payload.m5,
            m6=payload.m6,
            m7=payload.m7,
            m7_request=payload.m7_request,
        )
    except KeywordResearchWorkerError as exc:
        code = exc.details.code
        logger.warning(
            "keyword_research_worker_failed",
            extra={"worker_error_code": code},
        )
        if code in {"unsupported_platform", "resource_enforcement_unavailable"}:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Isolated keyword analysis is unavailable",
            ) from exc
        if code == "worker_timeout":
            raise HTTPException(
                status_code=status.HTTP_504_GATEWAY_TIMEOUT,
                detail="Isolated keyword analysis timed out",
            ) from exc
        if code in {"oversized_input", "oversized_output", "resource_limit_exceeded"}:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail="Keyword analysis exceeds a resource limit; reduce registered candidates or evidence",
            ) from exc
        if code == "concurrent_job":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An isolated keyword analysis job is already running",
            ) from exc
        if code == "worker_cancelled":
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Isolated keyword analysis was cancelled",
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Isolated keyword analysis failed",
        ) from exc


def _require_local_crawler_caller(request: Request) -> None:
    peer = request.client.host if request.client is not None else None
    forwarded_headers = ("forwarded", "x-forwarded-for", "x-real-ip")
    try:
        is_loopback = (
            peer is not None
            and ipaddress.ip_address(peer).is_loopback
            and not any(header in request.headers for header in forwarded_headers)
        )
    except ValueError:
        is_loopback = False
    if not is_loopback:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Website crawling is restricted to local callers",
        )


def create_app(
    settings: Settings | None = None,
    claude_client: ClaudeJsonClient | None = None,
) -> FastAPI:
    configure_logging()
    configured_settings = settings or get_settings()
    database = Database(configured_settings)
    budget_coordinator = BudgetCoordinator(
        configured_settings.claude_audit_cost_limit_usd,
        configured_settings.claude_request_cost_limit_usd,
    )
    client = claude_client or AnthropicClaudeClient(
        configured_settings,
        budget_coordinator=budget_coordinator,
    )
    seo_agent = SeoAgent(
        settings=configured_settings,
        client=client,
        inference_slot=BoundedSemaphore(value=1),
        budget_coordinator=budget_coordinator,
    )
    main_agent = MainAgent(seo_agent, configured_settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            with single_worker_operation(configured_settings):
                app.state.history_ready = False
                if database.configured:
                    try:
                        await recover_interrupted(database)
                        app.state.history_ready = True
                    except (DatabaseConfigurationError, DatabaseOperationError):
                        logger.warning(
                            "audit_history_unavailable",
                            extra={"event": "audit_history_unavailable"},
                        )
                try:
                    yield
                finally:
                    tasks = list(app.state.audit_tasks)
                    for task in tasks:
                        task.cancel()
                    if tasks:
                        await asyncio.gather(*tasks, return_exceptions=True)
        finally:
            await database.dispose()

    app = FastAPI(
        title="Guava Trees Agentic SEO System",
        version="0.1.0",
        description=(
            "Read-only SEO analysis of supplied evidence, with an opt-in, "
            "local-only crawler restricted to authorized Guava Trees hosts. "
            "This service never modifies websites."
        ),
        lifespan=lifespan,
    )
    app.state.settings = configured_settings
    app.state.database = database
    app.state.history_ready = False
    app.state.audit_tasks = set()
    app.state.durable_run_slot = BoundedSemaphore(value=1)
    app.state.run_workflow = dashboard_audit

    async def history_database_error(_request, _exc):
        return JSONResponse(
            status_code=503,
            content={"detail": "Database temporarily unavailable"},
            headers={"Cache-Control": "no-store"},
        )

    app.add_exception_handler(DatabaseConfigurationError, history_database_error)
    app.add_exception_handler(DatabaseOperationError, history_database_error)
    app.add_middleware(
        LinkAuditBodyLimitMiddleware,
        max_bytes=10_000_000,
        path="/api/v1/audit-runs",
        label="Durable audit",
    )
    password_hash_slots = BoundedSemaphore(
        value=configured_settings.auth_hash_concurrency
    )
    app.state.auth_service = AuthService(
        database, configured_settings, password_hash_slots
    )
    app.state.claude_client = client
    app.state.main_agent = main_agent
    app.state.website_crawler = WebsiteCrawler(configured_settings)
    app.state.technical_audit_engine = TechnicalAuditEngine()
    app.state.technical_audit_slot = BoundedSemaphore(value=1)
    app.state.audit_workflow_slot = BoundedSemaphore(value=1)
    app.add_middleware(
        LinkAuditBodyLimitMiddleware,
        max_bytes=10_000_000,
        path="/api/v1/seo/audit",
        label="SEO workflow",
    )
    app.state.performance_audit_slot = BoundedSemaphore(value=1)
    app.state.structured_data_engine = StructuredDataEngine()
    app.state.structured_data_audit_slot = BoundedSemaphore(value=1)
    app.state.onpage_content_engine = OnPageContentEngine()
    app.state.onpage_audit_slot = BoundedSemaphore(value=1)
    app.state.advanced_content_audit_slot = BoundedSemaphore(value=1)
    app.state.competitor_intelligence_engine = CompetitorIntelligenceEngine()
    app.state.competitor_audit_slot = BoundedSemaphore(value=1)
    app.state.link_intelligence_engine = LinkIntelligenceEngine()
    app.state.link_audit_slot = BoundedSemaphore(value=1)
    app.add_middleware(LinkAuditBodyLimitMiddleware, max_bytes=10_000_000)
    app.add_middleware(
        LinkAuditBodyLimitMiddleware,
        max_bytes=10_000_000,
        path="/api/v1/seo/structured-data-audit",
        label="Structured-data-audit",
    )
    app.add_middleware(
        LinkAuditBodyLimitMiddleware,
        max_bytes=10_000_000,
        path="/api/v1/seo/performance-evidence-audit",
        label="Performance-evidence-audit",
    )
    app.state.backlink_intelligence_engine = BacklinkIntelligenceEngine(
        frozenset(configured_settings.backlink_approved_destination_hosts)
    )
    app.state.backlink_audit_slot = BoundedSemaphore(value=1)
    app.add_middleware(
        LinkAuditBodyLimitMiddleware,
        max_bytes=10_000_000,
        path="/api/v1/seo/backlink-audit",
        label="Backlink-audit",
    )
    app.state.keyword_intelligence_engine = KeywordIntelligenceEngine(
        client=client,
        settings=configured_settings,
        inference_slot=seo_agent.inference_slot,
        budget_coordinator=budget_coordinator,
    )
    app.state.keyword_audit_slot = BoundedSemaphore(value=1)
    app.state.keyword_research_v23_supervisor = IsolatedKeywordResearchSupervisor(
        lima_instance=configured_settings.keyword_worker_lima_instance,
        lima_executable=configured_settings.keyword_worker_lima_executable,
        lima_python=configured_settings.keyword_worker_lima_python,
    )
    app.add_middleware(
        LinkAuditBodyLimitMiddleware,
        max_bytes=10_000_000,
        path="/api/v1/seo/keyword-audit",
        label="Keyword-audit",
    )
    app.add_middleware(
        LinkAuditBodyLimitMiddleware,
        max_bytes=10_000_000,
        path="/api/v1/seo/keyword-research/v2.3",
        label="Keyword-research-v2.3",
    )
    app.add_middleware(
        LinkAuditBodyLimitMiddleware,
        max_bytes=65_536,
        label="Authentication",
        methods=("POST",),
        path_prefix="/api/v1/auth/",
        limit_label="64 KB",
    )
    app.add_middleware(
        LinkAuditBodyLimitMiddleware,
        max_bytes=65_536,
        label="Account administration",
        methods=("POST", "PATCH", "PUT"),
        path_prefix="/api/v1/admin/accounts",
        limit_label="64 KB",
    )
    app.include_router(public_router)
    app.include_router(auth_router)
    app.add_middleware(
        LinkAuditBodyLimitMiddleware,
        max_bytes=10_000_000,
        path="/api/v1/seo/advanced-content-audit",
        label="Advanced-content-audit",
    )
    app.add_middleware(
        LinkAuditBodyLimitMiddleware,
        max_bytes=10_000_000,
        path="/api/v1/seo/competitor-audit",
        label="Competitor-audit",
    )
    app.include_router(router)
    app.include_router(history_router)
    app.include_router(search_console_router)
    app.include_router(dashboard_router)
    app.add_middleware(AuthNoStoreMiddleware)
    return app
