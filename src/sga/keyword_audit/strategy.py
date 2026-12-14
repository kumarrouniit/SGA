"""Cross-batch keyword planning from retained evidence only. No network access."""

import re
import unicodedata
from collections import defaultdict
from itertools import combinations
from urllib.parse import urlsplit

from sga.site_profile import crawl_priority

CUES = {
    "local": "near me|nearby|open now|directions|cerca de mí|près de moi|بالقرب مني|मेरे पास|नज़दीक",
    "informational": "how|what|why|explain|meaning|definition|kaise|kya|kaun|guide|tutorial|learn|rule|rules|tips|when|cómo|qué|guía|cómo hacer|comment|guide pratique|كيف|ما هو|كيفية|دليل|क्या|कैसे|नियम|जानकारी",
    "navigational": "login|log in|sign in|official|contact|support|portal|iniciar sesión|acceso|connexion|تسجيل الدخول|الموقع الرسمي|लॉगिन|संपर्क",
    "commercial": "best|review|reviews|vs|compare|comparison|alternatives|pricing|price|prices|cost|mejor|mejores|precio|comparar|prix|meilleur|أفضل|مقارنة|سعر|कीमत|सबसे अच्छा|तुलना",
    "transactional": "buy|purchase|order|book|reserve|download|subscribe|hire|register|sign up|request a quote|free trial|comprar|reservar|descargar|acheter|réserver|شراء|احجز|تحميل|खरीदें|बुक करें|डाउनलोड",
}
# Group equivalent concepts, retaining modifiers and separating different intents.
SYNONYMS = {
    "automobile": "car",
    "cars": "car",
    "physician": "doctor",
    "doctors": "doctor",
    "sneakers": "shoes",
    "trainers": "shoes",
    "pricing": "price",
    "prices": "price",
    "purchase": "buy",
    "reserve": "book",
    "hotels": "hotel",
    "tickets": "ticket",
    "comprar": "buy",
    "compras": "buy",
    "zapatos": "zapato",
    "zapatillas": "zapato",
}
STOP = {
    "a",
    "an",
    "and",
    "the",
    "to",
    "of",
    "for",
    "in",
    "with",
    "on",
    "my",
    "your",
    "de",
    "el",
    "la",
    "los",
    "las",
    "un",
    "para",
    "en",
    "y",
    "le",
    "les",
    "des",
    "et",
    "في",
    "من",
    "على",
    "के",
    "का",
    "की",
    "में",
    "और",
    "से",
}


def normalize(value):
    text = unicodedata.normalize("NFKC", value or "").casefold()
    # Keep combining marks in Hindi and other scripts.
    return " ".join(
        "".join(
            c if c.isalnum() or unicodedata.category(c).startswith("M") else " "
            for c in text
        ).split()
    )


def contains(text, phrase):
    return bool(phrase) and f" {phrase} " in f" {text} "


def classify(query, brands):
    cues = {}
    for intent, words in CUES.items():
        for word in words.split("|"):
            if contains(query, word):
                cues[intent] = word
                break
    # A request to use a web tool or game differs from a question about using it.
    if query.startswith(("can i ", "can we ", "where to ", "is there ")):
        cues["informational"] = " ".join(query.split()[:2])
    if "informational" not in cues and contains(query, "online"):
        for verb in ("play", "convert", "calculate", "watch", "stream", "apply"):
            if contains(query, verb):
                cues.setdefault("transactional", verb + " + online")
                break
    if query in brands and not cues:
        cues["navigational"] = query
    intent = "mixed" if len(cues) > 1 else next(iter(cues), "unknown")
    return intent, cues


def concepts(text, aliases):
    for phrase, preferred in aliases.items():
        if contains(text, phrase):
            text = (
                (" " + text + " ")
                .replace(" " + phrase + " ", " " + preferred + " ")
                .strip()
            )
    return {SYNONYMS.get(word, word) for word in text.split() if word not in STOP}


