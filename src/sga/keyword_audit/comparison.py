"""Compare a frozen selection against new organic evidence without relabeling pages."""

from collections import Counter
from urllib.parse import urlsplit

from sga.keyword_audit.enrichment import identity
from sga.keyword_audit.strategy import normalize


def market_signal(plan, selection):
    info = plan["query_intents"][normalize(selection["query"])]
    matched = [
        m
        for m in info["markets"]
        if str(m["market"]) == str(selection["market"])
        and m["language"] == selection["language"]
        and m["device"] == selection["device"]
    ]
    if len(matched) > 1:
        raise ValueError("Select one dated snapshot per market before comparison")
    if not matched:
        return {
            "intent": info["intent"],
            "confidence": info["confidence"],
            "source": "wording only",
        }
    match = matched[0]
    snap = plan["serp"][int(match["ref"][1:]) - 1]
    if normalize(snap["query"]) != normalize(selection["query"]) or any(
        str(snap.get(k)) != str(selection[k]) for k in ("market", "language", "device")
    ):
        raise ValueError("Snapshot scope mismatch")
    return {**match, "source": snap["source"], "date": snap["date"]}


def compare_selection(before, after):
    seen = set()
    comparison = []
    for s in before["representatives"]:
        key = identity(s["query"], s["market"], s["language"], s["device"])
        if key in seen:
            raise ValueError("Duplicate selection")
        seen.add(key)
        prior = market_signal(before, s)
        current = market_signal(after, s)
        detail = {
            "selection": s,
            "before": prior,
            "after": current,
            "label_changed": prior["intent"] != current["intent"],
            "confidence_changed": prior["confidence"] != current["confidence"],
        }
        if current.get("ref"):
            snapshot = after["serp"][int(current["ref"][1:]) - 1]
            organic = snapshot["results"]
            domains = {
                urlsplit(r["url"]).hostname.removeprefix("www.")
                for r in organic
                if not r.get("unresolved")
            }
            votes = Counter(snapshot["domain_votes"])
            detail.update(
                organic_count=len(organic),
                classified_hosts=sum(votes.values()),
                resolved_hosts=len(domains),
                host_votes=dict(votes),
                unresolved_count=sum(bool(r.get("unresolved")) for r in organic),
                minority_signals=[k for k in votes if k != current["intent"]],
                limited_votes=2 * sum(votes.values()) < len(domains),
            )
        comparison.append(detail)
    return comparison
