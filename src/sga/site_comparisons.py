"""Indexed comparisons over every collected page, independent of batch boundaries."""

import hashlib
import re
from collections import defaultdict
from urllib.parse import urlsplit, urlunsplit


def normalized_url(value):
    parts = urlsplit(str(value))
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), parts.path or "/", parts.query, "")
    )


def compare_site(crawl, modules):
    pages = {
        normalized_url(p.final_url): p
        for p in crawl.pages
        if 200 <= p.http_status < 300
    }
    groups = {
        name: defaultdict(set)
        for name in (
            "titles",
            "descriptions",
            "content",
            "passages",
            "anchors",
            "keywords",
        )
    }
    aliases = {url: url for url in pages}
    for page in crawl.pages:
        url = normalized_url(page.final_url)
        if not 200 <= page.http_status < 300:
            continue
        if page.requested_url:
            aliases[normalized_url(page.requested_url)] = url
        for redirect in page.redirects:
            aliases[normalized_url(redirect.source_url)] = url
    inbound = {url: set() for url in pages}
    outbound = {url: set() for url in pages}
    unresolved = defaultdict(set)
    link_count = 0
    for url, page in sorted(pages.items()):
        for name, text in [
            ("titles", page.page_title),
            ("descriptions", page.meta_description),
        ]:
            if text:
                groups[name][" ".join(text.casefold().split())].add(url)
        if page.main_content_available and page.main_text.strip():
            digest = hashlib.sha256(
                " ".join(page.main_text.split()).encode()
            ).hexdigest()
            groups["content"][digest].add(url)
        if page.content_blocks_available:
            for block in page.content_blocks:
                groups["passages"][block.fingerprint].add(url)
        if not page.link_evidence_available:
            continue
        for link in page.internal_links:
            target = normalized_url(link.url)
            target = aliases.get(target, target)
            link_count += 1
            outbound[url].add(target)
            if target in inbound:
                inbound[target].add(url)
            else:
                unresolved[target].add(url)
            anchor = " ".join(link.anchor_text.casefold().split())
            if anchor and anchor not in {
                "click here",
                "read more",
                "learn more",
                "here",
            }:
                groups["anchors"][anchor].add(target)
    # Batch keyword candidates carry actual observed page associations. Union them
    # globally, including terms selected in a different batch.
    for batch in modules.get("keywords", {}).get("batches", []):
        for candidate in batch.get("keywords", []):
            term = (
                candidate.get("normalized_keyword") or candidate["keyword"].casefold()
            )
            groups["keywords"][term].update(
                normalized_url(url)
                for url in candidate.get("page_urls", [])
                if normalized_url(url) in pages
            )
    # Look up every retained keyword against every page, so a term selected in
    # one batch can still match pages in all other batches.
    texts = {
        url: " ".join(
            re.findall(
                r"\w+",
                f"{page.page_title or ''} {' '.join(page.headings)} {page.main_text}".casefold(),
            )
        )
        for url, page in pages.items()
    }
    token_pages = defaultdict(set)
    for url, text in texts.items():
        for token in set(text.split()):
            token_pages[token].add(url)
    for term in groups["keywords"]:
        tokens = re.findall(r"\w+", term.casefold())
        if not tokens:
            continue
        matches = set.intersection(*(token_pages[token] for token in tokens))
        phrase = " ".join(tokens)
        groups["keywords"][term].update(
            url for url in matches if f" {phrase} " in f" {texts[url]} "
        )
    findings = []

    def add(module, rule, title, urls, observation, recommendation):
        if module not in modules:
            return
        urls = sorted(urls)
        identity = rule + "|" + observation + "|" + "|".join(urls)
        findings.append(
            {
                "module": module,
                "finding_id": "SITE-"
                + hashlib.sha256(identity.encode()).hexdigest()[:16],
                "rule_id": rule,
                "title": title,
                "priority": "low",
                "status": "observed",
                "affected_url": urls[0] if urls else crawl.requested_url,
                "affected_urls": urls,
                "description": observation,
                "recommendation": recommendation,
                "comparison_scope": "all_collected_pages",
                "evidence": {"page_urls": urls},
                "limitations": [
                    "Observed crawl evidence only; no ranking loss or automatic site change is inferred."
                ],
            }
        )

    for name, module, title in [
        ("titles", "technical", "Duplicate page titles across the website"),
        ("descriptions", "technical", "Duplicate meta descriptions across the website"),
        ("content", "content", "Identical extracted content across the website"),
        ("passages", "content", "Repeated passage across the website"),
    ]:
        for key, urls in sorted(groups[name].items()):
            if len(urls) > 1:
                add(
                    module,
                    "SITE_" + name.upper(),
                    title,
                    urls,
                    f"{len(urls)} collected pages share this {name} value: {key}",
                    "Review the pages together and preserve distinct page purposes before proposing changes.",
                )
    for anchor, targets in sorted(groups["anchors"].items()):
        if len(targets) > 1:
            add(
                "links",
                "SITE_AMBIGUOUS_ANCHOR",
                "Anchor label points to multiple destinations across the website",
                targets,
                f"Anchor {anchor!r} points to {len(targets)} distinct destinations.",
                "Review whether anchor labels distinguish the destination topics clearly.",
            )
    for term, urls in sorted(groups["keywords"].items()):
        if len(urls) > 1:
            add(
                "keywords",
                "SITE_KEYWORD_OVERLAP",
                "Keyword appears on multiple pages across the website",
                urls,
                f"Observed keyword {term!r} appears on {len(urls)} collected pages.",
                "Compare page purpose and obtain query-to-page performance data before treating overlap as ranking cannibalization.",
            )
    entry = normalized_url(crawl.requested_url)
    entry = aliases.get(entry, entry)
    for url, sources in sorted(inbound.items()):
        if not sources and url != entry:
            add(
                "links",
                "SITE_ORPHAN_CANDIDATE",
                "No incoming link observed across the collected website",
                [url],
                "No successfully extracted internal link from any collected page points to this URL.",
                "Review navigation and relevant source pages. This is an orphan candidate because uncrawled or unextracted links may exist.",
            )
    return {
        "scope": "all_collected_pages",
        "input_page_responses": len(crawl.pages),
        "non_successful_responses": sum(
            not 200 <= p.http_status < 300 for p in crawl.pages
        ),
        "duplicate_successful_responses": sum(
            200 <= p.http_status < 300 for p in crawl.pages
        )
        - len(pages),
        "pages_compared": len(pages),
        "internal_links_examined": link_count,
        "graph": [
            {
                "url": url,
                "incoming_sources": sorted(inbound[url]),
                "outgoing_destinations": sorted(outbound[url]),
            }
            for url in sorted(pages)
        ],
        "uncollected_destinations": [
            {"url": url, "source_urls": sorted(sources)}
            for url, sources in sorted(unresolved.items())
        ],
        "findings": findings,
        "limitations": [
            "Keyword comparisons cover observed candidates retained by each specialist batch; they do not measure search demand or rankings.",
            "Content comparison covers identical extracted text and available paragraph fingerprints; it does not establish semantic equivalence.",
            "Link graph coverage depends on successful link extraction and the crawler limits.",
        ],
    }
