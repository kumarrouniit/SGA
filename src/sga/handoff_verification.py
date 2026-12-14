"""Recheck the observable acceptance criteria from a saved website handoff."""

import re
from dataclasses import dataclass, field
from statistics import median
from urllib.parse import urldefrag, urlsplit

from fastapi import HTTPException
from pydantic import BaseModel

from sga.automatic_sources import SourceUnavailable
from sga.crawler.schemas import CrawlRequest
from sga.report_summary import summarize
from sga.website_handoff import mobile_lab_metrics, specialist_checks


@dataclass
class HandoffRecheck:
    saved: dict
    urls: list[str]
    baselines: dict = field(default_factory=dict)
    keyword_pairs: list = field(default_factory=list)


class VerificationReport(BaseModel):
    status: str
    source_run_id: str
    handoff_verification: list[dict]


def verification_plan(report):
    digest = (
        summarize(report) if report.get("research") or report.get("performance") else {}
    )
    baselines, pairs = specialist_checks(digest) if digest else ({}, [])
    changes = report.get("broken_link_changes") or []
    return changes, baselines, pairs


def verification_urls(changes, keyword_pairs=()):
    return list(
        dict.fromkeys(
            [
                url
                for change in changes
                for url in (
                    (
                        change["candidate"]
                        if change.get("target_crawl_ref")
                        else change["url"]
                    ),
                    *(link["source"] for link in change["links"]),
                )
                if url
            ]
            + [url for pair in keyword_pairs for url in pair]
        )
    )


def _words(text):
    return " ".join(re.findall(r"\w+", (text or "").casefold()))


def _keyword_result(generic, regional, observations):
    pages = [observations.get(url) for url in (generic, regional)]
    if any(
        page is None or page.http_status != 200 or str(page.final_url) != url
        for url, page in zip((generic, regional), pages, strict=True)
    ):
        return (
            "unavailable",
            "Could not inspect both original service URLs at HTTP 200.",
        )
    fields = [
        (
            _words(page.page_title),
            _words(page.meta_description),
            [_words(h.text) for h in page.heading_elements if h.tag == "h1"],
        )
        for page in pages
    ]
    market = _words(
        urlsplit(regional).path.removeprefix(
            urlsplit(generic).path.rstrip("/") + "-in-"
        )
    )
    (
        (title, description, headings),
        (region_title, region_description, region_headings),
    ) = fields
    missing = []
    if not title or not region_title or title == region_title:
        missing.append("distinct page titles")
    if not description or not region_description or description == region_description:
        missing.append("distinct meta descriptions")
    if len(headings) != 1 or len(region_headings) != 1 or headings == region_headings:
        missing.append("one distinct H1 per page")
    if not market or not any(
        f" {market} " in f" {value} " for value in (region_title, *region_headings)
    ):
        missing.append(f"the market ({market}) in the regional title or H1")
    if missing:
        return "pending", "Still needed: " + "; ".join(missing) + "."
    return (
        "verified",
        "Distinct titles, descriptions and H1s with a regional market signal. Review copy, proof, search intent and rankings separately.",
    )


async def _performance_results(payload, request, measure):
    url = payload.saved["requested_url"]
    labels = {
        "tbt": "Mobile Total Blocking Time",
        "lcp": "Mobile Largest Contentful Paint",
    }
    samples = []
    reason = "Three comparable local Lighthouse mobile samples could not be collected."
    source = (
        payload.saved["report"]
        .get("source_status", {})
        .get("performance", {})
        .get("source")
    )
    if source == "Local Lighthouse mobile measurement" and measure:
        for _ in range(3):
            try:
                sample = await measure(url, request)
            except (SourceUnavailable, TimeoutError):
                break
            except HTTPException as exc:
                if exc.status_code in (401, 403):
                    raise
                break
            if sample.audited_urls != [url]:
                break
            samples.append(mobile_lab_metrics([m.model_dump() for m in sample.metrics]))
    else:
        reason = "The saved baseline is not a comparable local Lighthouse mobile measurement."
    for name, baseline in payload.baselines.items():
        values = [sample[name] for sample in samples if name in sample]
        if len(values) != 3:
            yield labels[name], url, ("unavailable", reason)
            continue
        current = median(values)
        yield (
            labels[name],
            url,
            (
                "verified" if current < baseline else "pending",
                (
                    f"Saved lab baseline {baseline:.0f} ms; new median {current:.0f} ms "
                    f"from three samples ({', '.join(f'{v:.0f}' for v in values)} ms). "
                    "Lab results vary. Navigation and enquiry behavior require manual testing."
                ),
            ),
        )


