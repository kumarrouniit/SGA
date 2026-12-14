"""Evaluate public observations without inferring data behind sign-in barriers."""

import json
import re
from collections import Counter, defaultdict
from itertools import combinations, pairwise

from sga.keyword_audit.strategy import normalize
from sga.keyword_audit.validation import check_claim, terms


def passages(page, index):
    c = page.primary_content
    if not c:
        return []
    result = []
    for j, (tag, value) in enumerate(c.sections):
        path, role = (
            c.sections_context[j] if j < len(c.sections_context) else ("", "unknown")
        )
        result.append(
            {
                "type": "public main copy",
                "ref": f"crawl.pages[{index}].primary_content.sections[{j}]",
                "timestamp": page.fetched_at.isoformat(),
                "url": str(page.final_url),
                "excerpt": value,
                "section": path,
                "role": role,
                "tag": tag,
                "language": c.language,
                "incomplete": c.incomplete
                or c.method == "legacy"
                or page.http_status != 200,
            }
        )
    return result


def verify_statement(page, index, claim):
    return check_claim(
        claim, passages(page, index), "public statement", str(page.final_url)
    )


def markup_checks(page, body):
    observations = []
    amounts = set()
    for match in re.finditer(
        r"(?i)(₹|€|£|USD|GBP|INR|EUR|AED|SAR)\s*(\d+(?:,\d{3})*(?:\.\d+)?)", body
    ):
        currency = match[1].upper()
        amounts.add(
            (
                {"₹": "INR", "€": "EUR", "£": "GBP"}.get(currency, currency),
                match[2].replace(",", ""),
            )
        )
    for block in page.structured_data_markup:
        if block.format != "json_ld":
            continue
        try:
            nodes = [json.loads(block.markup)]
        except (ValueError, RecursionError):
            observations.append([block.source_ref, "Invalid JSON-LD"])
            continue
        while nodes:
            item = nodes.pop()
            if isinstance(item, list):
                nodes.extend(item)
            if not isinstance(item, dict):
                continue
            nodes.extend(item.values())
            for key in ("headline", "price", "dateModified", "datePublished"):
                v = item.get(key)
                if not isinstance(v, (str, float, int)) or not str(v).strip():
                    continue
                if key in {"datePublished", "dateModified"}:
                    dated = page.primary_content.dates if page.primary_content else []
                    same_kind = [
                        d[:10]
                        for k, d in dated
                        if ("publish" if key == "datePublished" else "modifi")
                        in k.lower()
                        and not k.startswith("HTTP")
                    ]
                    if not same_kind or str(v)[:10] in same_kind:
                        continue
                if key == "price":
                    currency = str(item.get("priceCurrency", "")).upper()
                    if (currency, str(v)) in amounts:
                        continue
                    if str(v) == "0" and re.search(r"(?i)\bfree\b|मुफ़्त|फ़्री|मुफ्त", body):
                        continue
                    record = [block.source_ref, key, currency, str(v)[:160]]
                else:
                    if str(v).casefold() in body.casefold():
                        continue
                    record = [block.source_ref, key, str(v)[:160]]
                if record not in observations:
                    observations.append(record)
    return observations[:20]


