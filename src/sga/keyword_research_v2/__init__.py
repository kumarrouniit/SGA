"""Versioned evidence contracts for advanced keyword research."""

from sga.keyword_research_v2.adapter import (
    adapt_keyword_research_v2,
    validate_keyword_research_v2_response,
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
    "MarketScope",
    "RegisteredEvidenceReference",
    "adapt_keyword_research_v2",
    "validate_keyword_research_v2_response",
]