def _link_result(page, source, anchor, old, expected):
    if page is None or page.http_status != 200 or str(page.final_url) != source:
        return "unavailable", "Could not inspect the original source page at HTTP 200."
    targets = {
        urldefrag(str(link.url))[0]
        for link in page.internal_links
        if link.anchor_text == anchor
    }
    if expected and old in targets:
        return "pending", "The original anchor still points to the old URL."
    if not page.link_evidence_complete:
        return "unavailable", "The source page's HTML link evidence was incomplete."
    target = expected or old
    if target in targets:
        return "verified", "The anchor points directly to the expected URL."
    return (
        "pending",
        "The expected direct link was not found under the saved anchor text.",
    )


def _route_result(page, old, expected):
    if page is None:
        return "unavailable", "Could not collect a response for the old URL."
    if not expected:
        if (
            page.http_status == 200
            and not page.redirects
            and str(page.final_url) == old
        ):
            return "verified", "The original URL was restored to HTTP 200."
        return (
            "pending",
            "The original URL was not restored. Review any alternative destination manually.",
        )
    if (
        page.http_status == 200
        and str(page.final_url) == expected
        and len(page.redirects) == 1
        and page.redirects[0].status_code == 301
        and str(page.redirects[0].source_url) == old
        and str(page.redirects[0].destination_url) == expected
    ):
        return (
            "verified",
            "The old URL returned 301 and reached the expected HTTP 200 page in one hop.",
        )
    return "pending", (
        f"Expected one 301 hop to the replacement. Observed "
        f"{len(page.redirects)} hop(s), final HTTP {page.http_status} at {page.final_url}."
    )


async def verify_handoff(payload, request, crawl, measure=None):
    observations = {}
    for url in payload.urls:
        try:
            evidence = await crawl(
                CrawlRequest(url=url, max_pages=1, max_depth=0, fresh=True), request
            )
        except HTTPException as exc:
            if exc.status_code in (401, 403):
                raise
            continue
        observations[url] = next(
            (
                page
                for page in evidence.pages
                if str(page.requested_url or page.final_url) == url
            ),
            None,
        )

    rows = []

    def add(check, url, result):
        state, detail = result
        rows.append({"check": check, "url": url, "state": state, "detail": detail})

    for change in payload.saved["report"].get("broken_link_changes") or []:
        old, expected = change["url"], change["candidate"]
        if change.get("target_crawl_ref"):
            replacement_used = False
            for source, anchor in dict.fromkeys(
                (link["source"], link["anchor"]) for link in change["links"]
            ):
                page = observations.get(source)
                if (
                    page is None
                    or page.http_status != 200
                    or str(page.final_url) != source
                    or not page.link_evidence_complete
                ):
                    result = (
                        "unavailable",
                        "Could not collect complete HTML link evidence for the source page.",
                    )
                elif any(
                    urldefrag(str(link.url))[0] == old for link in page.internal_links
                ):
                    result = (
                        "pending",
                        "The source page still links to the broken URL.",
                    )
                elif expected and any(
                    urldefrag(str(link.url))[0] == expected
                    and link.anchor_text == anchor
                    for link in page.internal_links
                ):
                    replacement_used = True
                    result = (
                        "verified",
                        "The original link points directly to the replacement.",
                    )
                else:
                    result = (
                        "verified",
                        "The broken href is absent from the source page.",
                    )
                add(f"Source link · {anchor or '(no text)'}", source, result)
            if replacement_used:
                replacement = observations.get(expected)
                verified = (
                    replacement is not None
                    and replacement.http_status == 200
                    and str(replacement.final_url) == expected
                    and not replacement.redirects
                )
                add(
                    "Replacement HTTP 200",
                    expected,
                    (
                        "verified" if verified else "unavailable",
                        "The replacement responds directly at HTTP 200."
                        if verified
                        else "Could not verify a direct HTTP 200 response for the replacement.",
                    ),
                )
            continue
        route = _route_result(observations.get(old), old, expected)
        add("One-hop 301" if expected else "Restore URL", old, route)
        for source, anchor in dict.fromkeys(
            (link["source"], link["anchor"]) for link in change["links"]
        ):
            result = (
                (
                    "unavailable",
                    "The restoration must be verified before checking the link.",
                )
                if not expected and route[0] != "verified"
                else _link_result(
                    observations.get(source), source, anchor, old, expected
                )
            )
            add(f"Direct link · {anchor or '(no text)'}", source, result)
    if payload.baselines:
        async for check, url, result in _performance_results(payload, request, measure):
            add(check, url, result)
    for generic, regional in payload.keyword_pairs:
        add(
            "Keyword differentiation",
            f"{generic} ↔ {regional}",
            _keyword_result(generic, regional, observations),
        )
    return VerificationReport(
        status="completed"
        if all(row["state"] == "verified" for row in rows)
        else "partial",
        source_run_id=payload.saved["run_id"],
        handoff_verification=rows,
    )
