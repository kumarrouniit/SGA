"""Reviewed, pure local functions. Only offline.py may invoke them for a ledger operation."""

import json
import re
from dataclasses import asdict
from hashlib import sha256
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field

from sga.backlink_audit.engine import BacklinkIntelligenceEngine
from sga.backlink_audit.schemas import BacklinkAuditRequest, BacklinkAuditResponse
from sga.competitor_intelligence.engine import CompetitorIntelligenceEngine
from sga.competitor_intelligence.schemas import (
    CompetitorAuditRequest,
    CompetitorAuditResponse,
)
from sga.crawler.schemas import CrawlResponse
from sga.keyword_audit.decisions import evaluate, repeated_copy
from sga.keyword_audit.engine import KeywordIntelligenceEngine
from sga.keyword_audit.intelligence import analyze_serp
from sga.keyword_audit.intent import interpret
from sga.keyword_audit.onpage import audit_pages
from sga.keyword_audit.purpose import profile
from sga.keyword_audit.schemas import KeywordAuditRequest, KeywordAuditResponse
from sga.keyword_audit.validation import check_claim
from sga.link_audit.engine import LinkIntelligenceEngine
from sga.link_audit.schemas import LinkAuditRequest, LinkAuditResponse
from sga.onpage_audit.engine import OnPageContentEngine
from sga.onpage_audit.schemas import OnPageAuditRequest, OnPageAuditResponse
from sga.performance.engine import PerformanceEvidenceEngine
from sga.performance.schemas import PerformanceAuditRequest, PerformanceAuditResponse
from sga.report_summary import summarize
from sga.structured_data.engine import StructuredDataEngine
from sga.structured_data.schemas import StructuredDataAuditResponse
from sga.technical_audit.engine import TechnicalAuditEngine
from sga.technical_audit.schemas import TechnicalAuditResponse

from . import contracts as c


def encoded(value):
    return json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
        ensure_ascii=False,
    )


def digest(value):
    return sha256(encoded(value).encode()).hexdigest()


def host(url):
    u = urlsplit(str(url))
    c.require(
        u.scheme in ("https", "http")
        and u.hostname
        and not u.username
        and not u.password,
        "invalid URL",
    )
    return u.hostname


class SearchRow(c.Value):
    url: c.Text
    position: c.Positive
    title: c.Text
    description: str = Field(default="", max_length=1024)


class Search(c.Value):
    query: c.Text
    market: c.Code
    language: c.Code
    device: Literal["desktop", "mobile", "tablet"]
    observed: c.Instant
    features: tuple[c.Code, ...] = ()
    results: tuple[SearchRow, ...] = Field(min_length=1, max_length=50)


class Claim(c.Value):
    text: c.Text
    excerpt: str = Field(max_length=4096)
    url: c.Text


class Dataset(c.Value):
    """Payload only. Source class and digest are assigned by trusted composition."""

    baseline: TechnicalAuditResponse | None = None
    crawl: CrawlResponse | None = None
    query: c.Text | None = None
    entities: tuple[c.Text, ...] = ()
    target: c.Text | None = None
    claim: Claim | None = None
    search: Search | None = None
    competitors: CompetitorAuditRequest | None = None
    performance: PerformanceAuditRequest | None = None
    backlinks: BacklinkAuditRequest | None = None
    restrictions: tuple[c.Text, ...] = ()

    def validate_for(self, name, scope, at):
        c.require(name in BINDINGS, "unbound")
        urls = []
        if self.crawl:
            urls.append(self.crawl.requested_url)
            c.require(0 < len(self.crawl.pages) <= 10, "page budget")
            for page in self.crawl.pages:
                urls.extend([page.final_url, page.requested_url or page.final_url])
                c.require(page.fetched_at <= at, "future page")
            c.require(self.crawl.completed_at <= at, "future crawl")
        if self.target:
            urls.append(self.target)
        if self.search:
            s = self.search
            c.require(
                s.observed <= at
                and all(
                    not a or a == b
                    for a, b in [
                        (scope.market, s.market),
                        (scope.language, s.language),
                        (scope.device, s.device),
                    ]
                ),
                "market",
            )
            c.require(
                len({x.position for x in s.results}) == len(s.results),
                "conflicting position",
            )
            for x in s.results:
                host(x.url)
        if self.claim:
            urls.append(self.claim.url)
        if self.competitors:
            q = self.competitors
            c.require(
                not q.use_claude_semantics
                and q.audited_at <= at
                and q.guava_crawl_evidence == self.crawl,
                "competitor binding",
            )
            urls.extend(q.guava_service_page_urls)
        if self.performance:
            p = self.performance
            c.require(
                not p.write_reports and p.evidence_sources, "measurements required"
            )
            urls.append(p.requested_url)
            for source in p.evidence_sources:
                urls.extend(
                    [source.requested_url, source.audited_url or source.requested_url]
                )
                c.require(
                    source.captured_at <= at
                    and (not scope.device or source.device_strategy == scope.device),
                    "measurement scope",
                )
        if self.backlinks:
            b = self.backlinks
            c.require(
                b.audited_at <= at
                and b.observations is not None
                and not b.previous_snapshot
                and not b.current_snapshot,
                "observation list required",
            )
            urls.extend(row.destination_url for row in b.observations)
        c.require(all(host(u) in scope.hosts for u in urls), "foreign target")
        for field in REQUIRED[name]:
            c.require(getattr(self, field) is not None, "missing " + field)
        if name in ("purpose", "alignment"):
            c.require(
                self.page().primary_content is not None, "missing primary content"
            )

    def page(self):
        pages = [
            x
            for x in self.crawl.pages
            if not self.target or str(x.final_url) == self.target
        ]
        c.require(len(pages) == 1, "ambiguous target")
        return pages[0]


