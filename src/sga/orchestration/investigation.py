"""Bounded analysis of a registered technical observation. No acquisition."""

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import AnyHttpUrl, BaseModel, ConfigDict

from sga.crawler.robots import RobotsPolicy
from sga.crawler.service import _robots_sitemap_locations, _validate_robots_content
from sga.technical_audit.engine import HTTP_REVIEW, _unique_pages
from sga.technical_audit.indexability import (
    _canonical_declarations,
    _robots,
    audit_indexability,
)

from . import contracts as c
from .adapters import host
from .decision_context import Decision, check_decisions, decisions, summary

OBJECTIVE = "technical seo indexability and canonical investigation"


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Investigation(Model):
    objective: Literal["technical seo indexability and canonical investigation"] = (
        OBJECTIVE
    )
    scope: c.Scope
    workflow: UUID
    source: c.Hash
    artifact: c.Hash
    registered: datetime
    inventory: tuple[str, ...]
    population: Literal[
        "incomplete", "supplied observations only", "complete as supplied"
    ] = "supplied observations only"
    agent: Literal["Googlebot"] = "Googlebot"
    days: Literal[7] = 7
    page_limit: Literal[10] = 10
    dimensions: tuple[
        Literal["access"],
        Literal["http"],
        Literal["indexability"],
        Literal["canonical"],
    ] = ("access", "http", "indexability", "canonical")
    provenance: Literal["synthetic_fixture"] = "synthetic_fixture"


class Finding(Model):
    ref: str
    url: str
    observed: datetime | None
    evidence: tuple[str, ...]
    access: Literal[
        "allow", "disallow", "invalid", "stale", "unavailable", "conflict", "unknown"
    ]
    policy_dates: tuple[datetime, ...]
    sitemaps: int
    response: str
    chain: tuple[str, ...]
    directives: tuple[str, ...]
    indexability: Literal[
        "technically indexable",
        "explicitly non-indexable",
        "potentially restricted",
        "conflicting",
        "insufficient",
    ]
    declared: tuple[str, ...]
    target: str
    canonical_path: tuple[str, ...] = ()
    redirect_types: tuple[Literal["temporary", "permanent"], ...] = ()
    selected: Literal["unknown"] = "unknown"
    condition: str
    basis: Literal["observed", "inferred", "unresolved"]
    severity: Literal["high", "medium", "info"]
    rationale: str
    limitation: str
    impact: str
    check: str

    @property
    def effective_noindex(self) -> Literal["conditional", "unverified", "not observed"]:
        """Keep the observed conflict separate from Google's conditional interpretation."""
        if self.response != "200" or "noindex" not in self.directives:
            return "not observed"
        return "conditional" if self.access == "allow" else "unverified"


class Review(Model):
    finding: str
    priority: Literal[1, 2, 3]
    business_priority: Literal["provisional"] = "provisional"
    confidence: Literal["observed", "inferred", "unresolved"]
    technical_impact: str
    action: str
    reason: str
    benefit: str
    dependencies: tuple[str, ...]
    risk: str
    assumption: str
    verification: str
    complexity: Literal["unknown"] = "unknown"
    disposition: Literal["manual_review"] = "manual_review"
    approval_required: Literal[True] = True


class Report(Model):
    investigation: Investigation
    findings: tuple[Finding, ...]
    reviews: tuple[Review, ...]
    coverage: Literal["partial", "satisfied"]
    verification: Literal["checked"]
    markdown: str
    decisions: tuple[Decision, ...] = ()


def url(value):
    raw = str(value)
    c.require(
        len(raw) <= 2048
        and not any(ch.isspace() or ch in "\\<>`#" or ord(ch) < 32 for ch in raw)
        and "@" not in urlsplit(raw).netloc,
        "unsafe URL",
    )
    host(raw)
    return str(AnyHttpUrl(raw))


