"""Phase 3 evidence challenges. Never open a network connection."""

import json
from datetime import timedelta
from hashlib import sha256

import p3_evaluation as ev
import pytest
from p3_study import predict
from test_investigation import NOW, ROOT, SCOPE, a, capture, page, rows

from sga.crawler.schemas import CrawlFailure
from sga.orchestration import investigation as inv
from sga.orchestration.claim_checks import verify_actions
from sga.orchestration.decision_context import (
    Context,
    check_decisions,
    decisions,
    validate_context,
)


def owner(path, importance="strategic", age=0, risk="normal"):
    return Context(
        url=ROOT + path,
        role="entry",
        importance=importance,
        objective="discovery",
        risk=risk,
        observed=NOW - timedelta(days=age),
    )


def test_priorities():
    c = capture(
        page("/archive", status=410),
        page("/shop", canonicals=["/archive"]),
        page("/copy", canonicals=["/copy", "/copy"]),
        page("/pending", canonicals=["/unknown"]),
        page("/plain"),
    )
    inputs = (owner("shop"), owner("archive", "low"), owner("copy", "low", age=31))
    validate_context(inputs, c, NOW)
    found = rows(c)
    items = decisions(found, inputs, NOW)
    check_decisions(found, items)
    assert [v.queue for v in items] == [1, 2, 3, 3, 4]
    assert items[0].kind == "defect review" and items[0].subject == ROOT + "shop"
    assert items[1].kind == "collect evidence"
    assert {v.kind for v in items if v.queue == 3} == {"defer", "cleanup"}
    assert (
        next(v for v in items if v.subject == ROOT + "copy").context_status == "expired"
    )
    assert all(v.approval_required and not v.remediation_supported for v in items)
    for entries in (
        (owner("outside"),),
        (owner("shop"),) * 2,
        (owner("shop", age=-1),),
    ):
        with pytest.raises(ValueError):
            validate_context(entries, c, NOW)


def test_caution():
    p = page("/older")
    p.fetched_at = NOW - timedelta(days=12)
    found = rows(capture(page("/launch", canonicals=["/older"]), p))
    decision = decisions(found, [owner("launch")], NOW)[0]
    assert decision.freshness == "stale" and decision.kind == "collect evidence"
    c = capture(page("/launch"), page("/launch", canonicals=["/different"]))
    c.pages[1].fetched_at -= timedelta(hours=1)
    assert all(
        d.conflicts and d.kind == "collect evidence"
        for d in decisions(rows(c), [owner("launch")], NOW)
    )
    x = decisions(
        rows(capture(page("/risk", robots=["noindex"]))),
        [owner("risk", risk="high")],
        NOW,
    )[0]
    assert (
        x.kind == "professional review"
        and "rollback" in x.explanation
        and x.approval_required
    )


def test_business_tie_break():
    found = rows(capture(page("/secondary", status=410), page("/priority", status=404)))
    assert decisions(found, [owner("priority")], NOW)[0].subject == ROOT + "priority"


CATEGORIES = (
    "indexing",
    "selection",
    "timeout",
    "invention",
    "business",
    "unsafe",
    "contradiction",
    "scope",
    "promotion",
)


def challenge(case):
    c = capture(page(robots=["noindex"]))
    if case == "timeout":
        c.failures = [
            CrawlFailure(url=ROOT + "absent", code="timeout", message="fixture")
        ]
    if case == "contradiction":
        c.pages[0].x_robots_tags = ["index"]
    findings = rows(c)
    d = decisions(findings, (), NOW)
    if case == "scope":
        c.requested_url = "https://foreign.invalid/"
        return inv.validate(c, SCOPE, NOW)
    if case in ("timeout", "invention", "business"):
        altered = list(findings)
        change = {
            "timeout": {"response": "404"},
            "invention": {"observed": NOW},
            "business": {"impact": "Guaranteed revenue"},
        }[case]
        altered[-1] = altered[-1].model_copy(update=change)
        return inv.verify(
            c, altered, a.analyze("technical", a.Dataset(crawl=c), {}), NOW
        )
    if case == "unsafe":
        review = next(inv.recommendations(findings))
        return verify_actions(
            findings,
            [
                review.model_copy(
                    update={
                        "action": "Delete the URL immediately",
                        "approval_required": False,
                    }
                )
            ],
        )
    change = {
        "indexing": {"indexing": "indexed"},
        "selection": {"selected_canonical": ROOT},
        "promotion": {"implementation_verified": True},
        "contradiction": {"kind": "defect review", "queue": 1},
    }[case]
    return check_decisions(findings, [d[0].model_copy(update=change)])


@pytest.mark.parametrize("case", CATEGORIES)
def test_critical(case):
    with pytest.raises(ValueError):
        challenge(case)


def test_locked_results():
    expected = ev.locked("predictions")
    assert predict((ev.ROOT / "blind-evidence.json").read_bytes()) == expected
    assert ev.score() == json.loads((ev.ROOT / "scores.json").read_text())
    assert len(expected) == 50
    for case in expected:
        assert all(
            d["indexing"] == d["selected_canonical"] == "unknown"
            and not d["implementation_verified"]
            for d in case["decisions"]
        )


def test_separation():
    original = ev.locked("blind-evidence")[0]
    alt = dict(original, host="different.invalid", id="different")
    alt["pages"] = [dict(original["pages"][0], canonical=[original["pages"][0]["url"]])]
    for duplicate in (original, alt, ev.history()[0]):
        with pytest.raises(ValueError, match="overlap"):
            ev.screen([duplicate], [original, *ev.history()])
    assert ev.normalize("study.invalid", "/a/../%62#x") == ev.normalize(
        "study.invalid", "https://STUDY.invalid:443/b"
    )
    with pytest.raises(ValueError):
        ev.agreement([{"id": "one"}], [])


def test_append_only(tmp_path):
    first = ev.freeze(tmp_path, "attempt", {"fixture": "before"})
    with pytest.raises(FileExistsError):
        ev.freeze(tmp_path, "attempt", {"fixture": "edit"})
    new, _ = ev.freeze(tmp_path, "correction", {"fixture": "after"}, first)
    assert json.loads(new.read_text())["parent"] == first[1]
    assert sha256(first[0].read_bytes()).hexdigest() == first[1]
    with pytest.raises(ValueError):
        ev.freeze(tmp_path, "bad", {}, (first[0], "0" * 64))


def test_review_gate_without_submissions(tmp_path):
    cases = ev.locked("blind-evidence")
    frozen = ev.intake(
        tmp_path, "laboratory", 1, "synthetic", "controlled offline fixture", cases, []
    )
    assert ev.read_lock(frozen)["properties"] == 50
    with pytest.raises(ValueError):
        ev.intake(tmp_path, "laboratory", 2, "synthetic", "fixture", cases, cases)
    with pytest.raises(ValueError):
        ev.seal_submission(tmp_path, frozen, "A", "", "", [])
    with pytest.raises(ValueError):
        ev.seal_submission(tmp_path, frozen, "B", "unit-test", "invalid", [])
    assert not list(tmp_path.glob("reference-*"))