def page_sources(report, crawl):
    """Use exact fields when available. Older M5 batches contain fragments only."""
    sources = defaultdict(list)
    for index, page in enumerate(getattr(crawl, "pages", [])):
        if not 200 <= page.http_status < 300:
            continue
        url = str(page.final_url)
        fields = [("page_title", page.page_title)]
        primary = getattr(page, "primary_content", None)
        if primary is not None:
            fields.extend(
                (tag if tag.startswith("h") else "page_text", text)
                for tag, text in primary.sections
            )
        else:
            fields.extend((h.tag, h.text) for h in page.heading_elements[:20])
        if primary is None and not page.heading_elements:
            fields.extend(("heading", text) for text in page.headings[:20])
        if primary is None:
            fields.append(("page_text", page.main_text))
        for kind, value in fields:
            if value:
                sources[url].append(
                    (kind, value, f"crawl.pages[{index}]", page.fetched_at.isoformat())
                )
    if crawl is not None:
        return sources
    keywords = report.get("keywords") or {}
    for i, batch in enumerate(keywords.get("batches", [keywords])):
        for j, term in enumerate(batch.get("keywords", [])):
            for k, ref in enumerate(term.get("provenance", [])):
                url = ref.get("page_url")
                if not url or ref.get("evidence_status") != "verified_crawl":
                    continue
                kind = ref["source_kind"]
                if kind not in {"page_title", "h1", "heading", "page_text"}:
                    continue
                path = f"keywords.batches[{i}]" if "batches" in keywords else "keywords"
                sources[url].append(
                    (
                        kind + " fragment",
                        ref["observed_text"],
                        f"{path}.keywords[{j}].provenance[{k}]",
                        ref["observed_at"],
                    )
                )
    return sources


def samples(report):
    """Aggregate disjoint daily GSC rows only. Keep snapshots separate."""
    daily = defaultdict(list)
    history = report.get("search_console_history") or {}
    from sga.keyword_audit.search_review import unique_history

    for i, row in unique_history(history)[0]:
        daily[row["query"], row["page_url"]].append((i, row))
    for (query, url), items in daily.items():
        impressions = sum(row["impressions"] for _, row in items)
        clicks = sum(row["clicks"] for _, row in items)
        weighted = sum(row["average_position"] * row["impressions"] for _, row in items)
        yield (
            query,
            url,
            {
                "source": "Google Search Console",
                "kind": "measured daily sample",
                "refs": [f"search_console_history.rows[{i}]" for i, _ in items],
                "dates": sorted({row["day"] for _, row in items}),
                "impressions": impressions,
                "clicks": clicks,
                "average_position": round(weighted / impressions, 2)
                if impressions
                else None,
                "ctr_percent": round(100 * clicks / impressions, 2)
                if impressions
                else None,
            },
        )
    for i, row in enumerate(report.get("search_query_page_evidence") or []):
        yield (
            row["query"],
            row["page_url"],
            {
                "source": row["provider_name"],
                "kind": "supplied " + row["evidence_status"],
                "refs": [f"search_query_page_evidence[{i}]"],
                "dates": [row["observed_at"]],
                **{
                    key: row.get(key)
                    for key in ("clicks", "impressions", "average_position")
                },
            },
        )


def competition(report, site, supplied):
    """Separate provider result sets by query, market, language and snapshot."""
    competitors = report.get("competitors") or {}
    batches = competitors.get("batches", [competitors])
    failed = (
        (report.get("source_status") or {})
        .get("competitors", {})
        .get("failed_markets", [])
    )
    collections = [
        (f"competitors.batches[{i}]" if "batches" in competitors else "competitors", b)
        for i, b in enumerate(batches)
    ]
    collections.extend(
        (f"source_status.competitors.failed_markets[{i}]", b)
        for i, b in enumerate(failed)
    )
    domain = urlsplit(site).hostname.removeprefix("www.")
    for path, batch in collections:
        data = batch.get("homepage_collection") or {}
        query = data.get("search_query")
        if not query:
            continue
        results = []
        for i, item in enumerate(data.get("serp_results") or []):
            if item.get("type") != "organic" or not item.get("url"):
                continue
            try:
                parsed = urlsplit(item["url"])
                if (
                    parsed.scheme not in {"https", "http"}
                    or not parsed.hostname
                    or parsed.username is not None
                    or parsed.password is not None
                ):
                    continue
            except ValueError:
                continue
            host = parsed.hostname.removeprefix("www.")
            results.append(
                {
                    "url": item["url"],
                    "title": item.get("title"),
                    "description": item.get("description"),
                    "rank": item.get("rank_group"),
                    "own": host == domain or host.endswith("." + domain),
                    "ref": f"{path}.homepage_collection.serp_results[{i}]",
                }
            )
        if results:
            yield {
                "query": query,
                "market": data.get("location_code")
                or batch.get("discovery_location_code"),
                "language": batch.get("discovery_language", "en"),
                "source": "DataForSEO organic SERP",
                "date": data.get("serp_observed_at"),
                "device": data.get("device", "desktop"),
                "features": sorted(
                    {
                        r["type"]
                        for r in data["serp_results"]
                        if r.get("type") and r["type"] != "organic"
                    }
                ),
                "results": results,
            }
    for i, item in enumerate(supplied):
        record = dict(item)
        record["results"] = []
        for j, row in enumerate(item["results"]):
            target = row.get("redirect_destination") or row["url"]
            host = urlsplit(target).hostname.removeprefix("www.")
            record["results"].append(
                {
                    **row,
                    "url": target,
                    "own": host == domain or host.endswith("." + domain),
                    "ref": f"keyword_strategy.brief.snapshots[{i}].results[{j}]",
                }
            )
        yield record


