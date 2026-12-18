"""Compositional, non-authorizing requirements for already validated offline artifacts."""

import json
import re
from datetime import timedelta
from typing import Literal

from . import contracts as c
from .interpreter import CANDIDATE_MAPPING
from .planning_rules import RULEBOOK
from .registry import CapabilityRegistry
from .verification import PREDICATES, Assessment


class Dimension(c.Value):
    family: c.Code
    claim: c.Code
    subjects: tuple[c.Text, ...]
    required: tuple[c.Code, ...]
    evidence: tuple[c.Code, ...]
    observed: tuple[c.Instant, ...]
    source_digest: c.Hash
    conflicts: tuple[c.Code, ...]
    satisfied: bool
    optional: tuple[c.Code, ...] = ()
    method: Literal["source", "derivation", "unavailable"]
    status: Literal["supported", "missing", "conflict", "unsupported"]
    limitations: tuple[c.Code, ...] = ()
    authorized: Literal[False] = False


# A clause may only specify a reviewed claim. Unknown clauses stay mandatory.
CLAUSES = {
    "intent of the query": ("intent", "intent"),
    "search intent classification": ("intent", "intent"),
    "keyword to page mapping": ("mapping", "fit"),
    "structured data syntax of json ld": ("structured", "json_syntax"),
    "internal links observed coverage": ("internal", "observed_graph"),
    "seo summary": ("report", "traceability"),
    "search intent": ("intent", "intent"),
    "query intent": ("intent", "intent"),
    CANDIDATE_MAPPING: ("mapping", "fit"),
    "map keyword": ("mapping", "fit"),
    "map keyword to page": ("mapping", "fit"),
    "internal links coverage": ("internal", "observed_graph"),
    "internal link coverage": ("internal", "observed_graph"),
    "structured data json syntax": ("structured", "json_syntax"),
    "structured data json ld syntax": ("structured", "json_syntax"),
    "review title recommendations": ("recommend", "title_review"),
    "validate claims": ("claims", "exact_quote"),
    "seo report": ("report", "traceability"),
    "keyword research observed terms": ("research", "observed_terms"),
    "serp result inventory": ("serp", "observed_results"),
    "backlinks observed pairs": ("backlink", "observed_pairs"),
}


def clauses(text):
    family = None
    for part in re.split(r"\band\b|[,;+]", text.casefold()):
        part = " ".join(part.replace("-", " ").split()).rstrip(".")
        part = re.sub(
            r"^(?:please )?(?:check |assess |classify |evaluate |inspect |list |show |verify )?",
            "",
            part,
        )
        part = part.removesuffix(" for supplied pages")
        # Allow a coordinated list of observations under one explicit family.
        for prefix, key in (("technical seo ", "technical"), ("on page ", "onpage")):
            if part.startswith(prefix):
                family = key
                part = part[len(prefix) :]
                break
        fields = {
            "page titles": "title_inventory",
            "title presence by page": "title_inventory",
            "inventory of titles": "title_inventory",
            "title inventory": "title_inventory",
            "title presence": "title_inventory",
            "missing title": "title_absence",
            "title absence": "title_absence",
        }
        if family == "technical":
            fields.update(
                {
                    "response codes": "status_inventory",
                    "http response codes": "status_inventory",
                    "http status by page": "status_inventory",
                    "http status": "status_inventory",
                    "http status codes": "status_inventory",
                }
            )
        if family and part in fields:
            yield family, fields[part]
        else:
            family = None
            yield CLAUSES.get(part, ("unknown", "objective_scope"))


def syntax(pages, value):
    # One observed block per page avoids attributing a finding to the wrong block.
    if not pages or not value:
        return False
    bad = set()

    def unique(items):
        if len(dict(items)) != len(items):
            raise ValueError
        return dict(items)

    def invalid(_):
        raise ValueError

    for p in pages:
        if len(p.structured_data_markup) != 1 or p.http_status != 200:
            return False
        b = p.structured_data_markup[0]
        if b.format != "json_ld" or not (b.markup or "").strip():
            return False
        try:
            json.loads(b.markup, object_pairs_hook=unique, parse_constant=invalid)
        except ValueError:
            bad.add(str(p.final_url))
        except RecursionError:
            return False
    errors = [x for x in value["findings"] if x["rule_id"] == "JSONLD_PARSE_ERROR"]
    return (
        len(errors) == len(bad)
        and {x["affected_url"] for x in errors if x.get("evidence_refs")} == bad
    )


def inventory(key, claim, pages, value):
    if not pages or not value:
        return False
    rows = value["findings"]
    if claim == "status_inventory":
        for page in pages:
            status = page.http_status
            if status == 200:
                continue
            if status not in (404, 410, 500, 503):
                return False
            if not any(
                x["affected_url"] == str(page.final_url)
                and x["rule_id"]
                == {404: "HTTP_404_OBSERVED", 410: "HTTP_4XX_OBSERVED"}.get(
                    status, "HTTP_5XX_OBSERVED"
                )
                and x["status"] == "verified"
                and any(
                    e["source"] == "page.http_status" and e["observed"] == str(status)
                    for e in x["evidence"]
                )
                for x in rows
            ):
                return False
        return True
    missing = set()
    for page in pages:
        titles = [v.strip() for v in page.title_declarations if v.strip()]
        if (
            not page.metadata_declarations_available
            or page.http_status != 200
            or len(titles) > 1
            or (titles or [""])[0] != (page.page_title or "").strip()
        ):
            return False
        if not titles:
            missing.add(str(page.final_url))
    rule = "TITLE_MISSING_OR_EMPTY" if key == "technical" else "ONPAGE_TITLE_MISSING"
    findings = [x for x in rows if x["rule_id"] == rule]
    return (
        len(findings) == len(missing)
        and {
            x["affected_url"]
            for x in findings
            if x["status"] == "verified"
            and any("title" in e["source"] for e in x["evidence"])
        }
        == missing
    )


