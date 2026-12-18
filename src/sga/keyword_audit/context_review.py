"""Offline, source-bound context. This module cannot initiate network requests."""

import re
from collections import Counter, defaultdict
from urllib.parse import urldefrag, urlsplit

from sga.keyword_audit.purpose import concepts
from sga.keyword_audit.strategy import normalize
from sga.keyword_audit.validation import INJECTION, validate_review

TASKS = {
    "pricing": r"(?<!\S)(pricing|prices?|costs?|fees?|कीमत|दाम|प्राइसिंग)(?!\S)",
    "subscription": r"(?<!\S)(plans?|subscriptions?|membership|सदस्यता)(?!\S)",
    "start": r"(?<!\S)(start|launch|play|host|join|try|खेलें|खेलो|शुरू|होस्ट|जॉइन)(?!\S)",
    "instructions": r"(?<!\S)(how|guide|rules?|instructions?|tutorial|kaise|niyam|कैसे|नियम|गाइड)(?!\S)",
    "product": r"(?<!\S)(products?|buy|shop|cart|catalog|खरीदें)(?!\S)",
    "service": r"(?<!\S)(services?|consultation|quote|appointment|सेवा)(?!\S)",
    "contact": r"(?<!\S)(contact|support|email|phone|संपर्क|कॉन्टैक्ट)(?!\S)",
    "download": r"(?<!\S)(download|install|डाउनलोड)(?!\S)",
}


def tasks(text):
    return [k for k, v in TASKS.items() if re.search(v, normalize(text), re.IGNORECASE)]


def journeys(pg, pages, i):
    """An HTML label, a fetched resource, and successful completion are distinct."""
    c = pg.primary_content
    if not c or "restricted" in c.limits:
        return {}
    base = f"crawl.pages[{i}]"
    by_label = defaultdict(list)
    for name in ("internal_links", "outbound_links"):
        for j, link in enumerate(getattr(pg, name)):
            by_label[normalize(link.anchor_text)].append(
                (str(link.url), f"{base}.{name}[{j}]")
            )
    routes = defaultdict(list)

    def record(label, ref, kind):
        if not label or INJECTION.search(label):
            return
        for task in tasks(label):
            if len(routes[task]) >= 8:
                continue
            targets = by_label.get(normalize(label), []) if kind == "label" else []
            urls = {x for x, _ in targets}
            dest = next(iter(urls)) if len(urls) == 1 else None
            target = pages.get(urldefrag(dest)[0]) if dest else None
            status = (
                "ambiguous destinations"
                if len(urls) > 1
                else "not checked"
                if dest
                else "no destination established"
            )
            if target:
                if (
                    not target.primary_content
                    or "restricted" in target.primary_content.limits
                ):
                    status = "restricted"
                elif target.http_status == 200:
                    status = "HTTP 200 document only"
                else:
                    status = f"HTTP {target.http_status}"
            routes[task].append(
                {
                    "kind": kind,
                    "label": label,
                    "ref": ref,
                    "destination": dest,
                    "link_refs": [r for _, r in targets],
                    "access": status,
                    "completion": "Not verified",
                }
            )

    for j, t in enumerate(c.ctas):
        record(t, f"{base}.primary_content.ctas[{j}]", "label")
    for j, (tag, t) in enumerate(c.sections):
        if tag in {"h1", "h2", "h3", "p", "tr", "li", "dd"}:
            record(t, f"{base}.primary_content.sections[{j}]", "public passage")
    return dict(routes)


def context(plan, pages, profiles):
    brief = plan.get("brief", {})
    owner = brief.get("business_context") or {}
    hostnames = {urlsplit(u).hostname for u in pages}
    observed = {}
    for i, snap in enumerate(plan.get("serp", []), 1):
        for j, row in enumerate(snap.get("results", [])):
            host = urlsplit(row.get("url") or "").hostname
            if (
                not host
                or row.get("unresolved")
                or row.get("own")
                or any(host == h or host.endswith("." + h) for h in hostnames if h)
            ):
                continue
            observed.setdefault(
                host,
                {
                    "query": snap["query"],
                    "scope": [
                        snap.get(k) for k in ("market", "language", "device", "date")
                    ],
                    "ref": f"S{i}.results[{j}]",
                    "relationship": "Organic result only",
                },
            )
    return {
        "owner": {
            key: owner.get(key) or "Unknown"
            for key in (
                "category",
                "business_model",
                "products",
                "services",
                "audience",
                "geography",
                "conversion_goal",
            )
        },
        "brand_terms": brief.get("brands") or [],
        "priority_topics": brief.get("priority_topics") or [],
        "page_types": dict(Counter(t for x in profiles.values() for t in x["types"])),
        "offering_hypotheses": [
            {
                "url": u,
                "types": profiles[u]["types"],
                "title": p.page_title,
                "observed": p.fetched_at.isoformat(),
            }
            for u, p in pages.items()
            if set(profiles[u]["types"]) & {"product", "service", "tool", "pricing"}
        ],
        "journey_hypotheses": dict(Counter(x["journey"] for x in profiles.values())),
        "search_competitors": observed,
        "limitations": "Page cues are hypotheses. Language and SERP location do not identify the owner's target geography.",
    }


def checked_cache(snapshots, cache):
    output = {}
    for i, snap in enumerate(snapshots, 1):
        q = snap.get("query")
        item = cache.get(q) or {}
        review = item.get("review", {})
        if not review:
            continue
        try:
            validated = validate_review(snap, review)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            continue
        if not validated["claims"]:
            continue
        accepted = [
            c
            for c in validated["claims"]
            if c["validation"] == "Supported" and c["sources"]
        ]
        output[f"S{i}"] = {
            "query": q,
            "validated_wording": accepted,
            "withheld": len(validated["claims"]) - len(accepted),
            "use": "Snippet wording only. Model intent never supplies a verified task.",
        }
    return output


