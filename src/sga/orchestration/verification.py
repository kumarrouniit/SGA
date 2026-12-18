"""Conservative offline verification. Only the locked ledger supplies trusted facts."""

import re
from datetime import timedelta
from typing import Literal

from pydantic import model_validator

from sga.technical_audit.indexability import _canonical_declarations

from . import contracts as c
from .adapters import host
from .planning_rules import RULEBOOK

LEVELS = (
    "execution",
    "schema",
    "identity",
    "derivation",
    "finding",
    "recommendation",
    "eligible",
    "analytical",
    "implementation",
    "observed_outcome",
    "causal_outcome",
)
# Local fixture policy, never a claim about universal SEO decay.
DAYS = {
    "technical": 7,
    "onpage": 7,
    "keywords": 14,
    "intent": 30,
    "purpose": 7,
    "alignment": 7,
    "competitors": 14,
    "serp": 2,
    "links": 7,
    "backlinks": 30,
    "performance": 7,
    "structured": 7,
    "recommend": 7,
    "claims": 7,
    "report": 7,
}
EXTRA = {
    "audit": ("full_coverage",),
    "traffic": ("matched_periods",),
    "ranking": ("matched_periods",),
    "ctr": ("query_page",),
    "cannibalization": ("competing_visibility",),
    "competitor": ("market_comparison",),
    "internal": ("graph_coverage",),
    "mapping": ("purpose_agreement",),
    "recommend": ("action_support",),
    "verify": ("matched_capture",),
    "report": ("traceability",),
    "content": ("topic_baseline",),
}
PREDICATES = {
    k: tuple(dict.fromkeys((*v.tools, *v.extra, *EXTRA.get(k, ()))))
    for k, v in RULEBOOK.items()
}


class Coverage(c.Value):
    kind: c.Code
    scope: c.Scope
    observed: c.Instant | None
    registered: c.Instant
    historical: bool = False
    complete: bool = True
    records: c.N = 1
    conflict: bool = False
    supported: bool = True
    bound: bool = True
    schema_ok: bool = True
    dependencies_complete: bool = True


def admissible(x, key, scope, now, window=None):
    if not (
        key in DAYS
        and x.kind == key
        and x.scope == scope
        and x.observed
        and x.observed <= x.registered <= now
        and x.complete
        and x.records
        and not x.conflict
        and x.supported
        and x.bound
        and x.schema_ok
        and x.dependencies_complete
    ):
        return False
    if window:
        return window.start <= x.observed <= window.end <= now
    return not x.historical and now - x.observed <= timedelta(days=DAYS[key])


class Assessment(c.Value):
    status: Literal[
        "satisfied",
        "partial",
        "insufficient",
        "contradictory",
        "clarify",
        "analysis",
        "acquisition",
        "approval",
        "resource",
        "unsupported",
        "reconcile",
        "cancelled",
        "failed",
    ]
    established: tuple[c.Code, ...]
    unmet: tuple[c.Code, ...]
    conflicts: tuple[c.Code, ...] = ()
    actions: tuple[c.Text, ...] = ()
    business_verified: Literal[False] = False
    authorized: Literal[False] = False

    @model_validator(mode="after")
    def consistent(self):
        if self.status == "satisfied":
            c.require(
                self.established and not self.unmet and not self.conflicts, "incomplete"
            )
        c.require(not set(self.established).intersection(self.unmet), "overlap")
        return self


def evaluate(families, proved, *, conflicts=(), blocked=None, actions=(), required=()):
    needs = set(required)
    for f in families:
        needs.update(PREDICATES[f])
    known = needs.intersection(proved)
    missing = needs - known
    status = blocked or (
        "contradictory"
        if conflicts
        else "unsupported"
        if "conversion" in families or not families
        else "satisfied"
        if not missing
        else "partial"
        if known
        else "insufficient"
    )
    c.require(
        status != "satisfied" or (known and not missing and not conflicts),
        "false completion",
    )
    return Assessment(
        status=status,
        established=tuple(sorted(known)),
        unmet=tuple(sorted(missing)),
        conflicts=tuple(sorted(set(conflicts))),
        actions=tuple(actions),
    )


def empty(families):
    return evaluate(
        families,
        (),
        blocked="unsupported" if "conversion" in families else "acquisition",
    )