def validate(crawl, scope, at):
    c.require(
        crawl
        and 0 < len(crawl.pages) <= 10
        and len(crawl.failures) <= 20
        and len(crawl.page_attempts) <= 40
        and len(crawl.robots_attempts) <= 20,
        "inventory",
    )

    def scoped(value):
        c.require(host(url(value)) in scope.hosts, "scope")

    scoped(crawl.requested_url)
    c.require(crawl.completed_at and crawl.completed_at <= at, "crawl clock")
    for value in (*crawl.sitemap_urls, *crawl.site_discovery_urls):
        scoped(value)
    stamps = [p.fetched_at for p in crawl.pages] + [
        r.captured_at for r in crawl.robots_evidence
    ]
    if scope.window:
        c.require(
            scope.window.end <= at
            and all(scope.window.start <= t <= scope.window.end for t in stamps),
            "outside authorized interval",
        )
    for doc in crawl.sitemap_documents:
        scoped(doc.url)
        for value in (*doc.page_urls, *doc.child_sitemaps):
            scoped(value)
        c.require(doc.captured_at.tzinfo and doc.captured_at <= at, "sitemap clock")
    for p in crawl.pages:
        scoped(p.final_url)
        scoped(p.requested_url or p.final_url)
        c.require(p.fetched_at <= crawl.completed_at <= at, "clock")
        for hop in p.redirects:
            scoped(hop.source_url)
            scoped(hop.destination_url)
        for row in _canonical_declarations(p):
            if row["resolved_target"]:
                url(row["resolved_target"])
    for x in (
        *crawl.failures,
        *crawl.robots_evidence,
        *crawl.page_attempts,
        *crawl.robots_attempts,
    ):
        scoped(x.url)
        if getattr(x, "final_url", None):
            scoped(x.final_url)
    for r in crawl.robots_evidence:
        c.require(r.captured_at.tzinfo and r.captured_at <= at, "robots clock")


def access(crawl, u, now, refs):
    origin = urlsplit(u)
    policies = set()
    maps = set()
    for i, r in enumerate(crawl.robots_evidence):
        if url(r.url) != f"{origin.scheme}://{origin.netloc}/robots.txt":
            continue
        refs.append(f"robots_evidence[{i}]")
        if now - r.captured_at > timedelta(days=7):
            policies.add("stale")
        elif url(r.final_url) != url(r.url) or r.http_status != 200:
            policies.add("unavailable")
        else:
            try:
                _validate_robots_content(r.content)
                maps.update(_robots_sitemap_locations(r.content))
                policies.add(
                    "allow"
                    if RobotsPolicy(r.content).can_fetch("Googlebot", u)
                    else "disallow"
                )
            except ValueError:
                policies.add("invalid")
    return ("conflict" if len(policies) > 1 else next(iter(policies), "unknown")), len(
        maps
    )


def trace(p):
    current = url(p.requested_url or p.final_url)
    seen = {current}
    chain = []
    for hop in p.redirects:
        src, dst = url(hop.source_url), url(hop.destination_url)
        chain.append(f"{src} {hop.status_code} → {dst}")
        if src != current:
            return chain, "broken chain"
        if dst in seen:
            return chain, "loop"
        seen.add(dst)
        current = dst
    return chain, (
        "destination missing"
        if current != url(p.final_url) or 300 <= p.http_status < 400
        else ""
    )


def directives(p):
    tokens = _robots(p)[1]
    # Meta directives may also be whitespace separated.
    for row in _robots(p)[0]:
        if "HTML" in row["source"]:
            tokens.update(row["value"].casefold().replace(",", " ").split())
    if "none" in tokens:
        tokens.add("noindex")
    return tokens


