"""Reviewed analytical recipes. The first key maps to ObjectiveKind, not query intent."""

from dataclasses import dataclass

from .contracts import ObjectiveKind, Predicate


@dataclass(frozen=True)
class Recipe:
    kind: ObjectiveKind
    pattern: str
    tools: tuple[str, ...]
    success: Predicate
    extra: tuple[str, ...] = ()
    note: str = "Assess supplied observations only."


RULEBOOK = {
    "audit": Recipe(
        "audit",
        r"(?:website|site|full|complete|comprehensive|overall|end.to.end|general) (?:website |site )?(?:seo )?(?:audit|check|review|assessment)|seo audit|audit (?:my |our |the )?(?:website|site)",
        (
            "technical",
            "onpage",
            "structured",
            "links",
            "keywords",
            "performance",
            "recommend",
        ),
        "coverage",
        ("findings",),
    ),
    "technical": Recipe(
        "technical",
        r"technical seo|canonical\w*|indexability|indexing|robots\.txt|sitemaps?|crawl errors?|broken redirects?",
        ("technical",),
        "diagnosis",
    ),
    "onpage": Recipe(
        "content",
        r"on[ -]?page|title tags?|page titles?|meta descriptions?|headings?|missing titles?",
        ("onpage",),
        "review",
    ),
    "traffic": Recipe(
        "traffic_decline",
        r"(?:traffic|organic clicks|search visits|organic visits).{0,28}(?:drop|declin|down|fall|lost|decreas|gir|kam|slip)\w*|(?:loss|drop|declin\w*|fall) (?:in |of )?(?:organic )?(?:traffic|clicks)",
        ("technical", "onpage", "performance"),
        "comparison",
        ("history",),
        "Compare query and page cohorts. Consider technical, performance and competitor hypotheses without assigning causality.",
    ),
    "ranking": Recipe(
        "ranking_decline",
        r"(?:rankings?|positions?).{0,24}(?:drop|declin|loss|down|fall|lost|decreas|gir|slip)\w*|(?:lost|declining|falling) rankings?",
        ("serp", "competitors"),
        "comparison",
        ("history",),
        "Compare comparable snapshots only.",
    ),
    "research": Recipe(
        "research",
        r"keyword (?:research|opportunit\w*|clusters?|ideas?)|keywords? (?:dhund\w*|research)|research search terms|find keywords?",
        ("keywords",),
        "review",
    ),
    "intent": Recipe(
        "intent",
        r"(?:search |query )?intent|what (?:does|do) (?:a )?searchers? want",
        ("intent",),
        "classification",
    ),
    "mapping": Recipe(
        "map_query",
        r"map(?:ping)? (?:a |the )?keywords?|keywords?.{0,70}\bmap(?:ping)?\b|keyword.to.page|match (?:the )?keyword|landing page.{0,18}(?:fits?|match(?:es)?)|intent mismatch|(?:se|ko) map karo",
        ("intent", "purpose", "alignment"),
        "classification",
        note="Topic-only evidence permits abstention. No inferred completion or forced strong alignment.",
    ),
    "content": Recipe(
        "content",
        r"content (?:gap\w*|opportunit\w*|strategy|ideas?|assessment)|missing topics?|topics?.{0,30}missing",
        ("keywords", "onpage"),
        "review",
    ),
    "competitor": Recipe(
        "competitors",
        r"competitors?|rivals?|competing sites",
        ("competitors",),
        "comparison",
    ),
    "serp": Recipe(
        "competitors",
        r"serps?|organic results|search results|results page",
        ("serp",),
        "review",
    ),
    "internal": Recipe(
        "links", r"internal link\w*|orphan pages?", ("links",), "coverage"
    ),
    "backlink": Recipe(
        "links",
        r"backlinks?|inbound links?|referring domains?|external links?",
        ("backlinks",),
        "coverage",
    ),
    "performance": Recipe(
        "performance",
        r"(?:site|website|page|loading|web) performance|page ?speed|core web vitals|slow load\w*|how fast|load time",
        ("performance",),
        "review",
    ),
    "structured": Recipe(
        "technical",
        r"structured data|schema(?: markup)?|json[ -]?ld|rich results?(?: markup)?",
        ("structured",),
        "review",
    ),
    "recommend": Recipe(
        "business",
        r"recommend(?:ations?|ed)?|prioriti[sz]e fixes|seo suggestions|what.{0,15}fix first|service area restrictions?|contradictory availability",
        ("recommend",),
        "review",
        ("findings",),
        "Review all nine outcomes including restrictions and no action. Readiness grants no authority.",
    ),
    "claims": Recipe(
        "evidence",
        r"claims?|fact[ -]?check|assertion|validate evidence",
        ("claims",),
        "evidence",
    ),
    "report": Recipe(
        "report", r"reports?|(?:audit|executive|seo) summary", ("report",), "report"
    ),
    "verify": Recipe(
        "recheck",
        r"verify implementation|recheck|fixes verify|verify (?:the )?(?:fix\w*|changes)|validate implemented|confirm.{0,20}intervention",
        ("technical",),
        "verified",
        ("prior_checks", "intervention", "post_capture"),
        "Only assess technical evidence. A fresh capture cannot establish business impact.",
    ),
    "conversion": Recipe(
        "conversions",
        r"conversions?|funnel performance|revenue diagnos\w*",
        ("performance",),
        "review",
        ("events", "sessions"),
        "Performance subset only. No revenue or conversion attribution.",
    ),
    "ctr": Recipe(
        "ctr",
        r"ctr|click.through rate|impressions.{0,25}clicks low",
        ("onpage",),
        "comparison",
        ("history",),
    ),
    "cannibalization": Recipe(
        "cannibalization",
        r"cannibali[sz]ation|competing pages|pages competing|urls compete",
        ("keywords", "intent", "purpose", "alignment"),
        "classification",
        ("history",),
    ),
}
PROMPTS = {
    "objective": "Which SEO decision should the assessment inform?",
    "property": "Which independently assigned property is in scope?",
    "period": "Which dated observation interval should be assessed?",
    "comparison": "Which baseline interval should it be compared with?",
    "market": "Which geographic market should the analysis cover?",
    "keyword": "Which exact query or keyword do you mean?",
    "page": "Which landing page or candidate set should be assessed?",
    "business": "What is the intended business policy or goal?",
    "action": "Which conflicting constraint should apply?",
    "deliverable": "What report scope and format do you need?",
    "language": "Which language is in scope?",
    "scope": "Separate distinct target or market scopes before planning.",
}