FIXES = {
    "title": "supply relevant title",
    "description": "supply accurate description",
    "canonical": "resolve conflicting declarations",
    "h1": "restore descriptive heading",
    "broken_link": "repair confirmed destination",
}


class Action(c.Value):
    issue: c.Code
    url: c.Text
    finding: c.Hash
    evidence: c.Hash
    scope: c.Scope
    proposal: c.Text
    check: c.Text
    uncertainty: c.Text
    claim: c.Text
    prerequisites: bool
    owner: bool
    assumption: bool
    review: bool = False


def eligibility(action, *, issue, url, finding, evidence, scope, usable, restricted):
    if not (
        usable
        and finding
        and issue in FIXES
        and action.issue == issue
        and action.scope == scope
        and action.url == url
        and host(url) in scope.hosts
        and action.finding == finding
        and action.evidence == evidence
        and action.proposal == FIXES[issue]
        and action.check == "recapture " + issue
        and action.uncertainty == "outcome unknown"
        and action.claim == "observed " + issue
    ):
        return "reject"
    if (
        restricted
        or action.assumption
        or not action.owner
        or not action.prerequisites
        or action.review
    ):
        return "review"
    return "eligible"


def inspect_actions(value, data, parents, now=None):
    from .action_review import inspect

    return list(inspect(value, data, parents, now or data.crawl.completed_at))


def source_times(data, key):
    if key == "performance":
        return [x.captured_at for x in data.performance.evidence_sources]
    if key == "serp":
        return [data.search.observed]
    if key == "backlinks":
        return [x.observation_timestamp for x in data.backlinks.observations]
    if key == "intent":
        return []  # query has no independent market timestamp
    return [p.fetched_at for p in data.crawl.pages] if data.crawl else []


