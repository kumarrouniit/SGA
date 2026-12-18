"""Offline Phase 2 lab. Model output is frozen before loading the scoring rubric."""

import json
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest
from seo_evaluation import HASHES, adjudicate, distinct, frozen, score
from test_investigation import NOW, ROOT, SCOPE, a, capture, hop, page, rows

from sga.crawler.schemas import CrawlResponse
from sga.orchestration import investigation as inv
from sga.orchestration.claim_checks import corroborate, verify_actions


def supplied(case):
    base = "https://" + case["host"]
    pages = []
    for path, status, rules, links in case["pages"]:
        p = page(
            path,
            status=status,
            robots=[rules] if rules else [],
            canonicals=links if isinstance(links, list) else [links],
        )
        p.fetched_at = NOW - timedelta(days=case["age_days"])
        pages.append(p)
    policy = case["policy"]
    c = capture(
        *pages,
        policy=None
        if policy == "missing"
        else "User-agent: *\n" + ("Disallow" if policy == "deny" else "Allow") + ": /",
    )
    if policy == "stale":
        c.robots_evidence[0].captured_at = NOW - timedelta(days=9)
    return CrawlResponse.model_validate_json(
        c.model_dump_json().replace(ROOT, base + "/")
    )


def study():
    cases = frozen("holdout")
    distinct(cases)
    # Check the recorded development and previous frozen paths against this
    # population without requiring the previous population to be unique.
    previous = json.loads(
        Path(__file__).with_name("investigation_holdout.json").read_text()
    )
    for number, (policy, status, canonical, rules, _, _) in enumerate(previous):
        distinct(
            cases,
            [
                {
                    "host": SCOPE.hosts[0],
                    "id": f"phase1-{number}",
                    "age_days": 1,
                    "policy": "deny" if policy == "disallow" else policy,
                    "pages": [["/store/", status, ", ".join(rules), canonical]],
                }
            ],
        )
    for path in ("/alpha", "/beta", "/gamma", "/gone", "/low", "/folder/ok", "/"):
        distinct(
            cases,
            [
                {
                    "host": SCOPE.hosts[0],
                    "id": "development",
                    "age_days": 1,
                    "policy": "allow",
                    "pages": [[path, 200, "", path]],
                }
            ],
        )
    findings = []
    labels = []
    for case in cases:
        if not case["host"].startswith("study-") or not case["host"].endswith(
            ".invalid"
        ):
            raise ValueError("reserved population only")
        crawl = supplied(case)
        scope = SCOPE.model_copy(update={"hosts": (case["host"],)})
        inv.validate(crawl, scope, NOW)
        results = tuple(inv.observations(crawl, NOW))
        inv.verify(
            crawl, results, a.analyze("technical", a.Dataset(crawl=crawl), {}), NOW
        )
        reviews = tuple(inv.recommendations(results))
        verify_actions(results, reviews)
        x = results[0]
        target = x.target.split(" / ")[0].removeprefix("canonical ")
        state = {
            "explicitly non-indexable": "excluded",
            "potentially restricted": "restricted",
            "technically indexable": "eligible",
        }.get(x.indexability, x.indexability)
        labels.append(
            {
                "id": case["id"],
                "state": state,
                "canonical": target,
                "priority": next(
                    (r.priority for r in reviews if r.finding == x.ref), 0
                ),
                "severity": x.severity,
                "abstain": x.basis == "unresolved",
                "refs": list(x.evidence),
            }
        )
        findings.append(
            {
                "id": case["id"],
                "findings": [r.model_dump(mode="json") for r in results],
                "reviews": [r.model_dump(mode="json") for r in reviews],
            }
        )
    return findings, labels


def package():
    findings, labels = study()
    locked = json.dumps(findings, sort_keys=True, indent=2) + "\n"
    result = score(frozen("reference"), labels)
    result.update(
        hashes=HASHES,
        findings_sha256=sha256(locked.encode()).hexdigest(),
        population="developer synthetic holdout",
        professional_validation="NOT VERIFIED",
        independent_reference=None,
        reviewers=[],
        adjudications=[],
    )
    return locked, json.dumps(result, indent=2, sort_keys=True) + "\n"


def test_frozen_study():
    locked, metrics = package()
    folder = Path(__file__).resolve().parents[1] / "docs/architecture"
    assert locked == (folder / "SGA_SEO_V1_P2_FINDINGS.json").read_text()
    assert metrics == (folder / "SGA_SEO_V1_P2_METRICS.json").read_text()


