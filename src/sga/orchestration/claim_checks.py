"""Negative and positive witnesses read directly from supplied fields.

No imports from the audit, extractor, policy matcher or investigation engine.
Authority and source digests remain the responsibility of the locked ledger.
"""

import re
from datetime import timedelta
from fnmatch import fnmatchcase
from urllib.parse import quote, urldefrag, urljoin, urlsplit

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


def _path_bytes(value):
    # Compare escaped octets without decoding reserved delimiters.
    def octet(match):
        char = chr(int(match[1], 16))
        return char if re.fullmatch(r"[A-Za-z0-9._~-]", char) else match[0].upper()

    return re.sub(r"%([0-9a-fA-F]{2})", octet, quote(value, safe="/:?#@!$&'()*+,;=%"))


def _google_access(text, location):
    """Independent replay from raw groups. Only '*' and a final '$' are operators."""
    target = _path_bytes(
        (location.path or "/") + ("?" + location.query if location.query else "")
    )
    groups = {1: [], 2: []}
    group = 0
    rules_started = False
    has_agent = False
    specific = False
    for raw in text.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        key, sep, path = line.partition(":")
        key = key.strip().casefold()
        path = path.strip()
        if not sep or key not in {
            "allow",
            "disallow",
            "sitemap",
            "request-rate",
            "crawl-delay",
            "content-signal",
            "user-agent",
        }:
            return "invalid"
        if key == "user-agent":
            if not path:
                return "invalid"
            if rules_started:
                group = 0
            rules_started = False
            has_agent = True
            token = path.lower().removesuffix("*")
            product, slash, version = token.partition("/")
            if product == "googlebot" and (
                not slash
                or (
                    not path.endswith("*")
                    and all(
                        part.isascii() and part.isdigit() for part in version.split(".")
                    )
                )
            ):
                group = 2
                specific = True
            elif path == "*":
                group = max(group, 1)
        elif key in {"allow", "disallow"}:
            if not has_agent:
                return "invalid"
            rules_started = True
            if group and path:
                groups[group].append((path, key))
    matches = [(-1, "allow")]
    for raw_path, action in groups[2 if specific else 1]:
        path = _path_bytes(raw_path)
        pattern = path.removesuffix("$").replace("?", "[?]")
        if fnmatchcase(target, pattern if path.endswith("$") else pattern + "*"):
            weight = len(
                re.sub(r"%[0-9A-F]{2}", "_", path.removesuffix("$").replace("*", ""))
            )
            matches.append((weight, action))
    # Alphabetical tie break puts allow first.
    return min(matches, key=lambda pair: (-pair[0], pair[1]))[1]


def _policy_witness(crawl, x, now):
    location = urlsplit(x.url)
    origin = f"{location.scheme}://{location.netloc}/robots.txt"
    conclusions = set()
    for i, r in enumerate(crawl.robots_evidence):
        if str(AnyHttpUrl(r.url)) != origin:
            continue
        require(
            f"robots_evidence[{i}]" in x.evidence and r.captured_at <= now,
            "policy provenance",
        )
        if now - r.captured_at > timedelta(days=7):
            conclusions.add("stale")
        elif r.http_status != 200 or str(AnyHttpUrl(r.final_url)) != origin:
            conclusions.add("unavailable")
        else:
            conclusions.add(_google_access(r.content, location))
    expected = (
        "conflict" if len(conclusions) > 1 else next(iter(conclusions), "unknown")
    )
    require(x.access == expected, "policy semantics")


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
        _policy_witness(crawl, x, now)
        if i < len(pages):
            require(
                x.response == str(crawl.pages[i].http_status), "HTTP source mismatch"
            )
        else:
            source = crawl.failures[i - len(pages)]
            status = (
                str(source.http_status)
                if source.code == "http_error" and source.http_status
                else source.code
            )
            require(x.response == status, "failure status mismatch")
        if x.response == "429":
            require(
                x.indexability in ("insufficient", "conflicting")
                and x.basis == "unresolved"
                and "Retry-After" in x.check,
                "rate limit witness",
            )
        if x.response == "403":
            page = crawl.pages[i] if i < len(pages) else None
            if (
                now - x.observed <= timedelta(days=7)
                and x.access != "conflict"
                and sum(row.url == x.url for row in rows) == 1
                and not any(
                    str(h.source_url) == x.url for p in crawl.pages for h in p.redirects
                )
                and (
                    page is None
                    or (
                        not page.redirects
                        and str(page.requested_url or page.final_url) == x.url
                        and not page.x_robots_tags
                        and not page.meta_robots
                        and not page.meta_robots_declarations
                    )
                )
            ):
                require(
                    x.indexability == "explicitly non-indexable", "denial consequence"
                )
            require(
                x.indexability
                in ("explicitly non-indexable", "insufficient", "conflicting")
                and "authorization" in x.check
                and "Retry-After" not in x.check,
                "forbidden witness",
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
        require(
            set(x.directives) & {"index", "all", "none"}
            == tokens & {"index", "all", "none"},
            "permissive directive witness",
        )
        if excluded and p.http_status == 200:
            require(
                x.effective_noindex
                == ("conditional" if x.access == "allow" else "unverified"),
                "effective directive witness",
            )
        stale = now - p.fetched_at > timedelta(days=7)
        conflict = excluded and bool(tokens & {"index", "all"})
        if excluded and p.http_status == 200 and x.access != "allow":
            require(
                x.indexability
                in ("potentially restricted", "conflicting", "insufficient")
                and x.basis == "unresolved",
                "unobservable exclusion",
            )
        if p.http_status == 200 and x.access == "disallow":
            require(
                x.indexability
                in ("potentially restricted", "conflicting", "insufficient")
                and x.severity != "info",
                "blocked source",
            )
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
                p.http_status in (403, 404, 410)
                or (p.http_status == 200 and excluded and x.access == "allow"),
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
            p.http_status in (403, 404, 410)
            or (p.http_status == 200 and excluded)
            or "non-indexable" in x.target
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