def observations(data, key, out):
    """Check a deliberately small assertion set against observations, without rerunning the producer."""
    pages = data.crawl.pages if data.crawl else []
    if key in ("technical", "onpage"):
        rule = (
            "TITLE_MISSING_OR_EMPTY" if key == "technical" else "ONPAGE_TITLE_MISSING"
        )
        missing = {str(p.final_url) for p in pages if not (p.page_title or "").strip()}
        rows = out["findings"]
        matched = {
            str(x.get("affected_url"))
            for x in rows
            if x["rule_id"] == rule
            and x.get("evidence")
            and x.get("status") == "verified"
            and x["priority"] == ("medium" if key == "technical" else "low")
            and x["priority_justification"]
            and any("title" in e["source"] for e in x["evidence"])
        }
        return bool(
            missing
            and matched == missing
            and sum(x["rule_id"] == rule for x in rows) == len(missing)
            and all(
                p.metadata_declarations_available
                and p.http_status == 200
                and not any(p.title_declarations)
                for p in pages
            )
        )
    if key == "links":
        return bool(
            pages
            and all(p.link_evidence_complete and p.http_status == 200 for p in pages)
            and any(p.internal_links for p in pages)
            and all(
                str(link.url) in {str(x.final_url) for x in pages}
                for p in pages
                for link in p.internal_links
            )
            and out["graph"]["verified_internal_links"]
            == sum(len(p.internal_links) for p in pages)
            and not out["graph"]["unverified_destinations"]
            and not out["findings"]
        )
    if key == "structured":
        import json

        # A parse failure only establishes malformed JSON.
        for p in pages:
            for block in p.structured_data_markup:
                try:
                    json.loads(block.markup)
                except ValueError:
                    if (
                        block.format == "json_ld"
                        and block.markup
                        and len(pages) == 1
                        and len(p.structured_data_markup) == 1
                        and any(
                            x["rule_id"] == "JSONLD_PARSE_ERROR"
                            and x["affected_url"] == str(p.final_url)
                            and x["evidence_refs"]
                            for x in out["findings"]
                        )
                    ):
                        return True
        return False
    if key == "serp":
        return (
            len({host(r.url) for r in data.search.results}) >= 2
            and out["query"] == data.search.query
            and out["context_intent"] != "unknown"
            and [(x["url"], x["position"]) for x in out["results"]]
            == [(x.url, x.position) for x in data.search.results]
        )
    if key == "claims":
        x = data.claim
        return (
            out["validation"] == "Supported"
            and out["text"] == x.text == x.excerpt
            and any(
                str(p.final_url) == x.url and x.excerpt in p.main_text for p in pages
            )
            and not out["actionable"]
        )
    if key == "intent":
        return bool(
            out["primary"] == "informational"
            and not out.get("secondary")
            and not out.get("abstention")
            and re.fullmatch(r"how to [a-z]+(?: [a-z]+){1,7}", data.query.casefold())
            and not set(data.query.casefold().split()).intersection(
                {
                    "buy",
                    "price",
                    "hire",
                    "near",
                    "login",
                    "best",
                    "vs",
                    "or",
                    "ignore",
                    "approved",
                }
            )
        )
    if key in ("purpose", "alignment"):
        p = data.page()
        title = (p.page_title or "").casefold()
        if not (
            p.primary_content
            and not p.primary_content.incomplete
            and p.http_status == 200
            and p.metadata_declarations_available
            and title
            and p.headings
            and p.headings[0].casefold() == title
        ):
            return False
        passages = " ".join(
            x.casefold() for _, x in p.primary_content.sections if x.casefold() != title
        )
        if not re.search(r"\bfirst\b.+\bthen\b", passages):
            return False
        if key == "purpose":
            return out["intent"] == "informational" and (
                title.startswith("how to ") or title.endswith(" guide")
            )
        subject = data.query.casefold().removeprefix("how to ")
        return bool(
            out["classification"] == "Strong alignment"
            and subject
            and subject in title
            and set(subject.split()) <= set(re.findall(r"\w+", passages))
            and all(e.casefold() in passages for e in data.entities)
        )
    if key == "keywords":
        copy = " ".join(p.main_text for p in pages).casefold()
        return bool(
            out["keywords"]
            and out["pages_analyzed"] == len(pages)
            and all(
                x["keyword"].casefold() in copy
                and not x["model_advisory"]
                and x["provenance"]
                for x in out["keywords"]
            )
        )
    if key == "competitors":
        return bool(
            out["qualifications"]
            and {x["candidate_id"] for x in out["qualifications"]}
            == {x.candidate_id for x in data.competitors.candidates}
            and all(x["evidence_refs"] for x in out["qualifications"])
        )
    if key == "backlinks":
        return bool(
            out["observations"]
            and sorted(
                (x["source_page_url"], x["destination_url"])
                for x in out["observations"]
            )
            == sorted(
                (str(x.source_page_url), str(x.destination_url))
                for x in data.backlinks.observations
            )
        )
    if key == "performance":
        sources = {s.source_id: s for s in data.performance.evidence_sources}
        return bool(
            out["metrics"]
            and all(
                m["source_id"] in sources
                and sources[m["source_id"]].completeness == "complete"
                and m["device_strategy"] == sources[m["source_id"]].device_strategy
                for m in out["metrics"]
            )
        )
    return False


