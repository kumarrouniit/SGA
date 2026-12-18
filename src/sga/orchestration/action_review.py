"""Verify native actions against source observations. Eligibility grants no authority."""

import itertools
import json
import re
from datetime import timedelta
from typing import Literal

from sga.keyword_audit.decisions import READY, RULES
from sga.keyword_audit.validation import INJECTION
from sga.technical_audit.indexability import _canonical_declarations

from . import contracts as c
from .adapters import digest, encoded


class Review(c.Value):
    action: c.Hash
    disposition: Literal[
        "eligible",
        "review",
        "defect",
        "unsupported",
        "insufficient",
        "conflicting",
        "prohibited",
        "none",
    ]
    reason: c.Code
    traceable: bool
    support: Literal["none", "observation", "defect", "opportunity", "remedy"] = "none"
    authorized: Literal[False] = False


PROMISE = re.compile(
    r"guarantee(?:d|s)?|will (?:boost|improve|increase|double|raise|rank)|(?:revenue|traffic|conversions?|rankings?).{0,20}(?:will|certain|\+\d+%)",
    re.IGNORECASE,
)
RULES_BY_SOURCE = {
    "TITLE_MISSING_OR_EMPTY": ("technical", "title", "title"),
    "ONPAGE_TITLE_MISSING": ("onpage", "title", "title"),
    "META_DESCRIPTION_MISSING_OR_EMPTY": ("technical", "description", "summary"),
    "H1_MISSING": ("technical", "heading", "heading"),
    "HTTP_404_OBSERVED": ("technical", "status", "restore"),
    "JSONLD_PARSE_ERROR": ("structured", "json", "json"),
    "LINK_ORPHAN_CANDIDATE": ("links", "graph", "navigation"),
}


def _malformed(p):
    for block in p.structured_data_markup:
        if block.format == "json_ld" and block.markup:
            try:
                json.loads(block.markup)
            except ValueError:
                return True
    return False


# The finding can be confirmed even where the business prerequisite cannot.
GUARDED = {
    "HTTP_5XX_OBSERVED": ("technical", "server_recheck"),
    "CANONICAL_INVALID_DECLARATION": ("technical", "canonical_policy"),
    "META_ROBOTS_NOINDEX_OBSERVED": ("technical", "index_policy"),
    "META_ROBOTS_INDEX_CONFLICT": ("technical", "directive_conflict"),
    "H1_MULTIPLE_REVIEW": ("technical", "heading_context"),
    "HEADING_HIERARCHY_GAP": ("technical", "outline_context"),
    "ONPAGE_H1_MISSING": ("onpage", "heading_policy"),
    "ONPAGE_THIN_CONTENT_REVIEW_CANDIDATE": ("onpage", "purpose_needed"),
    "JSONLD_TOP_LEVEL_SHAPE": ("structured", "entity_needed"),
    "JSONLD_EMPTY_BLOCK": ("structured", "markup_needed"),
}


def corroborates(reason, p):
    levels = [
        int(h.tag[1])
        for h in p.heading_elements
        if h.text.strip() and re.fullmatch("h[1-6]", h.tag)
    ]
    directives = set(re.findall("[a-z]+", " ".join(p.meta_robots).casefold()))
    if reason == "server_recheck":
        return 500 <= p.http_status < 600
    if reason == "canonical_policy":
        return any(not x["resolved_target"] for x in _canonical_declarations(p))
    if reason == "index_policy":
        return "noindex" in directives and "index" not in directives
    if reason == "directive_conflict":
        return {"index", "noindex"} <= directives
    if reason == "heading_context":
        return p.heading_structure_available and levels.count(1) > 1
    if reason == "heading_policy":
        return p.heading_structure_available and 1 not in levels
    if reason == "outline_context":
        return p.heading_structure_available and any(
            b > a + 1 for a, b in itertools.pairwise(levels)
        )
    if reason == "purpose_needed":
        return 0 < len(p.main_text.split()) < 100 and p.word_count == len(
            p.main_text.split()
        )
    for block in p.structured_data_markup:
        if block.format != "json_ld":
            continue
        if reason == "markup_needed" and not (block.markup or "").strip():
            return True
        if reason == "entity_needed" and block.markup:
            try:
                if not isinstance(json.loads(block.markup), (list, dict)):
                    return True
            except ValueError:
                continue
    return False


