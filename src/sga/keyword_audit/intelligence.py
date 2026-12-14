"""Derived review signals. Scores order investigation, never forecast traffic."""

import unicodedata
from collections import Counter, defaultdict
from datetime import UTC, datetime
from urllib.parse import urlsplit

from sga.keyword_audit.strategy import classify, contains, normalize
from sga.keyword_audit.validation import INJECTION, calibrate


def page_type(row):
    text = normalize(urlsplit(row["url"]).path + " " + (row.get("title") or ""))
    for kind, cues in [
        (
            "guide",
            ["guide", "how to", "rules", "tutorial", "guía", "कैसे", "नियम", "دليل"],
        ),
        ("comparison", ["compare", "reviews", "best", "vs", "comparar", "مقارنة"]),
        ("local listing", ["locations", "near me", "directions", "cerca de mí"]),
        ("product", ["product", "buy", "shop", "comprar", "खरीदें", "شراء"]),
        (
            "interactive",
            [
                "calculator",
                "generator",
                "join a game",
                "play free",
                "online game",
                "converter",
                "book now",
            ],
        ),
        ("account", ["login", "sign in", "portal", "लॉगिन"]),
    ]:
        if any(contains(text, word) for word in cues):
            return kind
    return "unknown"


def analyze_serp(group, brands):
    votes = {}
    for row in group["results"]:
        if any(
            INJECTION.search(row.get(key) or "")
            for key in ("title", "description", "content_excerpt")
        ):
            row["intent"] = row["page_type"] = "unknown"
            continue
        kind = row["page_type"] = page_type(row)
        intent = classify(normalize(row.get("title")), brands)[0]
        if intent == "unknown":
            intent = {
                "guide": "informational",
                "comparison": "commercial",
                "product": "transactional",
                "interactive": "transactional",
                "local listing": "local",
                "account": "navigational",
            }.get(kind, "unknown")
        if intent == "unknown":
            intent = classify(normalize(row.get("description")), brands)[0]
        if (
            intent == "unknown"
            and row.get("content_reference")
            and row.get("content_excerpt")
        ):
            intent = classify(normalize(row["content_excerpt"]), brands)[0]
        row["intent"] = intent
        host = urlsplit(row["url"]).hostname.removeprefix("www.")
        if intent != "unknown" and not row.get("unresolved"):
            if host in votes and votes[host] != intent:
                votes[host] = "mixed"
            else:
                votes[host] = intent
    counts = Counter(votes.values())
    group["domain_votes"] = dict(counts)
    group["feature_cues"] = [
        f
        for f in group.get("features", [])
        if f
        in {"local_pack", "people_also_ask", "shopping", "video", "featured_snippet"}
    ]
    group["context_intent"] = "unknown"
    if len(votes) >= 2:
        label, count = counts.most_common(1)[0]
        group["context_intent"] = label if 3 * count >= 2 * len(votes) else "mixed"


def cluster(records, brief, snapshots):
    # Restrict candidate pairs by script, language, named entities and intent.
    groups = defaultdict(set)
    clusters = []
    for row in records:
        query = normalize(row["query"])
        scripts = tuple(
            sorted(
                {unicodedata.name(c, "").split(" ")[0] for c in query if c.isalpha()}
            )
        )
        entities = tuple(
            sorted(
                e
                for e in brief.get("entities", []) + brief.get("brands", [])
                if contains(query, normalize(e))
            )
        )
        row["entities"] = list(entities)
        evidence = snapshots.get(query, {})
        language = tuple(sorted({market[1] for market in evidence})) or (
            brief.get("language") or "und",
        )
        key = (scripts, language, entities, row["intent"])
        words = set(row["topic"].split())
        # Keep relationships anchored to a representative; avoid transitive chaining.
        for index in sorted(set().union(*(groups[key, w] for w in words))):
            group = clusters[index]
            rep = group["words"]
            similarity = len(words & rep) / max(1, len(words | rep))
            if similarity < 0.5:
                continue
            overlap = []
            for market in evidence.keys() & group["results"].keys():
                a, b = evidence[market], group["results"][market]
                if min(len(a), len(b)) >= 3:
                    overlap.append(len(a & b) / min(len(a), len(b)))
            if overlap and min(overlap) < 0.4:
                continue
            if words != rep and (not overlap or min(overlap) < 0.6):
                continue
            if (
                words == rep
                and row["intent"] == "unknown"
                and not overlap
                and normalize(group["query"]) != query
                and len(words) <= 1
            ):
                continue
            if overlap:
                group["overlap"] = round(min(overlap), 2)
            group["ids"].append(row["id"])
            break
        else:
            for w in words:
                groups[key, w].add(len(clusters))
            clusters.append(
                {
                    "topic": row["topic"],
                    "intent": row["intent"],
                    "ids": [row["id"]],
                    "words": words,
                    "results": evidence,
                    "query": row["query"],
                    "language": list(language),
                }
            )
    return [
        {k: v for k, v in group.items() if k not in {"words", "results"}}
        for group in clusters
    ]