def rivalry(history, page_intents, brands, fields):
    by_query = defaultdict(lambda: defaultdict(dict))
    from sga.keyword_audit.search_review import unique_history

    for i, row in unique_history(history)[0]:
        if row["impressions"] and row["average_position"] is not None:
            by_query[row["query"], row.get("country"), row.get("device")][
                row["page_url"]
            ][row["day"]] = (row, i)
    findings = []
    for (query, country, device), urls in by_query.items():
        intent, _ = classify(normalize(query), brands)
        for left, right in combinations(sorted(urls), 2):
            if (
                intent in {"unknown", "mixed"}
                or page_intents.get(left) != intent
                or page_intents.get(right) != intent
            ):
                continue
            dates = sorted(urls[left].keys() & urls[right].keys())
            observations = []
            for day in dates:
                pair = [urls[url][day] for url in (left, right)]
                observations.append(
                    {
                        "date": day,
                        "positions": [r["average_position"] for r, _ in pair],
                        "clicks": [r["clicks"] for r, _ in pair],
                        "impressions": [r["impressions"] for r, _ in pair],
                        "refs": [f"search_console_history.rows[{i}]" for _, i in pair],
                    }
                )
            if not (
                any(a < b for a, b in (o["positions"] for o in observations))
                and any(a > b for a, b in (o["positions"] for o in observations))
            ):
                continue
            findings.append(
                {
                    "query": query,
                    "urls": [left, right],
                    "country": country,
                    "device": device,
                    "intent": intent,
                    "observations": observations,
                    "page_evidence": [
                        {
                            "url": url,
                            "field": kind,
                            "value": text,
                            "date": date,
                            "ref": ref,
                        }
                        for url in (left, right)
                        for kind, text, ref, date in fields[url]
                        if kind in {"page_title", "h1"}
                    ],
                    "reason": "Both pages match the inferred query intent. The better average position switched between pages on shared dates.",
                    "confidence": "medium for overlap, impact unknown",
                    "action": "Review Only. Compare the audiences and landing-page purpose before editing either page.",
                    "verify": "Segment the same query by country and device over comparable weeks. Check whether switches coincide with lower combined clicks or conversions.",
                }
            )
    return findings


def _seeds(fields):
    # Prefer editorial headings to boilerplate and repeated body n-grams.
    seen = set()
    for kind, text, ref, date in sorted(
        fields,
        key=lambda f: (
            {"h1": 0, "page_title": 1, "page_text": 3}.get(f[0], 2),
            -len(f[1].split()),
            -len(f[1]),
        ),
    ):
        if kind == "page_text" or kind.endswith(" fragment"):
            continue
        seed = re.split(r"\s+[|–—-]\s+", text)[0].strip()
        key = normalize(seed)
        if not 2 <= len(key.split()) <= 12 or key in seen or len(seed) > 120:
            continue
        seen.add(key)
        yield seed, {"field": kind, "value": text, "ref": ref, "date": date}
        if len(seen) == 3:
            return


def _topic_key(term, aliases, cues):
    words = concepts(term, aliases)
    modifiers = concepts(normalize(" ".join(cues.values())), aliases)
    return " ".join(sorted(words - modifiers)) or term