def _decisions(d):
    records = []
    if d.query:
        records = [
            {
                "query": d.query,
                "url": str(d.page().final_url),
                "id": "K1",
                "entities": list(d.entities),
            }
        ]
    return (
        evaluate(
            d.crawl,
            {"records": records, "onpage": audit_pages(d.crawl.pages, [], {})},
            {},
        )
        or {}
    )


def _serp(d, parents):
    group = d.search.model_dump(mode="json")
    analyze_serp(group, [])
    comparison = parents.get("competitors", {})
    group["business_qualifications"] = comparison.get("qualifications", [])
    group["candidate_gaps"] = comparison.get("gaps", [])
    group["result_domains"] = [host(x.url) for x in d.search.results]
    return group


def _align(d, parents):
    if "intent" in parents:
        c.require(
            parents["intent"] == json.loads(encoded(asdict(interpret(d.query)))),
            "query changed",
        )
    if "purpose" in parents:
        c.require(
            parents["purpose"] == json.loads(encoded(_purpose(d, {}))), "page changed"
        )
    result = _decisions(d)
    c.require(len(result.get("alignment", [])) == 1, "unassessed mapping")
    return result["alignment"][0]


def _purpose(d, parents):
    page = d.page()
    item = profile(page, d.crawl.pages.index(page), repeated_copy(d.crawl.pages))
    if "intent" in parents:
        c.require(
            parents["intent"] == json.loads(encoded(asdict(interpret(d.query)))),
            "intent conflict",
        )
    return item


def _summary(d, parents):
    report = {k: v for k, v in parents.items() if k in NATIVE}
    report["pages_collected"] = len(d.crawl.pages) if d.crawl else 0
    report["status"] = "offline sample"
    report["limitations"] = [
        "Supplied observations only. No live verification or causal inference."
    ]
    return summarize(report)


def _recommend(d, parents):
    review = _decisions(d)
    if "alignment" in parents:
        c.require(
            review.get("alignment")
            and json.loads(encoded(review["alignment"][0])) == parents["alignment"],
            "mapping conflict",
        )
    summary = _summary(d, parents)
    return {
        "register": review,
        "groups": summary["actions"],
        "constraints": list(d.restrictions),
        "implementation_permitted": False,
        "verification": "Independent check required",
        "source_modules": sorted(parents),
    }


def _report(d, parents):
    c.require(bool(parents), "report requires validated outputs")
    return {
        "summary": _summary(d, parents),
        "analyses": parents,
        "verified_outcomes": [],
        "limitations": [
            "Offline fixture only",
            "Historical observations are not current rankings",
            "Owner review required",
        ],
    }


NATIVE = {
    "technical": TechnicalAuditResponse,
    "onpage": OnPageAuditResponse,
    "keywords": KeywordAuditResponse,
    "links": LinkAuditResponse,
    "competitors": CompetitorAuditResponse,
    "backlinks": BacklinkAuditResponse,
    "performance": PerformanceAuditResponse,
    "structured": StructuredDataAuditResponse,
}

