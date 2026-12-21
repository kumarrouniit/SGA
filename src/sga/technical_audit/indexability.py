"""Join first-party canonical and robots declarations to the saved crawl."""

import re
from collections import Counter, defaultdict
from urllib.parse import urldefrag, urlsplit

from sga.technical_audit.engine import _google_robots_header_rules, _resolve_canonical

_LINK_VALUE = re.compile(r'<([^>]*)>((?:[^,"<]|"[^"]*")*)')
_REL = re.compile(r'(?:^|;)\s*rel\s*=\s*(?:"([^"]*)"|([^;\s]+))', re.IGNORECASE)

SUPERSEDED_RULES = {
    "CANONICAL_CONFLICT",
    "CANONICAL_INVALID_DECLARATION",
    "META_ROBOTS_INDEX_CONFLICT",
    "META_ROBOTS_NOINDEX_OBSERVED",
}


def _canonical_declarations(page):
    declarations = [
        {"source": "HTML link rel=canonical", "value": value, "href": value}
        for value in page.canonical_declarations
    ]
    for header in page.canonical_link_headers or []:
        for match in _LINK_VALUE.finditer(header):
            href, parameters = match.groups()
            rel = _REL.search(parameters)
            if rel and "canonical" in (rel[1] or rel[2]).lower().split():
                declarations.append(
                    {"source": "HTTP Link header", "value": header, "href": href}
                )
    if not declarations and page.canonical_url:
        value = str(page.canonical_url)
        declarations.append(
            {"source": "Legacy crawl canonical URL", "value": value, "href": value}
        )
    for declaration in declarations:
        try:
            declaration["resolved_target"] = urldefrag(
                _resolve_canonical(declaration["href"], str(page.final_url))
            )[0]
        except ValueError:
            declaration["resolved_target"] = None
    return declarations


def _robots(page):
    html = (
        [
            {"source": f"HTML meta name={row.name}", "value": row.content}
            for row in page.meta_robots_declarations
        ]
        if page.meta_robots_declarations is not None
        else [
            {"source": "Legacy HTML robots tokens", "value": value}
            for value in page.meta_robots
        ]
    )
    headers = [
        {"source": "HTTP X-Robots-Tag", "value": value}
        for value in page.x_robots_tags or []
    ]
    rules = {
        token.casefold()
        for row in html
        for token in row["value"].replace(",", " ").split()
    } | _google_robots_header_rules(page.x_robots_tags or [])
    if "none" in rules:
        rules.add("noindex")
    return html + headers, rules


def _target_record(responses, target):
    observed = responses.get(target, [])
    if not observed:
        return {"target": target, "outcome": "not_checked"}
    states = {
        (
            row["final_url"],
            row["http_status"],
            "noindex" in row.get("robots_rules", []),
            row["outcome"],
        )
        for row in observed
    }
    if len(states) > 1:
        return {
            "target": target,
            "outcome": "conflicting_crawl_responses",
            "observations": observed,
        }
    return dict(observed[0], target=target)


def _healthy_target(target):
    return (
        target.get("http_status") == 200
        and target.get("target") == target.get("final_url")
        and target.get("directive_evidence_complete")
        and "noindex" not in target["robots_rules"]
    )


def audit_indexability(crawl, supplied_intent):
    intent = {str(item.page_url): item for item in supplied_intent}
    responses = defaultdict(list)
    pages = []
    for index, page in enumerate(crawl.pages):
        source = urldefrag(str(page.final_url))[0]
        requested = urldefrag(str(page.requested_url or page.final_url))[0]
        robots, rules = _robots(page)
        record = {
            "crawl_ref": f"crawl.pages[{index}]",
            "final_url": source,
            "http_status": page.http_status,
            "outcome": "fetched",
            "robots": robots,
            "robots_rules": sorted(rules),
            "directive_evidence_complete": page.indexability_declarations_complete,
        }
        responses[source].append(record)
        if requested != source:
            responses[requested].append(record)
        if 200 <= page.http_status < 300:
            pages.append((page, record))
    for index, failure in enumerate(crawl.failures):
        if failure.code == "sitemap_unavailable":
            continue
        responses[failure.url].append(
            {
                "crawl_ref": f"crawl.failures[{index}]",
                "final_url": str(failure.final_url) if failure.final_url else None,
                "http_status": failure.http_status,
                "outcome": failure.code,
            }
        )

    findings = []
    observations = []
    counts = Counter()
    for page, record in pages:
        snapshot, page_findings = _assess_page(page, record, responses, intent)
        observations.append(snapshot)
        findings.extend(page_findings)
        counts.update(set(snapshot["conditions"]))
    return {
        "pages_checked": len(pages),
        "counts": dict(counts),
        "observations": observations,
    }, findings