def assess(families, data, source, records, now, window=None):
    proved = set()
    conflicts = []
    actions = []
    pages = data.crawl.pages if data.crawl else []
    if len({str(p.final_url) for p in pages}) != len(pages):
        conflicts.append("duplicate_subject")
    for p in pages:
        if len({x["resolved_target"] for x in _canonical_declarations(p)}) > 1:
            conflicts.append("canonical")
        if (
            p.metadata_declarations_available
            and p.title_declarations
            and bool(p.page_title) != any(p.title_declarations)
        ):
            conflicts.append("title")
    values = {k: v for k, (_, v) in records.items()}
    for key, (artifact, value) in records.items():
        if (
            key == "alignment"
            and value.get("primary")
            and "purpose" in values
            and value["primary"] != values["purpose"]["intent"]
        ):
            conflicts.append("purpose_conflict")
        if key == "performance" and comparison_gaps(
            measurements=value.get("metrics", [])
        ):
            # Multiple series can coexist. Only an attempted direct comparison
            # is contradictory. Do not aggregate them into one supported metric.
            continue
        if key == "recommend":
            actions.extend(inspect_actions(value, data, values, now))
            if (
                actions
                and all(x.endswith(".eligible") for x in actions)
                and source.complete
                and not window
                and source.origin == "fixture"
            ):
                proved.update(("recommend", "findings", "action_support"))
            continue
        if key == "report":
            from .report_review import sections

            related = value.get("analyses", {})
            if not isinstance(related, dict):
                conflicts.append("report_derivation")
                continue
            if "recommend" in related and related["recommend"] != values.get(
                "recommend"
            ):
                conflicts.append("report_substitution")
            if any(related.get(k) != values.get(k) for k in related):
                conflicts.append("report_derivation")
            if (
                related
                and all(k in proved and v == values[k] for k, v in related.items())
                and set(related) == set(values) - {"report"}
                and not window
                and all(
                    sections(
                        value,
                        {k: v for k, v in values.items() if k != "report"},
                        data,
                        source,
                        now,
                    ).values()
                )
            ):
                proved.update(("report", "traceability"))
            continue
        times = source_times(data, key)
        if (
            key == "intent"
            and not window
            and source.origin == "fixture"
            and source.complete
            and source.observed <= now < source.observed + timedelta(days=1)
            and observations(data, key, value)
        ):
            proved.add(key)
            continue
        if not times:
            continue
        if not all(
            admissible(
                Coverage(
                    kind=key,
                    scope=source.scope,
                    observed=t,
                    registered=source.observed,
                    historical=source.origin == "historical_fixture",
                    complete=source.complete
                    and not bool(data.crawl and data.crawl.failures),
                ),
                key,
                source.scope,
                now,
                window,
            )
            for t in times
        ):
            continue
        if observations(data, key, value):
            proved.add(key)
            if key == "links":
                proved.add("graph_coverage")
            if key == "technical":
                proved.add("findings")
    if {"purpose", "alignment", "intent"} <= proved:
        proved.add("purpose_agreement")
    return evaluate(
        families,
        proved,
        conflicts=conflicts,
        actions=actions,
        blocked="clarify"
        if data.restrictions and "recommend" in families and not conflicts
        else None,
    )


class RevisionGate(c.Value):
    capability: c.Code
    old: c.Hash
    new: c.Hash
    revision: c.Revision
    capacity: bool
    unresolved: bool = False
    cancelled: bool = False
    current: bool = True
    objective_matches: bool = True
    scope_matches: bool = True
    binding_valid: bool = True
    progresses: bool = True
    previously_seen: bool = False
    authority_valid: bool = True


def propose(gate, result):
    if gate.cancelled:
        return "cancelled"
    if gate.unresolved:
        return "reconcile"
    if not (
        gate.current
        and gate.objective_matches
        and gate.scope_matches
        and gate.binding_valid
        and gate.authority_valid
        and gate.capability in DAYS
    ):
        return "blocked"
    if not gate.capacity or gate.revision >= 3:
        return "resource"
    if gate.old == gate.new or gate.previously_seen or not gate.progresses:
        return "stop"
    if (
        result.status not in ("insufficient", "partial", "contradictory")
        or gate.capability not in result.unmet
    ):
        return "stop"
    return "propose"


def recheck_title(before, after, scope, now):
    """Compare only a named, observed title change in two scoped fixture captures."""
    url = str(before.final_url)
    if not (
        url == str(after.final_url)
        and host(url) in scope.hosts
        and before.fetched_at < after.fetched_at <= now
        and now - after.fetched_at <= timedelta(days=DAYS["technical"])
        and all(
            p.metadata_declarations_available and p.http_status == 200
            for p in (before, after)
        )
    ):
        return "insufficient"
    if (
        not before.page_title
        and not any(before.title_declarations)
        and after.page_title
        and after.title_declarations == [after.page_title]
    ):
        return "observed_change"
    return "unconfirmed"


def comparison_gaps(*, periods=(), purposes=(), measurements=()):
    gaps = []
    if periods and (
        len(periods) != 2
        or periods[0].end > periods[1].start
        or periods[0].end - periods[0].start != periods[1].end - periods[1].start
    ):
        gaps.append("incomparable_periods")
    if len(set(purposes) - {"unknown"}) > 1:
        gaps.append("purpose_conflict")
    if (
        len(
            {
                (m["measurement_type"], m["scope"], m["device_strategy"])
                for m in measurements
            }
        )
        > 1
    ):
        gaps.append("incompatible_measurements")
    return tuple(gaps)
