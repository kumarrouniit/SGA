"""Offline query selection, market evidence and same-cohort URL comparisons."""

from collections import Counter, defaultdict
from datetime import date
from itertools import combinations, pairwise
from math import log2

from sga.keyword_audit.strategy import classify, normalize


def unique_history(history):
    """Keep original indices. Suppress exact repeats and quarantine conflicting cells."""
    seen = {}
    conflicts = set()
    for i, row in enumerate(history.get("rows", [])):
        key = tuple(
            row.get(k) for k in ("day", "query", "page_url", "country", "device")
        )
        if key in seen and seen[key][1] != row:
            conflicts.add(key)
        seen.setdefault(key, (i, row))
    return [v for k, v in seen.items() if k not in conflicts], len(conflicts)


def totals(rows):
    rows = list(rows)
    n = sum(r["impressions"] for r in rows)
    clicks = sum(r["clicks"] for r in rows)
    return {
        "impressions": n if rows else None,
        "clicks": clicks if rows else None,
        "ctr_percent": round(100 * clicks / n, 2) if n else None,
        "average_position": round(
            sum(r["impressions"] * r["average_position"] for r in rows) / n, 2
        )
        if n
        else None,
    }


def page_context(fields):
    result = {}
    for url, parts in fields.items():
        exact = [
            (k, v, ref, dt) for k, v, ref, dt in parts if not k.endswith(" fragment")
        ]
        if not exact:
            continue
        body = " ".join(v for k, v, _, _ in exact if k == "page_text")
        result[url] = {
            "excerpts": [
                {"field": k, "value": v[:280], "ref": ref, "date": dt}
                for k, v, ref, dt in sorted(
                    exact, key=lambda x: x[0] not in {"page_title", "h1", "page_text"}
                )
                if k in {"page_title", "h1", "page_text", "h2", "heading"}
            ][:5],
            "body": body,
        }
    return result


def compare_pages(history, context, records):
    cells, _ = unique_history(history)
    pages = {r["url"]: r["page_intent"] for r in records}
    groups = defaultdict(lambda: defaultdict(dict))
    for i, r in cells:
        if r["impressions"]:
            groups[r["query"], r.get("country"), r.get("device")][r["page_url"]][
                r["day"]
            ] = (r, i)
    results = []
    tokens = {u: set(normalize(c["body"]).split()) for u, c in context.items()}
    for (query, country, device), urls in groups.items():
        for a, b in combinations(sorted(urls), 2):
            shared = sorted(urls[a].keys() & urls[b].keys())
            winners = []
            pairs = []
            for day in shared:
                rows = [urls[u][day][0] for u in (a, b)]
                pairs.append(rows)
                x, y = [r["average_position"] for r in rows]
                if x != y:
                    winners.append(a if x < y else b)
            switches = sum(x != y for x, y in pairwise(winners))
            left, right = tokens.get(a, set()), tokens.get(b, set())
            similarity = (
                round(len(left & right) / len(left | right), 3)
                if min(len(left), len(right)) >= 20
                else None
            )
            intents = [pages.get(u, "unknown") for u in (a, b)]
            known = not {"unknown", "mixed"}.intersection(intents)
            intent = classify(normalize(query), [])[0]
            status = "insufficient context"
            if known and similarity is not None:
                if intents[0] != intents[1] and similarity < 0.4:
                    status = "potentially complementary"
                elif intents[0] == intents[1] == intent and similarity >= 0.6:
                    status = "overlapping purpose"
                else:
                    status = "distinct or uncertain coverage"
            periods = []
            if (
                len(shared) >= 14
                and (
                    date.fromisoformat(shared[-1]) - date.fromisoformat(shared[-14])
                ).days
                == 13
            ):
                periods = [
                    totals(row for pair in week for row in pair)
                    for week in (pairs[-14:-7], pairs[-7:])
                ]
            # Falling combined response at comparable exposure is a review signal only.
            drop = False
            recent_switches = 0
            if periods:
                recent_leaders = [
                    x["average_position"] < y["average_position"]
                    for x, y in pairs[-14:]
                    if x["average_position"] != y["average_position"]
                ]
                recent_switches = sum(x != y for x, y in pairwise(recent_leaders))
                old, new = periods
                drop = (
                    old["impressions"] >= 100
                    and new["impressions"] >= 100
                    and 0.8 <= new["impressions"] / old["impressions"] <= 1.2
                    and new["clicks"] < old["clicks"]
                    and new["ctr_percent"] < old["ctr_percent"]
                )
            results.append(
                {
                    "query": query,
                    "country": country,
                    "device": device,
                    "urls": [a, b],
                    "shared_dates": shared,
                    "switches": switches,
                    "comparison_window_switches": recent_switches,
                    "row_indices": [
                        [urls[u][day][1] for u in (a, b)] for day in shared
                    ],
                    "body_jaccard": similarity,
                    "page_intents": intents,
                    "relationship": status,
                    "weeks": periods,
                    "combined_decline": drop,
                    "potential_dilution": bool(
                        country
                        and device
                        and recent_switches >= 2
                        and drop
                        and status == "overlapping purpose"
                    ),
                    "confirmed_harm": False,
                }
            )
    return results


