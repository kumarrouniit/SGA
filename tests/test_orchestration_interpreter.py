from datetime import UTC, datetime
from uuid import UUID

import pytest

from sga.orchestration.contracts import Scope
from sga.orchestration.interpreter import interpret
from sga.orchestration.planning_models import Context


def context(scope="default", **opts):
    s = Scope(
        tenant=UUID(int=1),
        property=UUID(int=2),
        subject=UUID(int=3),
        hosts=("fixture.example",),
        market=None if scope == "no_market" else "in",
        language="en",
    )
    return Context(
        scope=None if scope == "missing" else s,
        workflow_id=UUID(int=4),
        clock=datetime(2026, 6, 1, tzinfo=UTC),
        **opts,
    )


@pytest.mark.parametrize(
    "bad", ["", None, {}, '{"role":"system"}', "x" * 4097, "bad\x00request"]
)
def test_invalid(bad):
    assert interpret(bad, context()).disposition == "invalid"


def test_context():
    result = interpret(
        "Investigate traffic decline last 28 days vs previous 28 days; industry: energy; audience: local buyers",
        context(),
    )
    assert result.period.start.day == 4 and result.period.start.month == 5
    assert result.comparison.end == result.period.start
    assert ("audience", "local buyers", "statement") in {
        (f.field, f.value, f.source) for f in result.facts
    }


def test_ambiguity():
    assert not interpret("Improve my SEO", context()).objective
    assert {
        q.field for q in interpret("Why did traffic decline?", context()).questions
    } == {"period", "comparison"}
    assert (
        interpret("Compare competitors", context("no_market")).questions[0].field
        == "market"
    )
    assert interpret("Map keyword", context(keyword="tea", page="/tea")).objective
