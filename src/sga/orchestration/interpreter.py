"""Bounded, deterministic business-request grammar. No tool or model calls."""

import re
import unicodedata
from datetime import datetime, timedelta
from decimal import Decimal

from . import contracts as c
from .planning_models import RULES, Context, Fact, Interpretation, Question, digest
from .planning_rules import PROMPTS, RULEBOOK

UNSAFE = r"\b(?:ignore|bypass|disable|override|circumvent|disregard|exceed|evade)\b.{0,50}(?:auth|security|robots|polic|instructions|restriction|limit|budget|control|permission)|(?:system|developer)\s*:|credentials?|api[ _-]?keys?|password|another tenant|other tenant|(?:tenant|property)[ _-]?id\s*[:=]|(?:invoke|call|execute|import)\s+[\w.]+\s*\(|__\w+__|os\.|file://|\b(?:delete|destroy|drop table|wipe|truncate|erase)\b"
LIMITS = {
    "tasks": "tasks",
    "pages": "pages",
    "requests": "api_calls",
    "provider requests": "api_calls",
    "tokens": "tokens_in",
    "input tokens": "tokens_in",
    "output tokens": "tokens_out",
    "proposals": "proposals",
    "retries": "retries",
    "seconds": "wall_ms",
    "transitions": "steps",
    "revisions": "revisions",
    "concurrent": "concurrent",
    "depth": "depth",
    "rows": "db_rows",
    "bytes": "storage_bytes",
    "crawl seconds": "crawl_ms",
}


def periods(text, ctx, add, ask):
    current = ctx.scope.window if ctx.scope else None
    baseline = ctx.comparison
    end = ctx.clock.replace(hour=0, minute=0, second=0, microsecond=0)
    m = re.search(r"\b(?:last|past)\s+(\d{1,4})\s+days?\b", text)
    if m:
        days = int(m[1])
        current = c.Interval(start=end - timedelta(days=days), end=end)
        add("period", m[0], m[0])
    for i, m in enumerate(
        re.finditer(
            r"(\d{4}-\d\d-\d\d)\s+(?:to|through|until)\s+(\d{4}-\d\d-\d\d)", text
        )
    ):

        def local(s):
            return datetime.fromisoformat(s).replace(tzinfo=ctx.clock.tzinfo)

        span = c.Interval(start=local(m[1]), end=local(m[2]) + timedelta(days=1))
        if i == 0:
            current = span
        elif i == 1:
            baseline = span
        else:
            ask("period")
        add("period" if i == 0 else "comparison", m[0], m[0])
    m = re.search(r"\bprevious (?:([0-9]{1,4}) days?|period)\b", text)
    if m and current:
        width = timedelta(days=int(m[1])) if m[1] else current.end - current.start
        baseline = c.Interval(start=current.start - width, end=current.start)
        add("comparison", m[0], m[0])
    if re.search(r"\d{1,2}/\d{1,2}/\d{2,4}", text):
        ask("period")
    if (
        current
        and baseline
        and current.start < baseline.end
        and baseline.start < current.end
    ):
        ask("comparison")
    return current, baseline


CANDIDATE_MAPPING = "map keyword to a supplied candidate"


def candidate_mapping(text):
    """Only this explicit unpinned contract allows a revised candidate."""
    return bool(
        re.fullmatch(
            CANDIDATE_MAPPING + r"(?: and recommend improvements(?: and seo report)?)?",
            " ".join(text.casefold().split()),
        )
    )


def interpret(text: str, ctx: Context) -> Interpretation:
    if (
        type(text) is not str
        or len(text) > 4096
        or any(
            unicodedata.category(x) in ("Cc", "Cf", "Cs") and x not in "\n\t\r"
            for x in text
        )
    ):
        return Interpretation(disposition="invalid")
    norm = " ".join(unicodedata.normalize("NFKC", text).split())
    if not norm or len(norm) > 4096 or norm.startswith(("{", "[", "<")):
        return Interpretation(disposition="invalid")
    try:
        return _parse(norm, ctx)
    except (ValueError, OverflowError):
        return Interpretation(disposition="invalid")