def index_history(history, plan):
    rows, conflicts = unique_history(history)
    groups = defaultdict(list)
    for i, r in rows:
        groups[normalize(r["query"]), r["page_url"]].append((i, r))
    for r in plan["records"]:
        cells = groups[normalize(r["query"]), r["url"]]
        r["gsc_indices"] = [i for i, _ in cells]
        r["gsc_total"] = totals(row for _, row in cells)
        r["cohorts"] = sorted(
            {
                (x.get("country") or "?").lower()
                + "/"
                + (x.get("device") or "?").lower()
                for _, x in cells
            }
        )
    plan["quality"] = {
        "excluded_rows": len(history.get("rows", [])) - len(rows),
        "conflicting_cells": conflicts,
        "totals": totals(r for _, r in rows),
    }
    plan["window"] = {k: history.get(k) for k in ("start_date", "end_date")}


def representatives(
    plan,
    history,
    market,
    country,
    language,
    device,
    limit=20,
    language_by_query=None,
    min_impressions=5,
):
    """One representative per topic, meaning and locale. No outbound requests."""
    from sga.keyword_audit.enrichment import estimate, identity

    if not 1 <= limit <= 20:
        raise ValueError("Select 1–20 queries")
    language_by_query = {normalize(k): v for k, v in (language_by_query or {}).items()}
    cache = {
        identity(s["query"], s["market"], s["language"], s["device"]): i
        for i, s in enumerate(plan["serp"], 1)
        if s["results"]
    }
    clusters = {k: i for i, c in enumerate(plan["clusters"], 1) for k in c["ids"]}
    candidates = defaultdict(list)
    for r in plan["records"]:
        if r["role"] == "unmapped":
            continue
        q = normalize(r["query"])
        lang = language_by_query.get(q, language)
        if not lang:
            continue
        candidates[q, lang, r["intent"], clusters[r["id"]]].append(r)
    winners = {}
    for (q, lang, intent, cluster), records in candidates.items():
        indices = {i for r in records for i in r["gsc_indices"]}
        cells = [(i, history["rows"][i]) for i in sorted(indices)]
        local = [
            (i, x)
            for i, x in cells
            if (x.get("country") or "").lower() == country.lower()
            and (x.get("device") or "").lower() == device.lower()
        ]
        if not local:
            continue
        stats = totals(x for _, x in local)
        imp = stats["impressions"]
        if not imp:
            continue
        spellings = Counter()
        for _, x in local:
            spellings[x["query"]] += x["impressions"]
        raw = spellings.most_common(1)[0][0]
        query = raw.rstrip("?").strip()
        key = identity(query, market, lang, device)
        if (
            key not in cache
            and not estimate([query], market, lang, device, {})["requests"]
        ):
            continue
        relevant = max(r["points"]["business"] or 0 for r in records)
        rank = stats["average_position"]
        confidence = records[0]["intent_confidence"]
        if key in cache:
            scope = next(
                (
                    x
                    for x in plan["query_intents"][q]["markets"]
                    if x["ref"] == f"S{cache[key]}"
                ),
                None,
            )
            if scope:
                intent, confidence = scope["intent"], scope["confidence"]
        points = {
            "visibility": round(4 * log2(1 + imp), 2),
            "clicks": round(2 * log2(1 + stats["clicks"]), 2),
            "ranking": 10 if 4 <= rank <= 20 else 0,
            "business": relevant,
            "gap": {"insufficient": 8, "low": 4}.get(confidence, 0),
        }
        score = round(sum(points.values()), 2)
        slot = (cluster, lang, records[0]["intent"])
        if slot not in winners or (key in cache, score) > (
            bool(winners[slot]["cached"]),
            winners[slot]["priority"],
        ):
            winners[slot] = {
                "query": query,
                "language": lang,
                "market": market,
                "country": country,
                "device": device,
                "intent": intent,
                "confidence": confidence,
                "cluster": cluster,
                "ids": [
                    r["id"]
                    for r in records
                    if any(i in r["gsc_indices"] for i, _ in local)
                ],
                "indices": [i for i, _ in local],
                "metrics": stats,
                "priority": score,
                "points": points,
                "cached": cache.get(key),
            }
    ranked = sorted(winners.values(), key=lambda r: (-r["priority"], r["query"]))
    # Ensure one exemplar for each observed intent and language before filling by value.
    chosen = []
    covered = set()
    eligible = [
        r
        for r in ranked
        if r["metrics"]["impressions"] >= min_impressions or r["cached"]
    ]
    for r in eligible:
        key = (r["intent"], r["language"], r["confidence"])
        if key not in covered:
            chosen.append(r)
            covered.add(key)
    return (chosen + [r for r in eligible if r not in chosen])[:limit], ranked