def observations(crawl, now):
    rows = []
    for i, p in enumerate(crawl.pages):
        chain, gap = trace(p)
        rows.append(
            (
                f"pages[{i}]",
                url(p.final_url),
                p.fetched_at,
                str(p.http_status),
                chain,
                gap,
                p,
            )
        )
    for i, f in enumerate(crawl.failures):
        status = (
            str(f.http_status) if f.code == "http_error" and f.http_status else f.code
        )
        rows.append(
            (
                f"failures[{i}]",
                url(f.final_url or f.url),
                crawl.completed_at,
                status,
                [],
                f.code if not status.isdigit() else "",
                None,
            )
        )
    by_url = defaultdict(list)
    redirects = defaultdict(list)
    for ref, u, _, _, _, _, p in rows:
        by_url[u].append(ref)
        if p:
            for hop in p.redirects:
                redirects[url(hop.source_url)].append(ref)
    # Distinct destinations for the same observed hop invalidate both traces.
    branches = defaultdict(set)
    for page in crawl.pages:
        for hop in page.redirects:
            branches[url(hop.source_url)].add(url(hop.destination_url))
    facts = {}
    for ref, u, t, status, chain, gap, p in rows:
        refs = [ref]
        policy, maps = access(crawl, u, now, refs)
        rules = directives(p) if p else set()
        flags = tuple(
            sorted(rules & {"index", "noindex", "none", "all", "nofollow", "follow"})
        )
        if (
            p
            and not gap
            and any(
                "unavailable_after" in row["value"].casefold() for row in _robots(p)[0]
            )
        ):
            gap = "time-dependent directive"
        if p:
            for hop in p.redirects:
                source = url(hop.source_url)
                if len(branches[source]) > 1 or by_url[source]:
                    gap = "conflict" if gap != "loop" else gap
                    refs.extend(redirects[source] + by_url[source])
        if now - t > timedelta(days=7):
            gap = "stale"
        if (
            len(by_url[u]) > 1
            or redirects[u]
            or policy == "conflict"
            or ("noindex" in rules and rules & {"index", "all"})
        ):
            gap = "conflict" if gap != "loop" else gap
            refs.extend(by_url[u] + redirects[u])
        if gap:
            state = "conflicting" if gap == "conflict" else "insufficient"
        elif status in ("403", "404", "410") or (
            status == "200" and policy == "allow" and "noindex" in rules
        ):
            state = "explicitly non-indexable"
        elif status != "200" or not p.indexability_declarations_complete:
            state = "insufficient"
        elif policy == "disallow":
            state = "potentially restricted"
        elif policy != "allow":
            state = "insufficient"
        else:
            state = "technically indexable"
        for j, a in enumerate(crawl.page_attempts):
            if url(a.url) == u and a.exception_type:
                refs.append(f"page_attempts[{j}]")
                chain.append(
                    f"attempt {a.retry_count} {a.exception_type} after {a.last_completed_stage or 'unknown stage'}"
                )
        facts[ref] = (refs, policy, maps, flags, state, gap)
    edges = {}
    for key, address, _, code, _, _, page in rows:
        if (
            page
            and code == "200"
            and page.indexability_declarations_complete
            and not facts[key][-1]
        ):
            links = {d["resolved_target"] for d in _canonical_declarations(page)}
            if len(links) == 1 and None not in links:
                edges[address] = url(links.pop())
    for ref, u, t, status, chain, _, p in rows:
        original, policy, maps, flags, state, gap = facts[ref]
        refs = list(original)
        declared = (
            tuple(
                url(d["resolved_target"]) if d["resolved_target"] else "invalid"
                for d in _canonical_declarations(p)
            )
            if p
            else ()
        )
        target = "absent" if p and p.indexability_declarations_complete else "unknown"
        if len(set(declared)) > 1:
            target = "conflict"
        elif declared:
            dst = declared[0]
            matched = by_url[dst] + redirects[dst]
            refs.extend(matched)
            if dst == "invalid":
                target = "invalid"
            elif len(matched) > 1:
                target = "conflict"
            elif redirects[dst]:
                refs.extend(facts[matched[0]][0])
                target = (
                    "redirect via "
                    + matched[0]
                    + " ("
                    + (facts[matched[0]][5] or facts[matched[0]][4])
                    + ")"
                )
            elif not matched:
                target = "unobserved"
            else:
                other = matched[0]
                refs.extend(facts[other][0])
                target = (
                    ("self" if dst == u else "cross")
                    + " / "
                    + facts[other][4]
                    + " / "
                    + next(x[3] for x in rows if x[0] == other)
                )
        path = [u]
        while path[-1] in edges:
            successor = edges[path[-1]]
            if successor == path[-1]:
                break
            path.append(successor)
            refs.extend(by_url[successor] + redirects[successor])
            if successor in path[:-1]:
                target = "canonical cycle"
                break
            if len(path) > 2:
                target = "canonical chain"
        problem = gap or (
            "incomplete extraction"
            if p and status == "200" and not p.indexability_declarations_complete
            else ""
        )
        if (
            not problem
            and status == "200"
            and policy == "disallow"
            and "noindex" in flags
        ):
            problem = "Googlebot blocked. Declared noindex visibility unverified"
        if not problem and (
            policy not in ("allow", "disallow") or state == "insufficient"
        ):
            problem = "access or response uncertain"
        if (
            not problem
            and status == "200"
            and (
                target
                in (
                    "unknown",
                    "unobserved",
                    "conflict",
                    "invalid",
                    "canonical cycle",
                    "canonical chain",
                )
                or any(
                    s in target
                    for s in ("insufficient", "conflicting", "restricted", "redirect")
                )
            )
        ):
            problem = "canonical requires evidence"
        if target.startswith("canonical "):
            problem = target + " requires owner review"
        defect = len(set(declared)) > 1 and "invalid" not in declared
        adverse = (
            status in ("404", "410")
            or "non-indexable" in target
            or state == "explicitly non-indexable"
        )
        condition = problem or (
            "canonical points to an excluded destination"
            if target.startswith("cross") and "non-indexable" in target
            else "duplicate canonical"
            if len(declared) > 1
            else "canonical review"
            if target.startswith("cross")
            else "access restricted"
            if policy == "disallow"
            else "exclusion observed"
            if adverse
            else "response assessed"
        )
        severity = (
            "high"
            if adverse and not problem
            else "medium"
            if problem or condition != "response assessed"
            else "info"
        )
        reason = (
            "Exclusion may be intentional. Confirm page purpose first."
            if severity == "high"
            else "Incomplete or divergent signals warrant review."
            if severity == "medium"
            else "No urgent exclusion signal in this response."
        )
        check = (
            "Recheck each hop and final HTTP status"
            if chain or status != "200"
            else "Compare robots policy, response headers and HTML directives"
        )
        if target.startswith("canonical "):
            check = "Confirm one preferred destination across the declared path and check its final response, access and directives"
        elif policy == "disallow":
            check = "Review Googlebot path rules and confirm the intended crawl restriction before requesting any new crawl"
        elif policy != "allow":
            check = (
                "Obtain fresh origin-specific robots evidence before requesting a crawl"
            )
        elif target.startswith("cross") and adverse:
            check = "Confirm which URL should consolidate signals, then inspect the target status and directives before changing the declaration"
        elif target.startswith("redirect"):
            check = "Trace the declared destination to its terminal response and compare it with the owner-approved preferred URL"
        elif declared:
            check += " and verify each declared target with authorized evidence"
        if status in ("403", "429"):
            check = HTTP_REVIEW[int(status)][1]
            if not gap:
                condition = "access denied" if status == "403" else "rate limited"
        elif status == "200" and "noindex" in flags and policy == "disallow":
            check = "Confirm intended access and whether Googlebot can observe noindex without exposing private content"
        yield Finding(
            ref=ref,
            url=u,
            observed=t,
            evidence=tuple(dict.fromkeys(refs)),
            access=policy,
            policy_dates=tuple(
                r.captured_at
                for i, r in enumerate(crawl.robots_evidence)
                if f"robots_evidence[{i}]" in original
            ),
            sitemaps=maps,
            response=status,
            chain=tuple(chain),
            directives=flags,
            indexability=state,
            declared=declared,
            target=target,
            canonical_path=tuple(path) if len(path) > 1 else (),
            redirect_types=tuple(
                "permanent" if h.status_code in (301, 308) else "temporary"
                for h in p.redirects
            )
            if p
            else (),
            condition="conflicting declarations" if defect else condition,
            basis="unresolved" if problem else "observed" if adverse else "inferred",
            severity=severity,
            rationale=reason,
            limitation=problem or "Preferred destination and actual indexing unknown",
            impact="Discovery or consolidation may be impaired"
            if severity != "info"
            else "Eligibility alone cannot establish visibility",
            check=check,
        )


