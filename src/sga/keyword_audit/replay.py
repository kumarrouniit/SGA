"""Offline replay for dated enrichment archives. Does not initialize any provider."""

from collections import Counter
from copy import deepcopy
from urllib.parse import urlsplit

from sga.keyword_audit.comparison import market_signal
from sga.keyword_audit.intelligence import intelligence
from sga.keyword_audit.validation import validate_review


def owned(url, site):
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    root = (urlsplit(site).hostname or "").lower().rstrip(".").removeprefix("www.")
    return bool(root) and (host == root or host.endswith("." + root))


def replay(data, site, as_of):
    plan = deepcopy(data["keyword_strategy"])
    intelligence(plan, as_of=as_of)
    rows = data["search_console_history"]["rows"]
    records = []
    totals = Counter()
    for previous in data["comparison"]:
        selection = previous["selection"]
        signal = market_signal(plan, selection)
        snap = plan["serp"][int(signal["ref"][1:]) - 1]
        query = selection["query"]
        matches = {}
        for i, row in enumerate(rows):
            if (
                row["query"] != query
                or row["country"].lower() != selection["country"].lower()
                or row["device"].lower() != selection["device"].lower()
            ):
                continue
            key = (row["day"], row["page_url"])
            if key in matches and rows[matches[key]] != row:
                raise ValueError("Conflicting daily metrics")
            matches.setdefault(key, i)
        samples = [rows[i] for i in matches.values()]
        impressions = sum(r["impressions"] for r in samples)
        clicks = sum(r["clicks"] for r in samples)
        position = None
        if impressions and all(r.get("average_position") is not None for r in samples):
            position = round(
                sum(r["impressions"] * r["average_position"] for r in samples)
                / impressions,
                2,
            )
        observed = [r for r in snap["results"] if not r.get("unresolved")]
        hits = [
            r["ref"]
            for r in observed
            if any(
                owned(u, site) for u in [r["url"], r.get("redirect_destination")] if u
            )
        ]
        ai = data.get("claude", {}).get(query)
        validation = None
        if ai:
            validation = validate_review(snap, ai["review"])
            validation["model_intent"] = ai["review"]["intent"]
            validation["model_confidence"] = ai["review"]["confidence"]
            totals.update(c["validation"] for c in validation["claims"])
        records.append(
            {
                "query": query,
                "selection": selection["ids"],
                "prior": previous["after"],
                "signal": signal,
                "snapshot": snap,
                "validation": validation,
                "gsc_indices": list(matches.values()),
                "urls": sorted({r["page_url"] for r in samples}),
                "last_day": max((r["day"] for r in samples), default=None),
                "clicks": clicks if samples else None,
                "impressions": impressions if samples else None,
                "position": position,
                "ctr_percent": round(100 * clicks / impressions, 2)
                if impressions
                else None,
                "own_hits": hits,
                "unresolved": len(snap["results"]) - len(observed),
            }
        )
    return {
        "as_of": as_of.isoformat(),
        "source_run": data["source_run"],
        "counts": dict(totals),
        "records": records,
    }
