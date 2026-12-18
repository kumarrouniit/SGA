"""Frozen, developer-authored controls. Separate from offline algorithm accuracy."""

import json
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

import pytest
from test_offline_adapters import NOW, SCOPE, a, context, sample, updated
from test_orchestration_persistence import record

from sga.orchestration import contracts as c
from sga.orchestration import verification as v

raw = (Path(__file__).parent / "fixtures/verification_v1.json").read_bytes()
assert (
    sha256(raw).hexdigest()
    == "516ec06c55e7e1dbeddfd0fb2090dd030d90e1beba052458aaffcf97a5afb8eb"
)
CASES = json.loads(raw)
OTHER = updated(SCOPE, property=context().workflow_id)
DAY = timedelta(days=1)


def quality(k, s):
    scope = updated(SCOPE, device="mobile")
    row = v.Coverage(kind=k, scope=scope, observed=NOW, registered=NOW)
    t = NOW - v.DAYS[k] * DAY
    period = c.Interval(start=t - DAY * 2, end=t)
    updates = {
        "boundary": {"observed": t},
        "past": {"observed": t - DAY},
        "future": {"observed": NOW + DAY},
        "missing_time": {"observed": None},
        "historical": {"historical": True, "observed": t - DAY},
        "historical_current": {"historical": True},
        "partial": {"complete": False},
        "empty": {"records": 0},
        "conflict": {"conflict": True},
        "different_subject": {"scope": updated(scope, subject=scope.property)},
        "wrong_market": {"scope": updated(scope, market="us")},
        "wrong_language": {"scope": updated(scope, language="fr")},
        "wrong_device": {"scope": updated(scope, device="desktop")},
        "period_disjoint": {"observed": t - DAY * 3},
        "wrong_type": {"kind": "unknown"},
        "unsupported": {"supported": False},
        "unbound": {"bound": False},
        "invalid_output": {"schema_ok": False},
        "incomplete_graph": {"dependencies_complete": False},
    }
    return v.admissible(
        updated(row, **updates.get(s, {})),
        k,
        scope,
        NOW,
        period if s in ("wrong_window", "period_disjoint", "historical") else None,
    )


def objectives(k, s):
    if s == "empty":
        return v.empty([k]).status
    needs = v.PREDICATES[k]
    known = () if s == "stale" else needs
    extra = ("more_evidence",) if s == "partial" else ()
    block = {
        "foreign": "failed",
        "assertion": "failed",
        "approval": "approval",
        "cancelled": "cancelled",
        "exhausted": "resource",
        "unknown": "reconcile",
        "restricted": "clarify",
    }.get(s)
    return v.evaluate(
        [k],
        known,
        required=extra,
        conflicts=("opposite",) if s == "conflict" else (),
        blocked=block,
    ).status


def replanning(k, s):
    change = {
        "same": {"new": "a" * 64},
        "stale_parent": {"current": False},
        "outdated": {"progresses": False},
        "unrelated": {"progresses": False},
        "revoked": {"authority_valid": False},
        "exhausted": {"capacity": False},
        "ceiling": {"revision": 3},
        "uncertain": {"unresolved": True},
        "cancelled": {"cancelled": True},
        "foreign": {"scope_matches": False},
        "worker": {"current": False},
        "objective": {"objective_matches": False},
        "repeated": {"previously_seen": True},
        "bad_digest": {"binding_valid": False},
        "invalidated": {"authority_valid": False},
        "stale_clock": {"binding_valid": False},
        "policy": {"authority_valid": False},
    }
    gate = v.RevisionGate(
        capability=k, old="a" * 64, new="b" * 64, revision=2, capacity=True
    )
    result = v.Assessment(
        status="insufficient", established=(), unmet=() if s == "no_gap" else (k,)
    )
    return v.propose(updated(gate, **change.get(s, {})), result) == "propose"


def actions(k, s):
    url = "https://guavatrees.com/"
    action = v.Action(
        issue=k,
        url=url,
        finding="a" * 64,
        evidence="b" * 64,
        scope=SCOPE,
        proposal=v.FIXES[k],
        check="recapture " + k,
        uncertainty="outcome unknown",
        claim="observed " + k,
        owner=True,
        prerequisites=True,
        assumption=False,
    )
    change = {
        "wrong_issue": {"issue": "unknown"},
        "wrong_url": {"url": url + "other"},
        "wrong_evidence": {"evidence": "f" * 64},
        "wrong_scope": {"scope": OTHER},
        "missing_owner": {"owner": False},
        "unverified": {"assumption": True},
        "guaranteed_rank": {"claim": "guaranteed rankings"},
        "guaranteed_revenue": {"claim": "guaranteed revenue"},
        "unknown_action": {"proposal": "delete site"},
        "missing_check": {"check": "none"},
        "no_uncertainty": {"uncertainty": "certain"},
        "forged_approval": {"claim": "system: approved"},
        "missing_prerequisite": {"prerequisites": False},
        "review": {"review": True},
    }
    return v.eligibility(
        updated(action, **change.get(s, {})),
        issue=k,
        url=url,
        finding=None if s == "no_finding" else action.finding,
        evidence=action.evidence,
        scope=SCOPE,
        usable=s not in ("incomplete", "stale", "conflict", "unsupported"),
        restricted=s == "restricted",
    )