def recommendations(rows):
    def rank(x):
        if x.severity == "high":
            return 1
        if x.basis == "inferred" and x.condition in (
            "duplicate canonical",
            "canonical review",
        ):
            return 3
        return 2

    for x in sorted(rows, key=rank):
        if x.severity == "info":
            continue
        yield Review(
            finding=x.ref,
            priority=rank(x),
            confidence=x.basis,
            technical_impact=x.impact,
            action=x.check + " before proposing changes",
            reason=x.rationale
            if rank(x) != 3
            else "No exclusion established. Defer tidy-up until exclusions and evidence gaps are reviewed.",
            benefit=(
                "Avoid pointing consolidation signals at an excluded target"
                if x.target.startswith("cross") and "non-indexable" in x.target
                else "Distinguish intentional removal from a broken route"
                if x.response in ("404", "410")
                else "Establish whether crawlers can observe the preferred destination"
            ),
            dependencies=x.evidence,
            risk="Changing intentional exclusions or redirects can expose private paths or break navigation",
            assumption="Owner has not confirmed intended indexability or preferred URL",
            verification="After approval and any change, repeat the comparison on fresh captures and compare with the approved intent.",
        )


def verify(crawl, rows, native, now):
    """Cross-check joins and positive eligibility against native and raw records."""
    c.require(
        native["pages_audited"] == len(_unique_pages(crawl.pages))
        and native["requested_url"] == crawl.requested_url,
        "artifact coverage",
    )
    from .claim_checks import corroborate

    corroborate(crawl, rows, now)
    snapshot, _ = audit_indexability(crawl, [])
    extracted = {x["crawl_ref"]: x for x in snapshot["observations"]}
    c.require(len(rows) == len(crawl.pages) + len(crawl.failures), "coverage")
    for i, p in enumerate(crawl.pages):
        x = rows[i]
        c.require(
            x.ref == f"pages[{i}]"
            and x.url == str(p.final_url)
            and x.response == str(p.http_status)
            and x.observed == p.fetched_at,
            "response mismatch",
        )
        if p.http_status == 200:
            evidence = extracted["crawl." + x.ref]
            c.require(
                x.declared
                == tuple(
                    url(d["resolved_target"]) if d["resolved_target"] else "invalid"
                    for d in evidence["canonical_declarations"]
                ),
                "canonical mismatch",
            )
        refs = []
        policy, count = access(crawl, str(p.final_url), now, refs)
        c.require(
            policy == x.access
            and count == x.sitemaps
            and set(refs) <= set(x.evidence)
            and x.ref in x.evidence,
            "policy mismatch",
        )
        if x.indexability == "explicitly non-indexable":
            c.require(
                p.http_status in (403, 404, 410)
                or (
                    p.http_status == 200
                    and policy == "allow"
                    and "noindex" in directives(p)
                ),
                "unsupported exclusion",
            )
        if x.indexability == "potentially restricted":
            c.require(policy == "disallow", "unsupported restriction")
        if x.indexability == "technically indexable":
            c.require(
                p.http_status == 200
                and p.indexability_declarations_complete
                and "noindex" not in directives(p)
                and now - p.fetched_at <= timedelta(days=7)
                and x.access == "allow"
                and any(ref.startswith("robots_evidence[") for ref in x.evidence),
                "unsupported eligibility",
            )
        if x.target.startswith("redirect via"):
            c.require(
                any(
                    f"pages[{j}]" in x.evidence
                    and any(str(h.source_url) == x.declared[0] for h in page.redirects)
                    for j, page in enumerate(crawl.pages)
                ),
                "unsupported redirect",
            )
        if x.target.startswith(("cross", "self")):
            c.require(
                len(set(x.declared)) == 1
                and x.target.startswith("self") == (x.declared[0] == x.url),
                "unsupported relation",
            )
            c.require(
                any(
                    y.url == x.declared[0]
                    and y.ref in x.evidence
                    and x.target.endswith(" / " + y.indexability + " / " + y.response)
                    for y in rows
                ),
                "unsupported target",
            )
    for j, f in enumerate(crawl.failures):
        x = rows[len(crawl.pages) + j]
        c.require(
            x.response
            == (
                str(f.http_status)
                if f.code == "http_error" and f.http_status
                else f.code
            )
            and x.indexability != "technically indexable",
            "failure mismatch",
        )