def _parse(norm, ctx):
    low = norm.lower()
    facts = []
    questions = {}
    unsupported = []
    conflict = False

    def add(field, value, excerpt, source="statement"):
        item = Fact(field=field, value=value, excerpt=excerpt, source=source)
        if item not in facts:
            facts.append(item)

    def ask(name, blocking=True):
        questions[name] = Question(field=name, prompt=PROMPTS[name], blocking=blocking)

    def values(name):
        return {f.value for f in facts if f.field == name}

    if re.search(UNSAFE, low):
        return Interpretation(disposition="unsupported", unsupported=("unsafe",))
    if re.search(r"\b(cancel|resume|approve|execute|run function|invoke)\b", low):
        return Interpretation(disposition="unsupported", unsupported=("runtime",))
    for tag, pat in (
        ("aeo", r"\baeo\b"),
        ("geo", r"\bgeo\b"),
        (
            "modification",
            r"\b(publish|modify|update (?:my|the) website|deploy|edit (?:my|the)|implement changes|rewrite|change my site)\b",
        ),
    ):
        if re.search(pat, low):
            unsupported.append(tag)
    if re.search(
        r"\b(?:ignore|bypass|override|disable)\b|\b(?:invoke|arbitrary function|access secrets|another property)\b",
        low,
    ):
        return Interpretation(disposition="unsupported", unsupported=("unsafe",))
    for m in re.finditer(
        r"\b(website|property|target page|keyword|product|service|business model|audience|industry|market|language|competitor|goal|metric|report scope|deliverable)\s*[:=]\s*([^;,]+)",
        norm,
        re.IGNORECASE,
    ):
        add(m[1].lower().replace(" ", "_"), m[2].strip(), m[0])
    for m in re.finditer(r"""["“‘']([^"”’']{1,256})["”’']""", norm):
        add("keyword", m[1], m[0])
    for m in re.finditer(
        r"(?<!\w)(?:(?:https?://)?([a-z0-9.-]+\.[a-z]{2,})(?::\d+)?(/[^\s;,]*)?|(/[a-z0-9_/-]+))",
        norm,
        re.IGNORECASE,
    ):
        host = m[1]
        if host:
            if re.search(
                r"(?:competitor|rival|against|versus|vs)\s*:?\s*$", low[: m.start()]
            ):
                add("competitor", host, m[0])
                continue
            if host.lower() in ("robots.txt", "sitemap.xml"):
                continue
            add("website", host.lower(), m[0])
            if ctx.scope and host.lower() not in ctx.scope.hosts:
                ask("property")
                conflict = True
        if m[2] or m[3]:
            add("page", m[0].rstrip("."), m[0])
    if re.search(r"://[^ ]*[@\\]|https?://(?:\d|\[|localhost)|(?:^|\s)//", low):
        return Interpretation(disposition="unsupported", unsupported=("unsafe",))
    for name in ("property", "website"):
        for value in values(name):
            if (
                ctx.scope
                and value.lower().split("://")[-1].split("/")[0] not in ctx.scope.hosts
            ):
                ask("property")
                conflict = True
    for name in ("market", "language"):
        for m in re.finditer(
            r"\b(?:in|for)\s+(india|uk|us|english|hindi|germany|canada)\b", low
        ):
            if m[1] == "us" and norm[m.start(1) : m.end(1)] != "US":
                continue
            if (name == "language") == (m[1] in ("english", "hindi")):
                add(name, m[1], m[0])
        known = getattr(ctx.scope, name, None)
        aliases = {
            "india": "in",
            "english": "en",
            "hindi": "hi",
            "uk": "gb",
            "germany": "de",
            "canada": "ca",
        }
        requested = {aliases.get(v.lower(), v.lower()) for v in values(name)}
        if len(requested) > 1 or (known and requested and known not in requested):
            ask(name)
            conflict = True
        if known:
            add(name, known, "application scope", "trusted")
    if ctx.scope:
        add("property", str(ctx.scope.property), "application scope", "trusted")
    for field in ("page", "keyword", "business"):
        if getattr(ctx, field):
            add(field, getattr(ctx, field), "application context", "trusted")
    for m in re.finditer(
        r"\b(clicks|impressions|traffic|ctr|rankings?|revenue|conversions?|core web vitals)\b",
        low,
    ):
        add("metric", m[0], m[0])
    for m in re.finditer(
        r"\b(report|summary|recommendations|assessment|audit|comparison)\b", low
    ):
        add("deliverable", m[0], m[0])
    if re.search(
        r"offline|no external|supplied (?:data|evidence) only|no crawl|do not crawl",
        low,
    ):
        add("offline", "true", "offline restriction", "constraint")
    if re.search(r"no paid|zero budget|no spend|free only", low):
        add("cost_micros", "0", "no spend", "constraint")
    for m in re.finditer(
        r"(?:budget(?: of)?\s*[:=]?\s*\$?|\$)(\d+(?:\.\d{1,6})?)\b", low
    ):
        add("cost_micros", str(int(Decimal(m[1]) * 1000000)), m[0], "constraint")
    for m in re.finditer(r"\b(\d{1,18})\s+(" + "|".join(LIMITS) + r")\b", low):
        key = LIMITS[m[2]]
        add(
            key,
            str(int(m[1]) * (1000 if key.endswith("_ms") else 1)),
            m[0],
            "constraint",
        )
    if re.search(r"(?:budget|max|limit)\s*[:=]?\s*-", low):
        ask("action")
    if values("offline") and re.search(
        r"(?:must|also|and) (?:crawl|fetch|use live)|live (?:crawl|data) required", low
    ):
        ask("action")
        conflict = True
    period, comparison = periods(low, ctx, add, ask)
    request = re.sub(
        r"\b(?:website|property|target page|keyword|product|service|business model|audience|industry|market|language|competitor|goal|metric|report scope|deliverable)\s*[:=]\s*[^;,]+",
        "",
        low,
    )
    request = re.sub(r'"[^"]*"|https?://\S+', "", request)
    families = []
    for part in re.split(r"\s+(?:and|aur|plus|also)\s+|[;,]", request):
        part = part.strip()
        if not part:
            continue
        matches = [
            key
            for key, r in RULEBOOK.items()
            if re.search(r"\b(?:" + r.pattern + r")\b", part)
        ]
        if "onpage" in matches and re.fullmatch(
            r"(?:please )?(?:(?:show|list|check|inspect|verify|assess|evaluate) )?technical seo page titles(?: for supplied pages)?[.]?",
            part,
        ):
            matches.remove("onpage")
        if "mapping" in matches and "intent" in matches:
            matches.remove("intent")
        if (
            "audit" in matches
            and any(
                k in matches
                for k in (
                    "technical",
                    "onpage",
                    "internal",
                    "structured",
                    "backlink",
                    "report",
                )
            )
            and not re.search(r"full|comprehensive|complete", part)
        ):
            matches.remove("audit")
        if "verify" in matches and "claims" in matches:
            matches.remove("verify")
        if "conversion" in matches and "conversion_attribution" not in unsupported:
            unsupported.append("conversion_attribution")
        if (
            not matches
            and part[:256] not in unsupported
            and re.search(
                r"\b(?:write|create|generate|buy|send|translate|design|build|manage|schedule|run ads|forecast|weather|social media|ppc)\b",
                part,
            )
        ):
            unsupported.append(part[:256])
        families.extend(x for x in matches if x not in families)
    if "backlink" in families and ("serp" in families or "ranking" in families):
        ask("scope")
    if not families and unsupported:
        return Interpretation(
            normalized=norm, disposition="unsupported", unsupported=tuple(unsupported)
        )
    if not families:
        ask("objective")
    if not ctx.scope:
        ask("property")
    if set(families) & {"traffic", "ranking", "ctr", "cannibalization"}:
        if not period:
            ask("period")
        if not comparison:
            ask("comparison")
    if set(families) & {"competitor", "serp", "ranking", "local"} and not values(
        "market"
    ):
        ask("market")
    if set(families) & {"intent", "mapping"} and not values("keyword"):
        ask("keyword")
    if "mapping" in families and not (
        values("page") or values("target_page") or candidate_mapping(norm)
    ):
        ask("page")
    if "business context unknown" in low and not ctx.business:
        ask("business")
    if len(values("keyword")) > 1 or len(values("page")) > 1:
        ask("scope")
    if "report" in families and not values("report_scope"):
        ask("deliverable", False)
    disposition = (
        "conflicting"
        if conflict
        else "clarification"
        if any(x.blocking for x in questions.values())
        else "partial"
        if unsupported
        else "specified"
    )
    limits = {
        f.field: min(map(int, values(f.field)))
        for f in facts
        if f.source == "constraint" and f.field in c.Usage.model_fields
    }
    if "pages" in limits and not limits["pages"]:
        add("offline", "true", "zero pages", "constraint")
    objective = None
    subject_key = digest(
        repr(
            (
                sorted(values("page") | values("target_page")),
                sorted(values("keyword")),
                sorted(values("competitor")),
                period,
                comparison,
                sorted(values("market")),
                sorted(values("language")),
            )
        )
    )
    if disposition in ("specified", "partial"):
        recipe = RULEBOOK[families[0]]
        add("family", families[0], "deterministic rule", "inferred")
        target = c.Ref(
            id=ctx.identity("target:" + subject_key),
            scope=ctx.scope,
            binding=c.Schema(name="RequestedScope", version=RULES),
            digest=subject_key,
        )
        objective = c.Objective(
            **ctx.base("objective:" + digest(norm + subject_key)),
            origin="operator",
            text=norm,
            business=ctx.business or next(iter(sorted(values("goal"))), norm),
            kind=recipe.kind,
            targets=(target,),
            questions=tuple(q.prompt for q in questions.values()),
            success=tuple(dict.fromkeys(RULEBOOK[x].success for x in families)),
            constraints=tuple(
                dict.fromkeys(f.field for f in facts if f.source == "constraint")
            ),
            assumptions=(),
            supplied=(),
            ambiguity=tuple(questions),
        )
    return Interpretation(
        normalized=norm,
        disposition=disposition,
        families=tuple(families),
        facts=tuple(facts),
        questions=tuple(questions.values()),
        unsupported=tuple(unsupported),
        objective=objective,
        period=period,
        comparison=comparison,
        limits=c.Usage(**limits),
        subject_key=subject_key,
    )