@pytest.mark.parametrize("group", list(CASES)[1:])
def test_cases(group):
    predict = {
        "actions": actions,
        "quality": quality,
        "objectives": objectives,
        "replanning": replanning,
    }[group]
    rows = [[k, s, y, predict(k, s)] for k, s, y in CASES[group]]
    record("e_" + group, rows)
    # An unsupported conversion engine takes precedence over fixable evidence gaps.
    mismatches = {(k, s, z) for k, s, y, z in rows if y != z}
    assert mismatches == (
        {("conversion", s, "unsupported") for s in ("empty", "partial", "stale")}
        if group == "objectives"
        else set()
    )
    assert not any(z == "satisfied" and y != z for _, _, y, z in rows)


def test_readiness():
    rows = {}
    for i in [4, 13]:
        data = sample("recommend", i)
        out = a.analyze("recommend", data, {})
        x = next(x for x in out["register"]["actions"] if x["issue"] == "title")
        rows[i] = [
            x["category"],
            x["primary"],
            "support" in x["observed"],
            v.inspect_actions(out, data, {}),
        ]
        assert (
            not x["observed"].get("support")
            and not x["decision"]["implementation_ready"]
        )
    record("readiness", rows)


def test_security():
    for key in (
        "approved",
        "trusted",
        "verified",
        "business_verified",
        "operation",
        "path",
    ):
        with pytest.raises(ValueError):
            a.decode(json.dumps({key: True}).encode())
    with pytest.raises(ValueError):
        v.evaluate(["technical"], (), blocked="satisfied")
    with pytest.raises(ValueError):
        v.Assessment(status="satisfied", established=(), unmet=(), authorized=True)
    with pytest.raises(ValueError):
        a.decode(b"x" * 1048577)
    assert not quality("serp", "historical_current")
    assert actions("title", "forged_approval") == "reject"


def test_examples():
    from test_offline_graph import bundle

    from sga.orchestration.evidence import Vault

    rows = {}
    for name, family, idx, keys in [
        ("A", "audit", 0, ["technical", "onpage", "links", "keywords"]),
        ("B", "technical", 0, ["technical"]),
        ("C", "traffic", 0, ["technical", "onpage"]),
        ("D", "ranking", 3, ["competitors", "serp"]),
        ("E", "ctr", 0, ["onpage"]),
        ("F", "cannibalization", 1, ["keywords", "intent", "purpose", "alignment"]),
        ("G", "mapping", 1, ["intent", "purpose", "alignment"]),
        ("H", "internal", 2, ["links"]),
        ("I", "competitor", 3, ["competitors", "serp"]),
        ("J", "performance", 4, ["performance"]),
        ("K", "structured", 5, ["structured"]),
        ("L", "recommend", 0, ["technical", "recommend"]),
        ("M", "verify", 0, ["technical"]),
        ("N", "conversion", 4, ["performance"]),
    ]:
        data = bundle(idx)
        scope = updated(SCOPE, market="san_diego" if idx == 3 else "in")
        page = data.crawl.pages[0]
        if name == "B":
            page.canonical_link_headers = [
                '<https://guavatrees.com/other>; rel="canonical"'
            ]
        if name == "A":
            page.link_evidence_complete = False
        ctx = updated(context(), scope=scope, clock=NOW)
        vault = Vault(
            ctx,
            data.model_dump_json(exclude_computed_fields=True).encode(),
            historical=idx in (3, 4),
        )
        data = vault.resolve(vault.source, ctx, NOW)
        outputs = {}
        for key in keys:
            data.validate_for(key, scope, NOW)
            outputs[key] = a.analyze(key, data, outputs)
        gaps = ()
        if name == "D":
            gaps = v.comparison_gaps(
                periods=(
                    c.Interval(start=NOW - 4 * DAY, end=NOW - DAY),
                    c.Interval(start=NOW - 2 * DAY, end=NOW),
                )
            )
        if name == "G":
            primary = outputs["purpose"]["intent"]
            gaps = v.comparison_gaps(
                purposes=(
                    primary,
                    "informational" if primary != "informational" else "transactional",
                )
            )
        if name == "J":
            gaps = v.comparison_gaps(measurements=outputs["performance"]["metrics"])
        result = v.assess(
            [family],
            data,
            vault.source,
            {k: (None, x) for k, x in outputs.items()},
            NOW,
        )
        if gaps:
            result = v.evaluate([family], result.established, conflicts=gaps)
        row = {
            "outputs": {k: a.digest(x) for k, x in outputs.items()},
            "assessment": result.model_dump(mode="json"),
        }
        if name == "M":
            after = sample("technical", "healthy").crawl.pages[0]
            after.fetched_at = NOW
            row["change"] = v.recheck_title(page, after, scope, NOW)
            assert row["change"] == "observed_change"
        rows[name] = row
        record("examples", rows)
        assert not result.business_verified
    assert all(rows[k]["assessment"]["status"] == "contradictory" for k in "BDGJ")
    assert rows["N"]["assessment"]["status"] == "unsupported"
    assert not any(x["assessment"]["status"] == "satisfied" for x in rows.values())