def intelligence(plan, *, as_of=None):
    as_of = as_of or datetime.now(UTC).date()
    brief = plan["brief"]
    results = defaultdict(dict)
    by_query = defaultdict(list)
    for index, s in enumerate(plan["serp"], 1):
        analyze_serp(s, plan["brands"])
        q = normalize(s["query"])
        market = (str(s.get("market")), s["language"], s.get("device", "unknown"))
        results[q][market] = {
            r["url"].rstrip("/") for r in s["results"] if not r.get("unresolved")
        }
        by_query[q].append((index, s))
    for gap in plan["competitor_gaps"]:
        context = plan["serp"][gap["snapshot"]]["context_intent"]
        if gap["intent"] == "unknown":
            gap["intent"] = context
        elif context not in {"unknown", gap["intent"]}:
            gap["intent"] = "mixed"
    # A locale-specific SERP cannot certify a global query or a landing page.
    query_cache = {}
    for r in plan["records"]:
        q = normalize(r["query"])
        sources = by_query[q]
        if q not in query_cache:
            pattern, cues = classify(q, plan["brands"])
            scoped = []
            for i, snap in sources:
                signal = snap["context_intent"]
                labels = {signal, pattern} - {"unknown"}
                label = "mixed" if len(labels) > 1 else next(iter(labels), "unknown")
                # Keep separate market results in distinct buckets. Only a requested scope
                # can constrain a snapshot, never an unrelated global default.
                scope = plan["brief"].get("requested_scope")
                calibration = calibrate(snap, label, as_of, scope)
                scoped.append(
                    {
                        "ref": f"S{i}",
                        "market": snap["market"],
                        "language": snap["language"],
                        "device": snap["device"],
                        "intent": label,
                        "confidence": calibration["confidence"],
                        "calibration": calibration,
                        "conflict": len(labels) > 1,
                    }
                )
            query_cache[q] = {
                "intent": pattern,
                "confidence": "insufficient" if pattern == "unknown" else "low",
                "cues": cues,
                "markets": scoped,
            }
        info = query_cache[q]
        intent = r["intent"] = r["pattern_intent"] = info["intent"]
        r["intent_cues"] = info["cues"]
        r["intent_confidence"] = info["confidence"]
        r["serp_refs"] = [x["ref"] for x in info["markets"]]
        page = r.get("page_intent", "unknown")
        m = r.get("gsc_total") or next(
            (m for m in r["metrics"] if m["kind"] == "measured daily sample"), None
        )
        r["alignment"] = (
            "unknown"
            if {intent, page} & {"mixed", "unknown"}
            else "aligned"
            if intent == page
            else "review"
        )
        position = m.get("average_position") if m else None
        demand = m.get("impressions") if m else None
        # Difficulty and rival counts stay in their market snapshots.
        effort = brief.get("effort", {}).get(r["query"])
        benchmark = r.get("peer_ctr")
        r["points"] = {
            "business": 20
            if r["business_fit"].startswith("Owner")
            else 10
            if r["business_fit"].startswith("Priority")
            else None,
            "demand": min(15, round(15 * demand / 100, 1)) if demand else None,
            "position": 20
            if position and 4 <= position <= 10
            else 12
            if position and 10 < position <= 20
            else 0
            if position
            else None,
            "CTR": 10
            if benchmark is not None and m["ctr_percent"] < benchmark
            else 0
            if benchmark is not None
            else None,
            "difficulty": None,
            "alignment": 10
            if r["alignment"] == "aligned"
            else 0
            if r["alignment"] == "review"
            else None,
            "competition": None,
            "effort": {"low": 10, "medium": 5, "high": 0}.get(effort),
        }
        r["score"] = round(sum(v for v in r["points"].values() if v is not None), 1)
    for group in plan["serp"]:
        ranks = {
            r["rank"]: r
            for r in group["results"]
            if r.get("rank") and not r.get("unresolved")
        }
        group["top_three_external_hosts"] = (
            len(
                {
                    urlsplit(ranks[i]["url"]).hostname
                    for i in (1, 2, 3)
                    if not ranks[i]["own"]
                }
            )
            if {1, 2, 3} <= ranks.keys()
            else None
        )
    plan["query_intents"] = query_cache
    plan["clusters"] = cluster(plan["records"], brief, results)
    plan["shortlist"] = [
        r["id"]
        for r in sorted(plan["records"], key=lambda r: -r["score"])
        if r["metrics"] and r["role"] != "unmapped"
    ][:10]


def ctr_peers(history):
    # Exclude the target query from each comparison. Do not blend device/country cohorts.
    totals = defaultdict(Counter)
    queries = defaultdict(Counter)
    from sga.keyword_audit.search_review import unique_history

    for _, r in unique_history(history)[0]:
        if not r.get("country") or not r.get("device"):
            continue
        key = (r["country"], r["device"], round(r["average_position"]))
        pair = Counter(clicks=r["clicks"], impressions=r["impressions"])
        totals[key].update(pair)
        queries[key, r["query"]].update(pair)
    return totals, queries


def benchmark(sample, history, peers):
    if not sample or sample["impressions"] < 30:
        return None
    totals, queries = peers
    weighted = 0
    for ref in sample["refs"]:
        row = history["rows"][int(ref.split("[")[-1][:-1])]
        key = (row.get("country"), row.get("device"), round(row["average_position"]))
        other = totals[key] - queries[key, row["query"]]
        if other["impressions"] < 100:
            return None
        weighted += row["impressions"] * other["clicks"] / other["impressions"]
    return round(weighted * 100 / sample["impressions"], 2)