# The release registry still resolves versions, permissions and resource minima.
BINDINGS = {
    "technical": lambda d, p: TechnicalAuditEngine().analyze(d.crawl),
    "onpage": lambda d, p: OnPageContentEngine().analyze(
        d.crawl, OnPageAuditRequest(crawl_evidence=d.crawl)
    ),
    "keywords": lambda d, p: KeywordIntelligenceEngine().analyze(
        d.crawl,
        KeywordAuditRequest(crawl_evidence=d.crawl, audited_at=d.crawl.completed_at),
    ),
    "links": lambda d, p: LinkIntelligenceEngine().analyze(
        d.crawl, LinkAuditRequest(crawl_evidence=d.crawl)
    ),
    "backlinks": lambda d, p: BacklinkIntelligenceEngine().analyze(d.backlinks),
    "competitors": lambda d, p: CompetitorIntelligenceEngine().analyze(d.competitors),
    "performance": lambda d, p: PerformanceEvidenceEngine().analyze(d.performance),
    "structured": lambda d, p: StructuredDataEngine(
        current_date=d.crawl.completed_at.date()
    ).analyze(d.crawl),
    "intent": lambda d, p: asdict(interpret(d.query)),
    "purpose": _purpose,
    "alignment": _align,
    "serp": _serp,
    "recommend": _recommend,
    "report": _report,
    "claims": lambda d, p: check_claim(
        d.claim.text,
        [
            {
                "ref": "R1",
                "url": d.claim.url,
                "excerpt": d.claim.excerpt,
                "timestamp": d.crawl.completed_at.date().isoformat(),
                "type": "public main copy",
            }
        ],
        "result observation",
        d.claim.url,
    ),
}
REQUIRED = {k: ("crawl",) for k in BINDINGS}
REQUIRED.update(
    intent=("query",),
    alignment=("crawl", "query"),
    serp=("search",),
    claims=("claim", "crawl"),
    backlinks=("backlinks",),
    performance=("performance",),
    competitors=("crawl", "competitors"),
)
SHAPES = {
    "intent": {
        "primary": str,
        "secondary": list,
        "confidence": str,
        "evidence": list,
        "modifiers": list,
    },
    "purpose": {"intent": str, "reason": str, "confidence": str},
    "alignment": {"classification": str, "reason": str},
    "claims": {"validation": str, "actionable": bool},
    "serp": {"results": list, "context_intent": str, "domain_votes": dict},
    "recommend": {"register": dict, "groups": list, "implementation_permitted": bool},
    "report": {"summary": dict, "analyses": dict, "verified_outcomes": list},
}


SHAPES["purpose"].update(
    secondary=list,
    types=list,
    business=str,
    conversion=str,
    journey=str,
    cta=list,
    basis=list,
    scores=dict,
)
SHAPES["intent"].update(rationale=str)
SHAPES["alignment"].update(
    query_task=str,
    primary=str,
    fit=dict,
    secondary=list,
    market_refs=list,
    evidence=list,
    query=str,
    id=str,
    url=str,
)
SHAPES["claims"].update(
    text=str, kind=str, evidence_status=str, reason=str, confidence=str, sources=list
)
SHAPES["serp"].update(
    query=str,
    market=str,
    language=str,
    device=str,
    observed=str,
    features=list,
    feature_cues=list,
    business_qualifications=list,
    candidate_gaps=list,
    result_domains=list,
)
SHAPES["recommend"].update(constraints=list, verification=str, source_modules=list)
SHAPES["report"].update(limitations=list)
EXTRA = {
    "intent": {"abstention"},
    "alignment": {
        "diagnostic",
        "observed_url",
        "gsc_indices",
        "metrics",
        "matched",
        "unmatched",
        "transliteration_hints",
        "cta_overlap",
        "entity_matches",
        "market_evidence",
    },
}


def validate_output(name, value):
    c.require(
        type(value) is dict and len(encoded(value).encode()) <= 524288,
        "invalid output size",
    )
    if name in NATIVE:
        NATIVE[name].model_validate_json(encoded(value))
    else:
        c.require(
            all(type(value.get(k)) is t for k, t in SHAPES[name].items()),
            "invalid output",
        )
        c.require(
            set(value) <= SHAPES[name].keys() | EXTRA.get(name, set()),
            "unrecognized output field",
        )
        if name == "claims":
            c.require(not value["actionable"], "unverified claim")
        if name == "alignment":
            c.require(
                value["fit"].get("completion_verified") is False, "unverified outcome"
            )
        if name == "report":
            c.require(bool(value["analyses"]), "empty report")
            for key, child in value["analyses"].items():
                c.require(key in BINDINGS and key != "report", "invalid parent")
                validate_output(key, child)
        c.require(
            not value.get("implementation_permitted")
            and not value.get("verified_outcomes"),
            "unsupported conclusion",
        )
    return value


def analyze(name, data, parents):
    """Internal analytical kernel with no authority, registration or external effects."""
    value = BINDINGS[name](data, parents)
    if name in NATIVE:
        value = value.model_dump(mode="json", exclude_computed_fields=True)
    return validate_output(name, json.loads(encoded(value)))


def decode(payload):
    c.require(type(payload) is bytes and 0 < len(payload) <= 1048576, "payload size")
    c.require(
        not re.search(
            rb"(?i)(?:bearer\s+\S+|(?:api[_-]?key|password|secret)\s*[:=]\s*\S+|file://|\.\./|/Users/)",
            payload,
        ),
        "sensitive or path payload",
    )
    return Dataset.model_validate_json(payload)