def _action(kind):
    return {
        "Ranking opportunity": (
            "Compare the current snippet and landing page with the query. Test a clearer answer or title only if the current result misses the task.",
            "Compare clicks, CTR and average position for this query and URL across equal periods and device groups.",
        ),
        "Content review": (
            "Check whether the landing page answers the query using alternate wording. Add a relevant section only after confirming a missing answer.",
            "Review rendered copy and search results for equivalent coverage, then track the query and URL in Search Console.",
        ),
        "Coverage review": (
            "Verify the final URL, redirects and indexability before selecting a target page.",
            "Recrawl this URL and confirm the intended canonical and a complete page response.",
        ),
        "Validate mapping": (
            "Check this proposed topic against the page purpose and relevant search results before changing copy.",
            "Confirm the intended landing page with the owner and review query-level impressions and clicks.",
        ),
    }[kind]


def build_strategy(report, site, crawl=None, brief=None):
    brief = brief or {}
    fields = page_sources(report, crawl)
    profile = report.get("site_profile") or {}
    aliases = {
        normalize(a): normalize(b)
        for a, b in brief.get("aliases", {}).items()
        if normalize(a) and normalize(b)
    }
    host = urlsplit(site).hostname.removeprefix("www.")
    brands = [normalize(x) for x in brief.get("brands", []) if normalize(x)]
    brand_basis = "supplied brand names" if brands else "inferred from host"
    if not brands:
        brands = [normalize(host.split(".")[0])]
    priorities = [
        normalize(t) for t in brief.get("priority_topics", []) if normalize(t)
    ]
    history = report.get("search_console_history") or {}
    from sga.keyword_audit.decisions import repeated_copy
    from sga.keyword_audit.landing import assess

    repeated = repeated_copy(getattr(crawl, "pages", []))
    landing = {
        str(pg.final_url): assess(pg, brands, i, repeated)
        for i, pg in enumerate(getattr(crawl, "pages", []))
        if hasattr(pg, "primary_content")
    }
    page_intents = {}
    vocabulary = {}
    entries = {}
    for url, rows in fields.items():
        text = " ".join(t for k, t, _, _ in rows if k in {"page_title", "h1"})
        page_intents[url] = (
            landing[url]["intent"]
            if url in landing
            else classify(normalize(text), brands)[0]
        )
        vocabulary[url] = concepts(
            normalize(" ".join(t for _, t, _, _ in rows)), aliases
        )
        for query, source in _seeds(rows):
            entries[url, normalize(query)] = {
                "query": query,
                "metrics": [],
                "crawl": [source],
            }
    for query, url, sample in samples(report):
        key = normalize(query)
        if not key:
            continue
        item = entries.setdefault(
            (url, key), {"query": query, "metrics": [], "crawl": []}
        )
        item["query"] = query
        item["metrics"].append({**sample, "query": query})
    from sga.keyword_audit.intelligence import benchmark, ctr_peers

    peers = ctr_peers(history)
    records = []
    for (url, key), item in entries.items():
        intent, cues = classify(key, brands)
        matching_brand = next((b for b in brands if contains(key, b)), None)
        topics = concepts(key, aliases)
        missing = (
            sorted(topics - vocabulary.get(url, set()))
            if getattr(crawl, "pages", None)
            else []
        )
        metrics = item["metrics"]
        if metrics and url in fields and not item["crawl"]:
            for field, value, ref, date in fields[url]:
                if field in {"h1", "page_title"} or contains(normalize(value), key):
                    start = (
                        max(0, value.casefold().find(key) - 60)
                        if field == "page_text"
                        else 0
                    )
                    item["crawl"].append(
                        {
                            "field": field,
                            "value": value[start : start + 300],
                            "ref": ref,
                            "date": date,
                        }
                    )
                if len(item["crawl"]) >= 3:
                    break
        opportunity = next(
            (
                m
                for m in metrics
                if (m.get("impressions") or 0) > 0
                and 4 <= (m.get("average_position") or 0) <= 20
            ),
            None,
        )
        reasons = []
        if url not in fields:
            kind = "Coverage review"
            reasons.append("No matched crawl text for this URL.")
        elif opportunity:
            kind = "Ranking opportunity"
            reasons.append(
                f"Observed average position {opportunity['average_position']} is in the 4–20 review band with recorded impressions."
            )
        elif metrics and missing:
            kind = "Content review"
            reasons.append(
                "Query wording is only partially represented in retained text."
            )
        else:
            kind = "Validate mapping"
            reasons.append(
                "Observed query association."
                if metrics
                else "Crawl-derived phrase. Demand unknown."
            )
        if metrics and url in fields and not item["crawl"]:
            reasons.append("Page URL matched. No exact query excerpt retained.")
        if missing and url in fields and metrics:
            reasons.append(
                "Terms absent from retained fields only: " + ", ".join(missing) + "."
            )
        priority_match = next((t for t in priorities if contains(key, t)), None)
        if priority_match:
            fit = "Owner priority topic: " + priority_match
        elif not crawl_priority(url, profile):
            fit = "Priority path for inferred goal: " + profile.get(
                "assumed_goal", "verify business goal"
            )
        else:
            fit = "Business fit needs confirmation"
        relevant = bool(priority_match or not crawl_priority(url, profile))
        priority = (
            "High"
            if relevant and kind == "Ranking opportunity"
            else "Medium"
            if metrics or relevant
            else "Low"
        )
        action, verify = _action(kind)
        records.append(
            {
                **item,
                "url": url,
                "intent": intent,
                "intent_cues": cues,
                "page_intent": page_intents.get(url, "unknown"),
                "peer_ctr": benchmark(
                    next(
                        (m for m in metrics if m["kind"] == "measured daily sample"),
                        None,
                    ),
                    history,
                    peers,
                ),
                "brand": "branded" if matching_brand else "non-branded",
                "long_tail": len(key.split()) >= 4,
                "topic": _topic_key(key, aliases, cues),
                "priority": priority,
                "business_fit": fit,
                "confidence": "medium"
                if metrics and url in fields and intent not in {"unknown", "mixed"}
                else "low",
                "kind": kind,
                "reason": " ".join(reasons),
                "action": action,
                "verify": verify,
                "content_gap": bool(missing and metrics and url in fields),
            }
        )
    records.sort(
        key=lambda x: (
            {"High": 0, "Medium": 1, "Low": 2}[x["priority"]],
            not bool(x["metrics"]),
            x["kind"] != "Ranking opportunity",
            -max((m.get("impressions") or 0 for m in x["metrics"]), default=0),
            x["url"],
        )
    )
    mapped = set()
    clusters = defaultdict(list)
    for i, item in enumerate(records, 1):
        item["id"] = f"K{i}"
        item["role"] = "secondary" if item["url"] in mapped else "primary"
        if item["url"] not in fields:
            item["role"] = "unmapped"
        mapped.add(item["url"])
        clusters[item["topic"], item["intent"]].append(item["id"])
    plan = {
        "brief": brief,
        "brand_basis": brand_basis,
        "brands": brands,
        "records": records,
        "clusters": [
            {"topic": k, "intent": intent, "ids": ids}
            for (k, intent), ids in clusters.items()
        ],
        "cannibalization": rivalry(history, page_intents, brands, fields),
        "sample_limited": history.get("sample_limited", False),
        "page_count": len(fields),
        "history_count": len(history.get("rows", [])),
        "countries": sorted(
            {row["country"] for row in history.get("rows", []) if row.get("country")}
        ),
        "devices": sorted(
            {row["device"] for row in history.get("rows", []) if row.get("device")}
        ),
        "periods": {
            k: history[k]
            for k in ("current", "previous", "recent", "prior")
            if k in history
        },
        "limited_dates": history.get("limited_dates", []),
        "crawl_scope": "title, first 20 headings and extracted body"
        if getattr(crawl, "pages", None)
        else "saved keyword fragments only",
    }

    from sga.keyword_audit.search_review import (
        compare_pages,
        index_history,
        page_context,
    )

    plan["landing_pages"] = landing
    context = page_context(fields)
    plan["page_context"] = {u: x["excerpts"] for u, x in context.items()}
    index_history(history, plan)
    refresh_competition(plan, report, site)
    from sga.keyword_audit.onpage import audit_pages

    plan["onpage"] = audit_pages(
        getattr(crawl, "pages", []), records, plan.get("query_intents", {})
    )
    plan["relationships"] = compare_pages(history, context, records)
    from sga.keyword_audit.decisions import evaluate

    plan["decision_review"] = evaluate(
        crawl, plan, history, (report.get("protocol") or {}).get("current")
    )
    return plan


