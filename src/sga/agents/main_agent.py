import asyncio
import json
import logging
from typing import Literal

from langgraph.graph import END, START, StateGraph
from typing_extensions import TypedDict

from sga.agents.seo_agent import SeoAgent
from sga.config import Settings
from sga.llm.model_router import ModelRouter
from sga.llm.schemas import RouteRequest, RoutingDecision
from sga.schemas import SeoAnalysisRequest, SeoAnalysisResponse

logger = logging.getLogger(__name__)


class AgentState(TypedDict, total=False):
    request: SeoAnalysisRequest
    route: Literal["deterministic", "claude"]
    decision: RoutingDecision
    result: SeoAnalysisResponse


class MainAgent:
    def __init__(self, seo_agent: SeoAgent, settings: Settings) -> None:
        self.seo_agent = seo_agent
        self.router = ModelRouter(settings)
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
        try:
            state = await self.graph.ainvoke({"request": request})
            return state["result"]
        finally:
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

    def _route_request(self, state: AgentState) -> AgentState:
        request = state.get("request")
        if request is None:
            raise RuntimeError("Main Agent state is missing its SEO request")
        if request.http_status == 404 or (
            request.http_status is not None and request.http_status >= 500
        ):
            return {"route": "deterministic"}
        evidence_size = len(
            json.dumps(request.supplied_evidence(), ensure_ascii=True)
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
        if request is None or decision is None:
            raise RuntimeError("Claude route state is missing request or decision")
        return {
            "result": await self.seo_agent.analyze(
                request,
                decision,
            )
        }