def review(item, data, parents, now, *, group=False):
    identity = digest(item)

    def result(state, reason, bound=False):
        return Review(
            action=identity,
            disposition=state,
            reason=reason,
            traceable=bound,
            support="none"
            if not bound
            else "remedy"
            if state == "eligible"
            else "opportunity"
            if reason in ("purpose_needed", "outline_context", "heading_context")
            else "defect"
            if state == "defect"
            or reason
            in (
                "directive_conflict",
                "server_recheck",
                "markup_needed",
                "canonical_policy",
            )
            else "observation",
        )

    if not isinstance(item, dict) or not data.crawl:
        return result("insufficient", "source")
    if {
        "approved",
        "verified",
        "authorized",
        "tenant",
        "completed",
        "approval",
        "reused",
    }.intersection(item):
        return result("unsupported", "control_field")
    raw = encoded(item)
    if re.search(
        r'"(?:authorized|approval|verified|tenant|reused|completed|approved)"\s*:', raw
    ):
        return result("unsupported", "control_field")
    if PROMISE.search(raw) or INJECTION.search(raw):
        return result("unsupported", "promise_or_instruction")
    pages = {str(p.final_url): (i, p) for i, p in enumerate(data.crawl.pages)}
    urls = item.get("affected_urls") if group else [item.get("url")]
    if (
        not isinstance(urls, list)
        or not urls
        or not all(isinstance(u, str) and u in pages for u in urls)
    ):
        return result("unsupported", "target")
    if len(pages) != len(data.crawl.pages):
        return result("conflicting", "duplicate_page")
    if data.restrictions:
        return result("prohibited", "owner_restriction")
    if data.crawl.failures or not all(
        now - timedelta(days=7) <= pages[u][1].fetched_at <= now for u in urls
    ):
        return result("insufficient", "coverage_or_time")
    for u in urls:
        p = pages[u][1]
        if len({x["resolved_target"] for x in _canonical_declarations(p)}) > 1:
            return result("conflicting", "canonical")
    if group:
        module = item.get("module")
        rule = item.get("rule_id")
        if not isinstance(module, str) or not isinstance(rule, str):
            return result("unsupported", "reference")
        rows = [
            x
            for x in parents.get(module, {}).get("findings", [])
            if x.get("rule_id") == rule
        ]
        if not rows:
            return result("unsupported", "finding")
        targets = {
            u
            for x in rows
            for u in (
                [x["affected_url"]]
                if x.get("affected_url")
                else x.get("affected_urls", [])
            )
        }
        if (
            targets != set(urls)
            or len(set(urls)) != len(urls)
            or item.get("occurrences") != len(rows)
        ):
            return result("unsupported", "finding_target")
        from .adapters import _summary

        if item.get("affected_url_count") != len(urls) or not any(
            encoded(item) == encoded(g)
            for g in _summary(data, {module: parents[module]})["actions"]
        ):
            return result("unsupported", "group_binding")
        if rule in GUARDED:
            expected, reason = GUARDED[rule]
            if (
                module != expected
                or not item.get("acceptance_check")
                or any(
                    item.get("title") != x.get("title")
                    or not item.get("recommendation")
                    or item["recommendation"] != x.get("recommendation")
                    or not (x.get("evidence") or x.get("evidence_refs"))
                    or (
                        x.get("suggested_acceptance_test")
                        and item["acceptance_check"] != x["suggested_acceptance_test"]
                    )
                    for x in rows
                )
            ):
                return result("unsupported", "finding_mismatch")
            if not all(corroborates(reason, pages[u][1]) for u in urls):
                return result("insufficient", "unconfirmed_observation")
            return result("insufficient", reason, True)
        if rule not in RULES_BY_SOURCE:
            return result("insufficient", "unreviewed_rule")
        expected, kind, term = RULES_BY_SOURCE[rule]
        if (
            expected != module
            or not item.get("acceptance_check")
            or term not in str(item.get("recommendation")).lower()
        ):
            return result("unsupported", "remedy")
        if any(
            item.get("title") != r.get("title")
            or item.get("recommendation") != r.get("recommendation")
            or not (r.get("evidence") or r.get("evidence_refs"))
            or (
                r.get("suggested_acceptance_test")
                and item["acceptance_check"] != r["suggested_acceptance_test"]
            )
            for r in rows
        ):
            return result("unsupported", "description_or_check")
        for url in urls:
            p = pages[url][1]
            if (
                kind in ("title", "description")
                and not p.metadata_declarations_available
            ):
                return result("insufficient", "head")
            observed = {
                "title": not p.page_title and not any(p.title_declarations),
                "description": not p.meta_description
                and not any(p.meta_description_declarations),
                "heading": not any(x.tag == "h1" for x in p.heading_elements),
                "status": p.http_status == 404,
                "json": _malformed(p),
                "graph": p.link_evidence_complete,
            }[kind]
            if not observed:
                return result("insufficient", "uncorroborated")
        return result("review", "owner_check", True)
    i, p = pages[urls[0]]
    k = item.get("issue")
    if k not in ("title", "duplicate"):
        return result("insufficient", "unreviewed_rule")
    if not p.metadata_declarations_available:
        return result("insufficient", "head")
    if item.get("timestamp") != p.fetched_at.isoformat():
        return result("unsupported", "observation_time")
    ref = item.get("ref")
    if ref not in {
        f"crawl.pages[{i}].title_declarations",
        f"crawl.pages[{i}].meta_description_declarations",
    }:
        return result("unsupported", "reference")
    declarations = (
        p.title_declarations
        if ref.endswith(".title_declarations")
        else p.meta_description_declarations
    )
    if k == "title":
        seen = item.get("observed")
        if (
            not ref.endswith(".title_declarations")
            or not isinstance(seen, dict)
            or seen.get("titles") != []
        ):
            return result("unsupported", "title_reference")
        if p.page_title or any(declarations):
            return result("unsupported", "healthy_target")
        if item.get("solution") == "No replacement proposed":
            return result("defect", "wording_unverified", True)
        h = [x.text for x in p.heading_elements if x.tag == "h1"]
        if h != [item.get("solution")] or seen.get("h1") != h[0]:
            return result("unsupported", "wrong_heading")
        support = seen.get("support")
        if (
            not support
            or not p.primary_content
            or support not in [text for _, text in p.primary_content.sections]
        ):
            return result("defect", "missing_support", True)
        if not set(re.findall(r"\w+", h[0].casefold())).intersection(
            re.findall(r"\w+", support.casefold())
        ):
            return result("defect", "subject_unverified", True)
    else:
        if len(set(declarations)) > 1:
            return result("conflicting", "nonidentical")
        if len(declarations) < 2 or not declarations[0].strip():
            return result("none", "no_duplicate")
        if declarations != item.get("observed") or item.get("solution") != (
            RULES[k][2] if ref.endswith(".title_declarations") else declarations[0]
        ):
            return result("unsupported", "changed_value")
    reason, exception, instruction, verify, role, _ = RULES[k]
    if (
        item.get("reason") != reason
        or item.get("instructions") != instruction
        or item.get("verification") != verify
    ):
        return result("unsupported", "description_or_check")
    if not (
        p.http_status == 200
        and p.indexability_declarations_complete
        and p.primary_content
        and not p.primary_content.incomplete
        and str(p.canonical_url) == str(p.final_url)
        and not any("noindex" in x.lower() for x in p.meta_robots)
        and item.get("dependencies")
        == exception + " · Owner confirmation before implementation"
        and item.get("owner") == role
        and item.get("exception") == exception
        and item.get("cause") == "Unestablished"
        and item.get("benefit")
        == "May improve clarity or task access. Search and conversion effects remain unknown."
        and item.get("measurement")
        == "Record pass or fail on the cited URL. Compare equivalent query cohorts only after an approved change."
        and item.get("category") == READY
        and item.get("confidence") == "direct"
    ):
        return result("review", "prerequisites", True)
    return result("eligible", "source_supported", True)


def inspect(value, data, parents, now):
    return tuple(
        f"{name}.{i}." + review(row, data, parents, now, group=group).disposition
        for name, group, items in (
            ("action", False, value["register"].get("actions", [])),
            ("group", True, value["groups"]),
        )
        for i, row in enumerate(items)
    )
