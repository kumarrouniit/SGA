"""Negative and positive witnesses read directly from supplied fields.

No imports from the audit, extractor, policy matcher or investigation engine.
Authority and source digests remain the responsibility of the locked ledger.
"""

import re
from datetime import timedelta
from urllib.parse import urldefrag, urljoin, urlsplit

from pydantic import AnyHttpUrl

from .contracts import require


def raw_tokens(page):
    values = (
        [r.content for r in page.meta_robots_declarations]
        if page.meta_robots_declarations is not None
        else page.meta_robots
    )
    words = set(re.split(r"[,\s]+", " ".join(values).casefold()))
    for line in page.x_robots_tags or ():
        applies = True
        for entry in line.lower().split(","):
            token = entry.strip()
            if ":" in token:
                agent, token = map(str.strip, token.split(":", 1))
                if agent in (
                    "unavailable_after",
                    "max-image-preview",
                    "max-video-preview",
                    "max-snippet",
                ):
                    continue
                applies = agent == "googlebot"
            if applies:
                words.add(token)
    return words


def html_targets(page):
    for href in page.canonical_declarations:
        try:
            dest = urldefrag(urljoin(str(page.final_url), href.strip()))[0]
            parsed = urlsplit(dest)
            require(href.strip() and parsed.username is None, "invalid href")
            target = str(AnyHttpUrl(dest))
        except ValueError:
            target = "invalid"
        yield target


