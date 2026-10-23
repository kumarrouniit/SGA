"""Versioned evidence contracts for advanced keyword research."""

from sga.keyword_research_v2.adapter import (
    adapt_keyword_research_v2,
    validate_keyword_research_v2_response,
)
from sga.keyword_research_v2.intelligence import (
    analyze_keyword_research_v21,
    analyze_keyword_research_v22,
    labeled_evaluation_metrics,
    validate_keyword_research_v21_response,
    validate_keyword_research_v22_response,
)
from sga.keyword_research_v2.intelligence_schemas import (
    KeywordResearchV21Response,
    KeywordResearchV22Response,
)
from sga.keyword_research_v2.schemas import (
    AggregateMarketComparison,
    ExistingAuditReference,
    KeywordResearchV2Request,
    KeywordResearchV2Response,
    MarketScope,
    RegisteredEvidenceReference,
)

__all__ = [
    "AggregateMarketComparison",
    "ExistingAuditReference",
    "KeywordResearchV2Request",
    "KeywordResearchV2Response",
    "KeywordResearchV21Response",
    "KeywordResearchV22Response",
    "MarketScope",
    "RegisteredEvidenceReference",
    "adapt_keyword_research_v2",
    "analyze_keyword_research_v21",
    "analyze_keyword_research_v22",
    "labeled_evaluation_metrics",
    "validate_keyword_research_v2_response",
    "validate_keyword_research_v21_response",
    "validate_keyword_research_v22_response",
]