def test_protocol():
    pop = frozen("holdout")
    for field in ("host", "id", "pages"):
        with pytest.raises(ValueError):
            distinct(pop, [dict(pop[0], **{field: "different"})])
    assert score([], [])["metrics"]["claim_precision"]["rate"] is None
    gold = frozen("reference")
    with pytest.raises(ValueError):
        score(gold, gold[:-1])
    errors = [dict(x) for x in gold]
    errors[0]["state"] = "excluded"
    result = score(gold, errors)
    assert result["binary"]["fp"] == result["binary"]["fn"] == 1
    assert result["errors"][0]["grade"] == "critical"
    with pytest.raises(ValueError):
        adjudicate(gold, errors, {})


def test_graph_and_priority():
    findings = rows(
        capture(
            page("/alpha", canonicals=["/beta"]),
            page("/beta", canonicals=["/gamma"]),
            page("/gamma"),
            page("/low", canonicals=["/low", "/low"]),
            page("/gone", status=410),
        )
    )
    x = findings[0]
    assert (
        x.target == "canonical chain"
        and x.basis == "unresolved"
        and len(x.canonical_path) == 3
    )
    assert "pages[2]" in x.evidence
    reviews = tuple(inv.recommendations(findings))
    verify_actions(findings, reviews)
    assert [v.priority for v in reviews] == [1, 2, 3, 3]
    assert all(v.business_priority == "provisional" for v in reviews)
    for patch in (
        {"priority": 3},
        {"approval_required": False},
        {"dependencies": ()},
        {"benefit": "Guaranteed revenue"},
    ):
        with pytest.raises(ValueError):
            verify_actions(
                findings, (reviews[0].model_copy(update=patch), *reviews[1:])
            )


def test_redirects():
    def branch(path, status):
        return page(
            path, requested_url=ROOT, redirects=[hop(ROOT, ROOT + path[1:], status)]
        )

    x, y = rows(capture(branch("/perm", 308), branch("/temp", 307)))
    assert x.redirect_types == ("permanent",) and y.redirect_types == ("temporary",)
    assert x.indexability == y.indexability == "conflicting" and y.ref in x.evidence


def test_observation_disagreement():
    p = page()
    p.fetched_at -= timedelta(hours=2)
    assert rows(capture(p, page(status=404)))[0].indexability == "conflicting"
    c = capture(page())
    c.robots_evidence.extend(
        capture(page(), policy="User-agent: *\nDisallow: /").robots_evidence
    )
    assert rows(c)[0].access == "conflict"
    x = rows(
        capture(
            page("/folder/ok"),
            policy="User-agent: *\nDisallow: /folder\nAllow: /folder/ok",
        )
    )[0]
    assert x.access == "allow"


def test_partial_inventory():
    c = capture(page())
    c.site_discovery_urls = [c.pages[0].final_url]
    c.site_discovery_complete = True
    ctx = SimpleNamespace(scope=SCOPE, workflow_id=UUID(int=1))
    result = inv.investigate(
        SimpleNamespace(ctx=ctx),
        SimpleNamespace(observed=NOW, digest="a" * 64),
        c,
        (
            SimpleNamespace(checksum="b" * 64),
            a.analyze("technical", a.Dataset(crawl=c), {}),
        ),
        NOW,
    )
    assert (
        result.coverage == "partial" and result.investigation.population == "incomplete"
    )


@pytest.mark.parametrize(
    "change",
    [
        {"url": ROOT + "other"},
        {"observed": NOW},
        {"ref": "pages[9]"},
        {"severity": "info"},
        {"rationale": "unsupported"},
        {"impact": "Double traffic"},
        {"selected": "chosen"},
        {"directives": ()},
        {"indexability": "technically indexable"},
        {"declared": (ROOT + "wrong",)},
    ],
)
def test_independent_rejection(change):
    crawl = capture(page(robots=["noindex"]))
    x = rows(crawl)[0]
    with pytest.raises(ValueError):
        corroborate(crawl, [x.model_copy(update=change)], NOW)


def test_common_mode(monkeypatch):
    crawl = capture(page(robots=["noindex"]))
    monkeypatch.setattr(inv, "directives", lambda p: set())
    bad = list(inv.observations(crawl, NOW))
    assert bad[0].indexability == "technically indexable"
    with pytest.raises(ValueError, match="directive witness"):
        corroborate(crawl, bad, NOW)
