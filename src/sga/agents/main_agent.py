import asyncio
import logging
from typing import Literal

from langgraph.graph import END, START, StateGraph
from typing_extensions import TypedDict

from sga.advanced_content.agent import AdvancedContentAgent
from sga.advanced_content.schemas import (
    AdvancedContentAuditRequest,
    AdvancedContentAuditResponse,
)
from sga.agents.seo_agent import SeoAgent, seo_analysis_prompt
from sga.config import Settings
from sga.crawler.schemas import CrawlResponse
from sga.llm.anthropic_client import estimate_request_input_tokens
from sga.llm.budget import AuditBudget
from sga.llm.model_router import ModelRouter
from sga.llm.schemas import RouteRequest, RoutingDecision
from sga.llm.structured_schema import anthropic_schema_for
from sga.schemas import SeoAnalysis, SeoAnalysisRequest, SeoAnalysisResponse

logger = logging.getLogger(__name__)


class AgentState(TypedDict, total=False):
    request: SeoAnalysisRequest
    route: Literal["deterministic", "claude"]
    decision: RoutingDecision
    budget: AuditBudget
    result: SeoAnalysisResponse


class MainAgent:
    def __init__(self, seo_agent: SeoAgent, settings: Settings) -> None:
        self.seo_agent = seo_agent
        self.router = ModelRouter(settings)
        self.advanced_content_agent = AdvancedContentAgent(
            settings=settings,
            client=seo_agent.client,
            inference_slot=seo_agent.inference_slot,
            budget_coordinator=seo_agent.budget_coordinator,
        )
        graph = StateGraph(AgentState)
        graph.add_node("route_request", self._route_request)
        graph.add_node("deterministic_analysis", self._run_deterministic)
        graph.add_node("claude_analysis", self._run_claude)
        graph.add_edge(START, "route_request")
        graph.add_conditional_edges(
            "route_request",
            lambda state: state["route"],
            {
                "deterministic": "deterministic_analysis",
                "claude": "claude_analysis",
            },
        )
        graph.add_edge("deterministic_analysis", END)
        graph.add_edge("claude_analysis", END)
        self.graph = graph.compile()

    def analyze(self, request: SeoAnalysisRequest) -> SeoAnalysisResponse:
        return asyncio.run(self.analyze_async(request))

    async def analyze_async(self, request: SeoAnalysisRequest) -> SeoAnalysisResponse:
        import time

        started = time.perf_counter()
        budget = self.seo_agent.budget_coordinator.begin_audit()
        try:
            state = await self.graph.ainvoke({"request": request, "budget": budget})
            return state["result"]
        finally:
            budget.close()
            logger.info(
                "langgraph_execution_completed",
                extra={
                    "event": "langgraph_execution_completed",
                    "langgraph_duration_ms": round(
                        (time.perf_counter() - started) * 1000,
                        2,
                    ),
                },
            )

    async def analyze_advanced_content_async(
        self,
        crawl: CrawlResponse,
        request: AdvancedContentAuditRequest,
    ) -> AdvancedContentAuditResponse:
        return await self.advanced_content_agent.analyze(crawl, request)

    def _route_request(self, state: AgentState) -> AgentState:
        request = state.get("request")
        budget = state.get("budget")
        if request is None or budget is None:
            raise RuntimeError("Main Agent state is missing its SEO request")
        if request.http_status == 404 or (
            request.http_status is not None and request.http_status >= 500
        ):
            return {"route": "deterministic"}
        system, user = seo_analysis_prompt(request)
        evidence_size = len(user)
        input_token_bound = estimate_request_input_tokens(
            system,
            user,
            anthropic_schema_for(SeoAnalysis),
        )
        complex_content = evidence_size > 8_000 or len(request.headings or []) > 12
        category = (
            "content_evaluation"
            if request.body_text or request.headings
            else "simple_classification"
        )
        quality = "high" if complex_content else "normal"
        decision = self.router.route(
            RouteRequest(
                task_category=category,
                evidence_chars=evidence_size,
                quality=quality,
                latency="standard",
                token_budget=self.router.settings.claude_max_output_tokens,
                request_cost_limit_usd=self.router.settings.claude_request_cost_limit_usd,
                estimated_input_tokens=input_token_bound,
                remaining_audit_budget_usd=budget.remaining_usd,
            )
        )
        logger.info(
            "claude_route_selected",
            extra={
                "event": "claude_route_selected",
                "task_category": decision.task_category,
                "model": decision.model_id,
                "effort": decision.effort,
                "estimated_cost_usd": decision.estimated_cost_usd,
                "route_explanation": decision.explanation,
            },
        )
        return {"route": "claude", "decision": decision}

    async def _run_deterministic(self, state: AgentState) -> AgentState:
        request = state.get("request")
        if request is None:
            raise RuntimeError("Main Agent state is missing its SEO request")
        return {
            "result": await self.seo_agent.analyze(request),
        }

    async def _run_claude(self, state: AgentState) -> AgentState:
        request = state.get("request")
        decision = state.get("decision")
        budget = state.get("budget")
        if request is None or decision is None or budget is None:
            raise RuntimeError("Claude route state is missing request or decision")
        return {
            "result": await self.seo_agent.analyze(
                request,
                decision,
                budget,
            )
        }