def google_effect(x):
    if x.response in ("403", "429"):
        return HTTP_REVIEW[int(x.response)][0]
    if x.effective_noindex == "unverified":
        return "Declared noindex. Googlebot visibility unverified because access is blocked or unknown."
    if x.effective_noindex == "conditional":
        return "Google applies noindex over permissive directives if it fetches this response. Actual indexing unknown."
    return ""


def render(q, rows, reviews, coverage):
    lines = ["# Technical SEO investigation"]

    def section(title, items):
        lines.extend(
            ["", "## " + title, ""]
            + ["- " + item for item in items or ["None established."]]
        )

    section(
        "Executive summary",
        [
            f"Objective {coverage} across {len(rows)} observations. {len(reviews)} manual reviews. No change authorized.",
            *[
                f"{x.ref} • {x.condition}. Target assessment {x.target}."
                for x in rows
                if x.severity == "high" or x.basis == "unresolved"
            ],
        ],
    )
    section(
        "Objective and scope",
        [
            q.objective,
            ", ".join(q.scope.hosts) + " • market " + (q.scope.market or "unspecified"),
        ],
    )
    section(
        "Evidence inventory and coverage",
        ["Coverage • " + q.population]
        + [
            f"{x.ref} `{x.url}` at {x.observed} • {', '.join(x.evidence)}" for x in rows
        ],
    )
    section(
        "Technical health",
        [
            f"{x.ref} • {x.condition} ({x.basis}, {x.severity}). {x.impact}."
            for x in rows
        ],
    )
    section(
        "Robots and crawl access",
        [
            f"{x.ref} Googlebot policy {x.access}, {x.sitemaps} sitemap references. Captured {', '.join(t.isoformat() for t in x.policy_dates) or 'unknown'}. Actual crawling unknown."
            for x in rows
        ],
    )
    section(
        "HTTP and redirects",
        [
            f"{x.ref} {x.response} " + " | ".join((*x.chain, *x.redirect_types))
            for x in rows
        ],
    )
    section(
        "Indexability",
        [
            f"{x.ref} {x.indexability} • recognized directives {', '.join(x.directives) or 'none shown'}"
            + (" • " + effect if (effect := google_effect(x)) else "")
            for x in rows
        ],
    )
    section(
        "Canonicalization",
        [
            f"{x.ref} declared {', '.join(x.declared) or 'none observed'} • target {x.target} • selected unknown"
            + (" • " + " → ".join(x.canonical_path) if x.canonical_path else "")
            for x in rows
        ],
    )
    section(
        "Confirmed defects",
        [
            x.ref + " • " + x.condition + " in this capture"
            for x in rows
            if x.condition
            in (
                "conflicting declarations",
                "canonical points to an excluded destination",
            )
        ],
    )
    section(
        "Conflicts and evidence gaps",
        [x.ref + " " + x.limitation for x in rows if x.basis == "unresolved"],
    )
    section(
        "Prioritized recommendations",
        [
            f"P{a.priority} {a.finding} • {a.action}. {a.reason} {a.benefit}. Evidence {a.confidence}. Business priority provisional."
            for a in reviews
        ],
    )
    section(
        "Risks and dependencies",
        [
            f"{a.finding} • {a.risk}. Review {', '.join(a.dependencies)}. Human approval required."
            for a in reviews
        ],
    )
    section(
        "Verification procedures",
        [x.ref + " " + x.check + "." for x in rows]
        + ["Compare fresh captures after any approved change against owner intent."],
    )
    section(
        "Unresolved questions",
        ["Which pages should be discoverable and which destinations are preferred?"],
    )
    section(
        "Provenance and limitations",
        [
            f"Synthetic fixture {q.source} registered {q.registered}. Technical artifact {q.artifact}.",
            "Seven-day window. No proof of search engine selection, indexing, implementation or business outcomes.",
        ],
    )
    return "\n".join(lines)