def corroborate(crawl, rows, now):
    require(len(rows) == len(crawl.pages) + len(crawl.failures), "missing observation")
    pages = {f"pages[{i}]": p for i, p in enumerate(crawl.pages)}
    known = {
        f"{name}[{i}]"
        for name in ("pages", "failures", "page_attempts", "robots_evidence")
        for i in range(len(getattr(crawl, name)))
    }
    for i, x in enumerate(rows):
        require(
            x.ref in x.evidence
            and set(x.evidence) <= known
            and x.selected == "unknown",
            "attribution",
        )
        if i >= len(pages):
            f = crawl.failures[i - len(pages)]
            require(
                x.ref == f"failures[{i - len(pages)}]"
                and x.url == str(f.final_url or AnyHttpUrl(f.url))
                and x.observed == crawl.completed_at,
                "failure source",
            )
            if f.code != "http_error" or not f.http_status:
                require(
                    x.indexability in ("insufficient", "conflicting")
                    and x.basis == "unresolved",
                    "transport claim",
                )
            continue
        p = crawl.pages[i]
        require(
            x.ref == f"pages[{i}]"
            and x.url == str(p.final_url)
            and x.observed == p.fetched_at
            and p.fetched_at <= now,
            "subject",
        )
        raw = tuple(html_targets(p))
        require(raw == x.declared[: len(raw)], "html witness")
        tokens = raw_tokens(p)
        excluded = bool(tokens & {"noindex", "none"})
        require(("noindex" in x.directives) == excluded, "directive witness")
        stale = now - p.fetched_at > timedelta(days=7)
        conflict = excluded and bool(tokens & {"index", "all"})
        if (
            stale
            or conflict
            or x.access == "conflict"
            or len([v for v in crawl.pages if v.final_url == p.final_url]) > 1
        ):
            require(
                x.basis == "unresolved"
                and x.indexability in ("insufficient", "conflicting"),
                "missing uncertainty",
            )
        if x.target == "unobserved":
            require(
                len(set(x.declared)) == 1
                and not any(
                    str(v.final_url) == x.declared[0]
                    or any(str(h.source_url) == x.declared[0] for h in v.redirects)
                    for v in crawl.pages
                ),
                "hidden target",
            )
        if x.indexability == "technically indexable":
            origin = urlsplit(x.url)
            require(
                not excluded
                and x.access == "allow"
                and p.http_status == 200
                and not stale
                and p.indexability_declarations_complete
                and any(
                    r.url == f"{origin.scheme}://{origin.netloc}/robots.txt"
                    and r.http_status == 200
                    and timedelta(0) <= now - r.captured_at <= timedelta(days=7)
                    and f"robots_evidence[{j}]" in x.evidence
                    for j, r in enumerate(crawl.robots_evidence)
                ),
                "unsubstantiated eligibility",
            )
        if x.indexability == "explicitly non-indexable":
            require(
                p.http_status in (404, 410) or (p.http_status == 200 and excluded),
                "unsubstantiated exclusion",
            )
        if (
            x.indexability in ("insufficient", "conflicting")
            or x.target
            in (
                "conflict",
                "invalid",
                "unobserved",
                "canonical cycle",
                "canonical chain",
            )
            and p.http_status == 200
        ):
            require(x.basis == "unresolved", "unsupported certainty")
        require(
            len(x.redirect_types) == len(p.redirects)
            and all(
                (kind == "temporary") == (hop.status_code in (302, 307))
                for kind, hop in zip(x.redirect_types, p.redirects, strict=True)
            ),
            "redirect type",
        )
        if x.canonical_path:
            require(
                x.canonical_path[0] == x.url
                and len(x.canonical_path) <= len(pages) + 1,
                "path origin",
            )
            for left, right in zip(
                x.canonical_path[:-1], x.canonical_path[1:], strict=True
            ):
                require(
                    any(
                        ref in x.evidence
                        and str(page.final_url) == left
                        and (
                            right in set(html_targets(page))
                            or (
                                not page.canonical_declarations
                                and (
                                    str(page.canonical_url) == right
                                    or any(
                                        right in line
                                        for line in page.canonical_link_headers or ()
                                    )
                                    or any(
                                        right == urljoin(left, v)
                                        for line in page.canonical_link_headers or ()
                                        for v in re.findall(r"<([^>]+)>", line)
                                    )
                                )
                            )
                        )
                        for ref, page in pages.items()
                    ),
                    "path witness",
                )
        if (
            x.target in ("canonical cycle", "canonical chain")
            or len(x.canonical_path) > 2
        ):
            require(
                len(x.canonical_path) > 2
                and x.target
                == (
                    "canonical cycle"
                    if len(set(x.canonical_path)) < len(x.canonical_path)
                    else "canonical chain"
                ),
                "path classification",
            )
        if x.target.startswith("cross"):
            require(
                any(
                    v.ref in x.evidence
                    and v.url == x.declared[0]
                    and x.target.endswith(" / " + v.response)
                    for v in rows
                ),
                "target evidence",
            )
        high = x.basis != "unresolved" and (
            p.http_status in (404, 410) or excluded or "non-indexable" in x.target
        )
        require(
            (x.severity == "high") == high
            and (
                not high
                or x.rationale
                == "Exclusion may be intentional. Confirm page purpose first."
            )
            and (x.basis != "unresolved" or x.severity == "medium")
            and (
                x.severity != "medium"
                or x.rationale == "Incomplete or divergent signals warrant review."
            )
            and (x.severity != "info" or x.condition == "response assessed"),
            "severity basis",
        )
        require(
            not re.search(
                r"revenue|sales|conversion|ranking|traffic|guarantee",
                f"{x.impact} {x.rationale} {x.check} {x.condition}",
                re.IGNORECASE,
            ),
            "business promotion",
        )


def verify_actions(rows, reviews):
    sources = {r.ref: r for r in rows if r.severity != "info"}
    require(
        [a.priority for a in reviews] == sorted(a.priority for a in reviews), "order"
    )
    for action in reviews:
        x = sources.pop(action.finding, None)
        require(
            x
            and action.dependencies == x.evidence
            and action.approval_required
            and action.disposition == "manual_review"
            and action.business_priority == "provisional",
            "unlinked action",
        )
        require(
            action.action == x.check + " before proposing changes"
            and action.technical_impact == x.impact
            and action.confidence == x.basis
            and action.verification,
            "unsupported remedy",
        )
        require(
            (action.priority == 1) == (x.severity == "high")
            and (action.priority != 3 or x.basis == "inferred")
            and (action.priority == 3 or action.reason == x.rationale),
            "unsupported priority",
        )
        require(
            not re.search(
                "revenue|sales|conversion|ranking|traffic|guarantee",
                action.model_dump_json(),
                re.IGNORECASE,
            ),
            "commercial claim",
        )
    require(not sources, "missing review")