def refresh_competition(plan, report, site):
    brief = plan["brief"]
    priorities = [normalize(t) for t in brief.get("priority_topics", [])]
    aliases = {
        normalize(k): normalize(v)
        for k, v in brief.get("aliases", {}).items()
        if normalize(k) and normalize(v)
    }
    records = plan["records"]
    competitor_gaps = []
    serp = list(competition(report, site, brief.get("snapshots", [])))
    for i, group in enumerate(serp):
        # Keep market-specific result intent separate from first-party query intent.
        signals = defaultdict(list)
        for row in group["results"]:
            title_intent, _ = classify(normalize(row.get("title")), plan["brands"])
            if title_intent != "unknown":
                signals[title_intent].append(row["ref"])
        group["title_signals"] = dict(signals)
        group["result_intent"] = (
            "unknown"
            if sum(map(len, signals.values())) < 2
            else next(iter(signals))
            if len(signals) == 1
            else "mixed"
        )
        for row in group["results"]:
            parsed = urlsplit(row["url"])
            row["unresolved"] = parsed.hostname.removeprefix(
                "www."
            ) == "google.com" and parsed.path in {"/goto", "/url"}
        external = [
            row for row in group["results"] if not row["own"] and not row["unresolved"]
        ]
        if any(r["unresolved"] for r in group["results"]):
            continue
        own = [row for row in group["results"] if row["own"]]
        if not external:
            continue
        reason = "Other domains appear in this sample. The audited domain is absent from the retained results. This does not establish a site-wide ranking gap."
        if own:
            own_ranks = [r["rank"] for r in own if r.get("rank")]
            other_ranks = [r["rank"] for r in external if r.get("rank")]
            if (
                len(own_ranks) != len(own)
                or not other_ranks
                or min(other_ranks) >= min(own_ranks)
            ):
                continue
            reason = f"An external result ranks {min(other_ranks)} versus our best observed {min(own_ranks)} in this snapshot."
        if not group["query"]:
            continue
        query = normalize(group["query"])
        if not query:
            continue
        matches = [r["id"] for r in records if normalize(r["query"]) == query]
        terms = concepts(query, aliases)
        related = list(
            dict.fromkeys(
                r["url"]
                for r in records
                if terms and terms <= concepts(normalize(r["query"]), aliases)
            )
        )
        competitor_gaps.append(
            {
                "snapshot": i,
                "query": group["query"],
                "matching_ids": matches,
                "related_urls": related[:5],
                "confidence": "low",
                "priority": "Medium"
                if any(contains(query, p) for p in priorities)
                else "Low",
                "reason": reason,
                "intent": classify(query, plan["brands"])[0],
                "business_fit": next(
                    ("Priority topic: " + p for p in priorities if contains(query, p)),
                    "Business fit needs confirmation",
                ),
                "brand": "branded"
                if any(contains(query, b) for b in plan["brands"])
                else "non-branded",
                "action": "Review the competing result format and audience against relevant existing pages before proposing new content.",
                "verify": "Repeat the same query in the same market and language and check first-party visibility in Search Console.",
            }
        )
    plan.update(serp=serp, competitor_gaps=competitor_gaps)
    from sga.keyword_audit.intelligence import intelligence

    intelligence(plan)
    from sga.keyword_audit.search_review import representatives

    scope = brief.get("selection")
    if scope and report.get("search_console_history"):
        selected, all_clusters = representatives(
            plan, report["search_console_history"], **scope
        )
        plan.update(representatives=selected, cluster_leads=all_clusters)