def qualify(text, families, result, data, *, values, source, now, window=None):
    pages = data.crawl.pages if data.crawl else []
    subjects = tuple(dict.fromkeys(str(p.final_url) for p in pages))
    proof = set(result.established)
    dims = []
    needs = set(result.unmet)
    valid = source.complete and source.observed <= now < source.observed + timedelta(
        days=1
    )
    fresh = (
        valid
        and source.origin == "fixture"
        and not window
        and data.crawl
        and not data.crawl.failures
        and all(
            source.observed - timedelta(days=7) <= p.fetched_at <= source.observed
            for p in pages
        )
    )
    registry = CapabilityRegistry.standard()
    requested = list(dict.fromkeys(clauses(text)))
    for f in families:
        if not any(k == f for k, _ in requested):
            requested.append((f, "objective_scope"))
    # Only the explicit two-parent dialect can discharge a report with a
    # narrower syntax proof. Never extrapolate a syntax check to feature eligibility.
    if (
        set(values) == {"structured", "claims", "report"}
        and fresh
        and not result.conflicts
        and set(families) == {"structured", "claims", "report"}
        and set(requested)
        == {
            ("structured", "json_syntax"),
            ("claims", "exact_quote"),
            ("report", "traceability"),
        }
        and "claims" in proof
        and syntax(pages, values["structured"])
    ):
        from .report_review import sections

        if all(
            sections(
                values["report"],
                {k: values[k] for k in ("structured", "claims")},
                data,
                source,
                now,
            ).values()
        ):
            proof.update(("structured", "report", "traceability"))
            needs.difference_update(("structured", "report", "traceability"))
    # Never let an inventory predicate satisfy a sibling defect predicate.
    established = frozenset(proof)
    for f, claim in requested:
        required = PREDICATES.get(f, ("objective_scope",))
        known = f in families and claim != "objective_scope"
        met = known and valid and set(required) <= established
        if known and claim == "json_syntax":
            met = bool(fresh and syntax(pages, values.get(f)))
            if met:
                proof.add(f)
                needs.discard(f)
        if known and claim in ("title_inventory", "status_inventory"):
            met = bool(fresh and inventory(f, claim, pages, values.get(f)))
            if met:
                proof.add(f)
                needs.discard(f)
        if claim == "title_review":
            actions = values.get("recommend", {}).get("register", {}).get("actions", [])
            met = (
                met
                and bool(actions)
                and all(x.get("issue") == "title" for x in actions)
            )
        if claim == "traceability":
            met = met and len(families) > 1
        if claim == "observed_terms":
            met = met and all(
                any(x["keyword"].casefold() in p.main_text.casefold() for p in pages)
                for x in values.get("keywords", {}).get("keywords", [])
            )
        if claim == "observed_results":
            v = values.get("serp", {})
            met = (
                met
                and all(
                    v.get(k) == getattr(data.search, k)
                    for k in ("query", "device", "market", "language")
                )
                and [x["title"] for x in v["results"]]
                == [x.title for x in data.search.results]
            )
        if not met:
            needs.add("missing_" + claim if claim in proof else claim)
        dims.append(
            Dimension(
                family=f,
                claim=claim,
                subjects=subjects
                if f not in ("serp", "intent", "backlink")
                else (str(source.scope.subject),),
                required=required,
                source_digest=source.digest,
                conflicts=result.conflicts,
                satisfied=bool(met and not result.conflicts),
                evidence=tuple(
                    sorted(
                        {
                            label
                            for tool in RULEBOOK[f].tools
                            for label in registry.lookup(
                                "seo." + tool, "1.0.0"
                            ).evidence
                        }
                        | set(RULEBOOK[f].extra)
                    )
                )
                if f in RULEBOOK
                else (),
                observed=(data.search.observed,)
                if f == "serp" and data.search
                else ()
                if f == "intent"
                else tuple(
                    sorted(
                        {x.observation_timestamp for x in data.backlinks.observations}
                    )
                )
                if f == "backlink" and data.backlinks
                else tuple(sorted({x.fetched_at for x in pages})),
                optional=("rendered_capture",) if f in ("technical", "onpage") else (),
                method="unavailable"
                if not known
                else "derivation"
                if f in ("mapping", "report", "recommend")
                else "source",
                status="conflict"
                if result.conflicts
                else "unsupported"
                if not known
                else "supported"
                if met
                else "missing",
                limitations=("supplied_sample_only", "business_unverified"),
            )
        )
    if result.status not in ("partial", "insufficient", "satisfied"):
        return result, dims
    if not dims or not families:
        needs.add("objective_scope")
    return Assessment(
        status="partial"
        if proof and needs
        else "satisfied"
        if proof
        else "insufficient",
        established=tuple(sorted(proof)),
        unmet=tuple(sorted(needs)),
        actions=result.actions,
    ), dims