def annotate(m, page, journey, cache, history, context):
    """Record the original decision path before considering alternative explanations."""
    q = m["query"]
    task = m["query_task"]
    primary = m["primary"]
    signals = m["market_evidence"]
    need = set(m["matched"] + m["unmatched"])
    checks = {
        "query unresolved": task == "unknown",
        "multiple task cues": task == "mixed" or primary == "mixed",
        "secondary task": task in m["secondary"],
        "market disagreement": any(x["intent"] != task for x in signals)
        and task != "unknown",
        "CTA without verified completion": task != primary
        and task in {x for a in page["intent"]["cta"] for x in a["purpose"]},
        "cross-script hint": bool(m["transliteration_hints"]),
        "unmatched vocabulary": bool(m["unmatched"]),
        "no heading topic match": not set(m["matched"]) & page["head"],
        "no H1": not page["structure"],
        "uncertain primary purpose": page["intent"]["confidence"] != "medium",
        "transactional task untested": task == "transactional"
        and not m.get("fit", {}).get("answer_refs"),
        "single concept threshold": len(m["matched"]) < 2,
        "no single supporting passage": not any(
            need <= words and ref in page["copy_refs"] for ref, _, words in page["rows"]
        ),
    }
    # An action can be supported without a literal repetition of every query verb.
    if m.get("fit", {}).get("answer_refs"):
        for key in (
            "no single supporting passage",
            "single concept threshold",
            "unmatched vocabulary",
        ):
            checks[key] = False
    blockers = [k for k, v in checks.items() if v]
    first = next(iter(blockers), "none")
    if m["classification"] != "Partial alignment":
        first = m["classification"]
    elif m["reason"].startswith("Compatible task"):
        first = next(
            (
                key
                for key in (
                    "cross-script hint",
                    "unmatched vocabulary",
                    "no heading topic match",
                    "no H1",
                    "uncertain primary purpose",
                    "transactional task untested",
                    "single concept threshold",
                    "no single supporting passage",
                )
                if checks[key]
            ),
            "Corroboration incomplete",
        )
    ids = m.get("gsc_indices", [])
    dated = [
        history["rows"][i]
        for i in set(ids)
        if isinstance(i, int)
        and 0 <= i < len(history.get("rows", []))
        and history["rows"][i].get("page_url") == m["observed_url"]
    ]
    days = sorted({x["day"] for x in dated})
    hints = [k for k, x in cache.items() if x["query"] == q and k in m["market_refs"]]
    matched_tasks = tasks(q)
    routes = {k: [r["ref"] for r in journey.get(k, [])] for k in matched_tasks}
    answer = {}
    for key in matched_tasks:
        candidates = [
            (ref, text)
            for ref, text, words in page["rows"]
            if ref in page["copy_refs"]
            and set(m["matched"]) & words
            and key in tasks(text)
        ]
        answer[key] = {
            "passage_refs": [ref for ref, _ in candidates[:3]],
            "state": "Topic and task mentioned together"
            if candidates
            else "Route or mention only"
            if routes[key]
            else "No direct task evidence located",
        }
        if key == "pricing":
            answer[key]["amount_cues"] = [
                ref
                for ref, t in candidates
                if re.search(
                    r"(?:₹|€|[$£]|USD|INR|Rs[.]?)\s*\d|\d\s*(?:रुपये|USD|INR)",
                    t,
                    re.IGNORECASE,
                )
            ]
    objective = context["owner"]["conversion_goal"]
    return {
        "task_support": answer,
        "first_gate": first,
        "gates": blockers,
        "history_days": len(days),
        "period": [days[0], days[-1]] if days else None,
        "expected_tasks": matched_tasks,
        "route_refs": routes,
        "verified_completion": False,
        "cache_refs": hints,
        "business_goal": objective,
        "owner_topic_matches": [
            x
            for x in context["priority_topics"]
            if concepts(x) and concepts(x) <= concepts(q)
        ],
        "threshold_only": bool(blockers)
        and set(blockers)
        <= {"single concept threshold", "no single supporting passage"}
        and m["classification"] == "Partial alignment",
        "next_check": "Verify the task and destination without assuming completion."
        if task == "transactional"
        else "Review query meaning with a native speaker."
        if m["transliteration_hints"]
        else "Compare the expected answer with the cited passage and scoped results.",
    }


def attach(result, plan, pages, ids, index, history, cache=None):
    routes = {u: journeys(pg, pages, ids[u]) for u, pg in pages.items()}
    business = context(plan, pages, result["profiles"])
    trusted = checked_cache(plan.get("serp", []), cache or {})
    for m in result["alignment"]:
        u = m["url"]
        if u in index:
            diagnostic = m["diagnostic"] = annotate(
                m, index[u], routes[u], trusted, history, business
            )
            if (
                m["classification"] == "Strong alignment"
                and not m.get("fit", {}).get("answer_refs")
                and any(
                    not a["passage_refs"] for a in diagnostic["task_support"].values()
                )
            ):
                m.update(
                    classification="Partial alignment",
                    reason="Topic supported but a task-specific public answer needs verification.",
                )
                diagnostic["first_gate"] = "task answer unverified"
                diagnostic["gates"].append("task answer unverified")
    result.update(journeys=routes, business_context=business, checked_cache=trusted)
    return result