async def attach_strategy(result, payload, request):
    from starlette.concurrency import run_in_threadpool

    from sga.database import DatabaseConfigurationError, DatabaseOperationError
    from sga.search_console_history import audit_search_history

    crawl = (
        getattr(request.state, "workflow_crawl_evidence", None)
        or payload.crawl_evidence
    )
    site = str(
        payload.crawl_request.url if payload.crawl_request else crawl.requested_url
    )
    if not (
        payload.automatic_specialists and getattr(result, "full_site", False)
    ) and getattr(request.app.state, "database", None):
        try:
            result.search_console_history = (
                await audit_search_history(
                    request, site, payload.keyword_brief.history_days
                )
                if payload.keyword_brief
                else await audit_search_history(request, site)
            )
        except (DatabaseConfigurationError, DatabaseOperationError):
            result.limitations.append("Saved Search Console history could not be read.")
    brief = (
        payload.keyword_brief.model_dump(mode="json") if payload.keyword_brief else {}
    )
    report = result.model_dump(
        mode="json",
        include={
            "site_profile",
            "search_console_history",
            "search_query_page_evidence",
            "competitors",
            "source_status",
            *({"keywords"} if crawl is None else set()),
        },
    )
    result.keyword_strategy = await run_in_threadpool(
        build_strategy, report, site, crawl, brief
    )