def audit_pages(pages, records, signals):
    pages = [
        (i, p)
        for i, p in enumerate(pages)
        if getattr(p, "primary_content", None) and p.http_status == 200
    ]
    by_url = defaultdict(list)
    for r in records:
        by_url[r.get("url")].append(r)
    repeated = Counter()
    values = defaultdict(list)
    for _, p in pages:
        repeated.update({t for _, t in p.primary_content.sections})
        for key in ("page_title", "meta_description"):
            if getattr(p, key):
                values[key, normalize(getattr(p, key))].append(str(p.final_url))
    output = {}
    fingerprints = {}
    for i, p in pages:
        url = str(p.final_url)
        c = p.primary_content
        blocks = passages(p, i)
        template = [
            b["ref"]
            for b in blocks
            if repeated[b["excerpt"]] >= max(3, len(pages) * 0.6)
        ]
        primary = [b for b in blocks if b["ref"] not in template]
        headings = [
            b for b in blocks if b["tag"] in ("h1", "h2", "h3", "h4", "h5", "h6")
        ]
        body = " ".join(b["excerpt"] for b in primary if b not in headings)
        tokens = normalize(body).split()
        fingerprints[url] = {tuple(tokens[k : k + 5]) for k in range(len(tokens) - 4)}
        findings = []

        def add(
            key,
            obs,
            why,
            action,
            verify,
            ready=False,
            *,
            findings=findings,
            c=c,
            url=url,
            i=i,
        ):
            findings.append(
                {
                    "status": "Ready" if ready and not c.incomplete else "Review Only",
                    "url": url,
                    "ref": f"crawl.pages[{i}].{key}",
                    "observed": obs,
                    "interpretation": why,
                    "priority": "Review first" if ready else "Manual review",
                    "action": action,
                    "impact": "Could clarify the public page. Search effects are unknown.",
                    "verify": verify,
                }
            )

        if "restricted" in c.limits:
            output[url] = {
                "ref": f"crawl.pages[{i}]",
                "issues": [],
                "limits": c.limits,
                "alignment": [],
            }
            continue
        if c.incomplete:
            add(
                "primary_content.limits",
                c.limits,
                "Incomplete capture prevents absence claims.",
                "Inspect the public rendered page without signing in.",
                "Compare public DOM sections with the evidence register.",
            )
        if (
            len(p.title_declarations) > 1
            and len(set(p.title_declarations)) == 1
            and p.page_title
            and len(p.page_title) < 500
            and len(p.title_declarations) < 10
        ):
            add(
                "title_declarations",
                p.title_declarations,
                "Repeated identical title elements are redundant.",
                "Retain a single identical title element.",
                "Confirm one title in the response and rendered head.",
                True,
            )
        for key in ("page_title", "meta_description"):
            val = getattr(p, key)
            peers = values[key, normalize(val)]
            if (
                not val
                or len(peers) > 1
                or (
                    body
                    and not terms(val)
                    & terms(body + " " + " ".join(b["excerpt"] for b in headings))
                )
            ):
                add(
                    key,
                    {"value": val, "also_on": [u for u in peers if u != url]},
                    "Missing, shared or lexically distinct metadata needs a relevance check.",
                    "Verify the page purpose and whether a distinct summary is needed.",
                    "Compare rendered metadata with the main topic and sibling pages.",
                )
        if sum(b["tag"] == "h1" for b in headings) != 1 or any(
            int(b["tag"][1]) - int(a["tag"][1]) > 1 for a, b in pairwise(headings)
        ):
            add(
                "primary_content.sections",
                [(b["tag"], b["excerpt"]) for b in headings],
                "The extracted outline has an ambiguous main heading or skipped level.",
                "Check the document outline and component hierarchy.",
                "Inspect heading order in the accessibility tree.",
            )
        bad = [
            j
            for j, img in enumerate(p.images)
            if img.alt is None
            or normalize(img.alt) in {"image", "photo", "picture", "img"}
        ]
        if bad:
            add(
                "images",
                bad,
                "Missing or generic alternatives need a visual check.",
                "Describe informative images and use empty alt for decorative images.",
                "Compare the indexed images and their accessible names.",
            )
        checks = markup_checks(
            p, " ".join(b["excerpt"] for b in blocks) + " " + p.main_text
        )
        if checks and not c.incomplete:
            add(
                "structured_data_markup",
                checks,
                "Markup values could not be matched literally to primary copy.",
                "Check formatting, locale and visible equivalents before changing schema.",
                "Compare the referenced fields with rendered values.",
            )
        if not c.incomplete and headings and not body and not c.ctas:
            add(
                "primary_content.sections",
                "No distinct supporting blocks",
                "Only headings or repeated copy remained.",
                "Confirm whether the intended task needs supporting details.",
                "Check for interactive or alternative content before editing.",
            )
        dates = [
            (k, d)
            for k, d in c.dates
            if "modifi" in k.lower() or "publish" in k.lower()
        ]
        if dates and any(
            d[:10] > p.fetched_at.date().isoformat() and d[:4].isdigit()
            for k, d in dates
        ):
            add(
                "primary_content.dates",
                dates,
                "A declared date may be in the future.",
                "Confirm timezone and publishing schedule.",
                "Check the public byline and schema after publication.",
            )
        alignment = []
        heading_terms = terms(" ".join(b["excerpt"] for b in headings))
        body_terms = terms(body)
        cta_terms = terms(" ".join(c.ctas))
        indexed = [(b["ref"], terms(b["excerpt"])) for b in primary]
        normalized_body = normalize(body)
        for r in by_url[url]:
            q = r["query"]
            words = terms(q)
            markets = signals.get(normalize(q), {}).get("markets", [])
            hits = [ref for ref, vocab in indexed if words & vocab]
            target = r.get("intent", "unknown")
            actual = r.get("page_intent", "unknown")
            language = (c.language or "").lower().split("-")[0]
            scopes = [
                x
                for x in markets
                if language
                and x["language"].lower().split("-")[0] == language
                and x["confidence"] == "medium"
            ]
            conflicts = [
                x["ref"]
                for x in scopes
                if x["intent"] not in {"unknown", "mixed", actual}
                and actual not in {"unknown", "mixed"}
            ]
            state = (
                "insufficient"
                if c.incomplete or not body
                else "review topic coverage"
                if not hits
                else "review task mismatch"
                if conflicts
                or (
                    actual not in {"unknown", "mixed", target}
                    and target not in {"unknown", "mixed"}
                )
                else "topic overlap only"
            )
            alignment.append(
                {
                    "id": r.get("id"),
                    "query": q,
                    "gsc_indices": r.get("gsc_indices", []),
                    "metrics": r.get("gsc_total"),
                    "signals": markets,
                    "market_review_refs": conflicts,
                    "task": target,
                    "page_task": actual,
                    "assessment": state,
                    "matches": hits,
                    "heading_terms": sorted(words & heading_terms),
                    "entity_matches": [
                        e
                        for e in (r.get("entities") or [])
                        if normalize(e) in normalized_body
                    ],
                    "title_terms": sorted(words & terms(p.page_title or "")),
                    "cta_terms": sorted(words & cta_terms),
                    "unmatched": sorted(words - body_terms),
                }
            )
        output[url] = {
            "ref": f"crawl.pages[{i}]",
            "limits": c.limits,
            "template_candidates": template,
            "markup_review": checks,
            "public_amounts": amount_register(p, i),
            "issues": findings,
            "alignment": alignment,
            "dates": c.dates,
            "similar": [],
            "link_reviews": [],
        }
    for a, b in combinations(output, 2):
        x, y = fingerprints[a], fingerprints[b]
        if x and y and len(x & y) / len(x | y) >= 0.8:
            for u, v in [(a, b), (b, a)]:
                output[u]["similar"].append(
                    {"url": v, "five_word_jaccard": round(len(x & y) / len(x | y), 3)}
                )
    for page_index, p in pages:
        u = str(p.final_url)
        if (
            not p.link_evidence_complete
            or not p.primary_content
            or p.primary_content.incomplete
        ):
            continue
        linked = {str(link.url) for link in p.internal_links}
        excerpts = [(normalize(b["excerpt"]), b) for b in passages(p, page_index)]
        for v, row in output.items():
            if v == u or v in linked or row["limits"]:
                continue
            for m in row["alignment"]:
                if not m["metrics"] or len(terms(m["query"])) < 2:
                    continue
                match = next(
                    (
                        b
                        for value, b in excerpts
                        if " " + normalize(m["query"]) + " " in " " + value + " "
                    ),
                    None,
                )
                if match:
                    output[u]["link_reviews"].append(
                        {
                            "to": v,
                            "query": m["query"],
                            "excerpt": match["excerpt"],
                            "ref": match["ref"],
                            "id": m["id"],
                        }
                    )
                    break
    return output


def amount_register(page, index):
    """Index public amount wording only. Never turn adjacent text into a payment claim."""
    entries = []
    for block in passages(page, index):
        if block["role"] != "public amount" or len(block["excerpt"]) in {500, 2000}:
            continue
        exact = block["excerpt"]
        if exact not in page.main_text or page.http_status != 200:
            continue
        entries.append(
            {
                **block,
                "corroboration_ref": f"crawl.pages[{index}].main_text",
                "validation": "Supported",
                "scope": "literal public excerpt only, not a transaction or an authenticated price",
            }
        )
    return entries