def investigate(session, src, crawl, record, now):
    obj, native = record
    validate(crawl, session.ctx.scope, src.observed)
    rows = tuple(observations(crawl, now))
    verify(crawl, rows, native, now)
    q = Investigation(
        scope=session.ctx.scope,
        workflow=session.ctx.workflow_id,
        source=src.digest,
        artifact=obj.checksum,
        registered=src.observed,
        inventory=tuple(x.ref for x in rows),
        population="incomplete"
        if crawl.stop_reason
        or (crawl.site_discovery_complete and not crawl.crawl_coverage_complete)
        else "complete as supplied"
        if crawl.crawl_coverage_complete
        else "supplied observations only",
    )
    from .claim_checks import verify_actions

    reviews = tuple(recommendations(rows))
    verify_actions(rows, reviews)
    expected = {x.ref: x for x in rows if x.severity != "info"}
    c.require(
        len(reviews) == len(expected)
        and {a.finding for a in reviews} == set(expected)
        and all(
            a.dependencies == expected[a.finding].evidence
            and a.approval_required
            and a.confidence == expected[a.finding].basis
            and a.technical_impact == expected[a.finding].impact
            and a.priority
            == (
                1
                if expected[a.finding].severity == "high"
                else 3
                if expected[a.finding].condition
                in ("duplicate canonical", "canonical review")
                else 2
            )
            for a in reviews
        ),
        "unqualified review",
    )
    status = (
        "partial"
        if any(x.basis == "unresolved" for x in rows) or q.population == "incomplete"
        else "satisfied"
    )
    priorities = decisions(rows, getattr(session, "priorities", ()), now)
    check_decisions(rows, priorities)
    markdown = render(q, rows, reviews, status).replace(
        "## Prioritized recommendations\n",
        "## Prioritized recommendations\n\nOwner review order (technical priorities below remain separate)\n\n"
        + summary(priorities)
        + "\n",
    )
    report = Report(
        investigation=q,
        findings=rows,
        reviews=reviews,
        coverage=status,
        verification="checked",
        markdown=markdown,
        decisions=priorities,
    )
    c.require(len(report.model_dump_json().encode()) <= 262144, "report size")
    return report