def _assess_page(page, record, responses, intent):
    source = record["final_url"]
    policy = intent.get(source)
    preferred = (
        str(policy.canonical_target) if policy and policy.canonical_target else None
    )
    declarations = _canonical_declarations(page)
    targets = list(
        dict.fromkeys(
            d["resolved_target"] for d in declarations if d["resolved_target"]
        )
    )
    target_records = [_target_record(responses, target) for target in targets]
    preferred_record = _target_record(responses, preferred) if preferred else {}
    approved = _healthy_target(preferred_record)
    snapshot = {
        "declaring_url": source,
        "crawl_ref": record["crawl_ref"],
        "crawled_at": page.fetched_at.isoformat() if page.fetched_at else None,
        "canonical_declarations": declarations,
        "robots_directives": record["robots"],
        "targets": target_records,
        "intent": policy.model_dump(mode="json") if policy else None,
        "conditions": [],
    }
    findings = []

    def finding(rule, title, reason, verify, *, fix=None, confirmed=True):
        if not record["directive_evidence_complete"]:
            fix = None
            verify = "Capture the complete HTML and HTTP declarations first. " + verify
        snapshot["conditions"].append(rule)
        evidence = [
            {
                "source": record["crawl_ref"],
                "observed": {
                    "declaring_url": source,
                    "canonical_declarations": declarations,
                    "robots_directives": record["robots"],
                },
            }
        ]
        evidence.extend(
            {
                "source": target.get("crawl_ref", "Crawl target coverage"),
                "observed": target,
            }
            for target in target_records
        )
        if policy:
            evidence.append(
                {
                    "source": policy.evidence_reference,
                    "observed": {
                        "approved_canonical": preferred,
                        "intended_indexable": policy.indexable,
                    },
                }
            )
        if fix and approved and preferred not in targets:
            evidence.append(
                {
                    "source": preferred_record["crawl_ref"],
                    "observed": preferred_record,
                }
            )
        findings.append(
            {
                "rule_id": rule,
                "title": title,
                "affected_url": source,
                "status": "verified" if confirmed else "unverified",
                "priority": "medium" if confirmed else "low",
                "priority_justification": reason,
                "rationale": reason,
                "evidence": evidence,
                "human_review_required": fix is None,
                "recommendation": fix,
                "acceptance_test": verify,
            }
        )

    verify_canonical = (
        f"Refetch {source}. Confirm its HTML and HTTP Link headers declare only the approved canonical {preferred}. Fetch that exact target and verify direct HTTP 200 with no applicable noindex."
        if approved
        else f"Confirm the intended canonical for {source} with the site owner. Fetch that destination and record its final URL, HTTP status, and robots directives before changing declarations."
    )
    fix = (
        f"Update the HTML and HTTP canonical declarations on {source} so they agree on the approved target {preferred}."
        if approved
        else None
    )
    if any(d["resolved_target"] is None for d in declarations):
        finding(
            "CANONICAL_INVALID_DECLARATION",
            "Invalid canonical declaration",
            "A captured canonical value could not be resolved to an HTTP(S) URL.",
            verify_canonical,
            fix=fix,
        )
    if len(targets) > 1:
        finding(
            "CANONICAL_CONFLICT",
            "Conflicting canonical declarations",
            "The captured HTML and/or HTTP declarations resolve to distinct targets. The site’s intended target requires explicit evidence.",
            verify_canonical,
            fix=fix,
        )
    for target in target_records:
        destination = target["target"]
        status = target.get("http_status")
        if status in (404, 410) and target["outcome"] in {
            "fetched",
            "http_error",
            "unsupported_content_type",
        }:
            finding(
                "CANONICAL_TARGET_MISSING",
                "Canonical target returns HTTP 404 or 410",
                f"The declaration points to {destination}, whose final response was HTTP {status}. The crawl does not establish what Google selected.",
                verify_canonical,
                fix=fix,
            )
        elif "noindex" in target.get("robots_rules", []) and destination != source:
            target_policy = intent.get(target["final_url"])
            if (
                preferred == destination
                and target_policy
                and target_policy.indexable is False
                and policy.indexable is False
            ):
                snapshot["conditions"].append("intentional_noindex_target")
            else:
                finding(
                    "CANONICAL_TARGET_EXCLUDED",
                    "Canonical target has an explicit noindex directive",
                    f"The target {destination} declares noindex. Verify Googlebot can observe it and confirm owner intent.",
                    verify_canonical,
                    fix=fix,
                )
        elif target["outcome"] != "fetched" or status != 200:
            if (
                preferred == destination
                and target["outcome"] == "not_checked"
                and urlsplit(destination).hostname != urlsplit(source).hostname
            ):
                snapshot["conditions"].append("intentional_cross_domain")
            else:
                finding(
                    "CANONICAL_TARGET_UNRESOLVED",
                    "Canonical target needs verification",
                    f"The crawl could not verify {destination} as a healthy canonical target. Outcome: {target['outcome']}.",
                    f"Recheck {destination}. Record the final URL, HTTP status, and applicable robots directives. Confirm the approved canonical for {source} before editing.",
                    confirmed=False,
                )
    rules = record["robots_rules"]
    if "noindex" in rules:
        conflict = not {"index", "all"}.isdisjoint(rules)
        if policy and policy.indexable is False and not conflict:
            snapshot["conditions"].append("intentional_noindex")
        else:
            approved_indexable = policy.indexable if policy else None
            change = None
            if approved_indexable is True:
                change = "Remove the applicable noindex restriction from this URL while preserving unrelated robots directives."
            elif approved_indexable is False:
                change = "Remove the conflicting index directive and retain the approved noindex."
            finding(
                "INDEXABILITY_INTENT_MISMATCH"
                if change
                else "INDEXABILITY_DIRECTIVE_REVIEW",
                "Conflicting index directives"
                if conflict
                else "Explicit noindex on the declaring URL",
                "Conflicting declarations. Google applies noindex if it can fetch this response."
                if conflict
                else "The response declares noindex. Its effect requires Googlebot access.",
                "Refetch this URL and compare the raw HTML meta robots and HTTP X-Robots-Tag values with the approved policy. Preserve unrelated directives.",
                fix=change,
            )
    if (
        not snapshot["conditions"]
        and targets == [source]
        and _healthy_target(target_records[0])
    ):
        snapshot["conditions"].append("healthy_self_canonical")
    if (
        preferred
        and approved
        and targets == [preferred]
        and not snapshot["conditions"]
        and record["directive_evidence_complete"]
    ):
        snapshot["conditions"].append("approved_canonical_verified")
    return snapshot, findings
