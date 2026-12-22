"""Only newly constructed .invalid evidence. Never read study answer files."""

from copy import deepcopy

import p4_calibration as cal
import pytest


@pytest.mark.parametrize("key", ["family", "scenario", "query"])
def test_cross_split_screen(key):
    inputs = deepcopy(cal.INPUTS)
    dev = inputs["development"][0]
    c = inputs["calibration"][0]
    if key == "family":
        candidate = (dev[0], *c[1:])
    elif key == "scenario":
        candidate = (c[0], *dev[1:4], c[4])
    else:
        candidate = (*c[:4], [dev[4][0].upper() + "!", c[4][1]])
    inputs["calibration"][0] = candidate
    with pytest.raises(ValueError, match=key):
        cal.population(inputs)


def test_prelabel(monkeypatch):
    monkeypatch.setattr(cal, "references", lambda: pytest.fail("premature references"))
    monkeypatch.setitem(cal.INPUTS, "calibration", cal.INPUTS["development"])
    with pytest.raises(ValueError, match="collision"):
        cal.study()


@pytest.mark.parametrize(
    "event,args",
    [
        ("open", ("holdout.json",)),
        ("open", ("predictions.json",)),
        ("socket.connect", ()),
        ("subprocess.Popen", ()),
    ],
)
def test_guard(event, args):
    with pytest.raises(RuntimeError):
        cal.offline(event, args)


def test_reproduction():
    result = cal.study()["populations"]
    dev = result["development"]
    cap = result["calibration"]
    assert dev["register"]["evidence_digest"] == cap["register"]["history_digest"]
    for group, pin in [
        (dev, "4f4d70046df2a7b8cd7359ae300cd5e758c0f6fccdd86fb53fcab01ecb99bf6a"),
        (cap, "ac27b559c258eaa457908544bc621c97da7066c97b8497baaf9e43790cdf6f21"),
    ]:
        assert cal.digest(group["cases"]) == pin == group["register"]["evidence_digest"]
        assert len(group["judgments"]) == 6
        assert group["total"]["eligible"] == 30
        assert group["native_probability_missing"] == 30
    assert dev["total"]["decisive"] == 24
    assert cap["total"]["incorrect_abstention"] == 2
    assert cap["keyword_reliability"]["scored"] == 8


def test_missing_is_not_abstention():
    rows = [
        cal.unit("x", None, None, missing=True),
        cal.unit("x", None, None),
        cal.unit("x", 1, None),
        cal.unit("x", 2, 3),
    ]
    r = cal.coverage(rows)
    assert r["effective"] == 0.5 and r["decisive_rate"] == 0.25
    assert r["correct_decisive"] == 0 and r["missing"] == 1
    assert cal.coverage([])["effective"] is None


def test_reliability_arithmetic():
    # Math fixture only. These are not SGA forecasts.
    rows = [cal.unit("x", 1, v, "low") for v in [1, 0]] + [
        cal.unit("x", 1, 1, "medium"),
        cal.unit("x", 1, None, "insufficient"),
        cal.unit("x", 1, 1),
    ]
    r = cal.reliability(rows, {"low": 0.25, "medium": 0.5})
    assert r["scored"] == 3 and r["abstained"] == 1
    assert r["ece"] == pytest.approx(1 / 3)
    assert r["brier"] == pytest.approx((0.75**2 + 0.25**2 + 0.5**2) / 3)
    empty = cal.reliability([], {})
    assert empty["bands"]["low"]["observed"] is None
    assert empty["ece"] is None and empty["brier"] is None


def test_priority_arithmetic():
    r = cal.business()
    assert (r["credited"], r["slots"]) == (15, 18)
    assert r["coverage"] == 4 / 6 and r["excluded_slots"] == 2
    assert [p["credit"] for p in r["records"]] == [5, None, None, 4, 3, 3]


def test_no_action():
    r = cal.priorities([("empty", [], True, ["A"])])
    assert (
        r["primary"] is None and r["false_positive_actions"] == 1 and r["coverage"] == 0
    )


def test_top_five_cap():
    r = cal.priorities([("six", [list("ABCDEF")], True, list("ABCDEF"))])
    assert r["slots"] == r["credited"] == 5


def test_design_effect():
    a, b, c = [cal.design(60, 5, r) for r in (0, 0.25, 1)]
    assert [r["effective_n"] for r in (a, b, c)] == [300, 150, 60]
    assert a["harm_upper_95"] < b["harm_upper_95"] < c["harm_upper_95"]
    assert c["harm_upper_95"] == pytest.approx(1 - 0.05 ** (1 / 60))
    assert a["illustrative_wilson_95"]["accuracy"][0] == pytest.approx(
        0.9192, abs=0.0001
    )
    with pytest.raises(ValueError):
        cal.design(20, 5, 1.1)


@pytest.mark.parametrize("groups,context", [(None, True), (None, False), ([], False)])
def test_unknown_eligibility(groups, context):
    r = cal.priorities([("unknown", groups, context, ["A"])])
    row = r["records"][0]
    assert row["state"] == "priority_unscorable_eligibility"
    assert row["k"] is None and row["credit"] is None
    assert r["unknown_eligibility"] == r["eligible"] == 1
    assert r["no_action"] == r["false_positive_actions"] == 0
    assert r["excluded_slots"] == r["slots"] == r["excluded"] == 0
    assert r["primary"] is None and r["coverage"] == 0


def test_separate_eligibility_denominators():
    r = cal.priorities(
        [
            ("confirmed", [], True, ["A"]),
            ("unranked", [["A"], ["B"]], False, ["B"]),
            ("unknown", [], False, ["A", "B"]),
            ("ranked", [["A"], ["B"]], True, ["A"]),
        ]
    )
    assert [(p["state"], p["k"]) for p in r["records"]] == [
        ("no_action", 0),
        ("priority_unscorable_context", 2),
        ("priority_unscorable_eligibility", None),
        ("rankable", 2),
    ]
    assert r["no_action"] == r["unknown_eligibility"] == r["excluded"] == 1
    assert r["false_positive_actions"] == 1 and r["excluded_slots"] == 2
    assert (r["credited"], r["slots"], r["primary"]) == (1, 2, 0.5)
    assert r["eligible"] == 4 and r["coverage"] == 1 / 4


def test_empty_tie_group_cannot_confirm_zero():
    with pytest.raises(ValueError, match="empty tie group"):
        cal.priorities([("invalid", [[]], True, ["A"])])
