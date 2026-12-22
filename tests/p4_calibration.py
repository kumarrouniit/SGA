"""Offline synthetic development study. Run with PYTHONPATH=src python -B tests/p4_calibration.py."""

import json
import math
import sys
from collections import Counter
from datetime import UTC, datetime
from statistics import NormalDist

from p3_evaluation import digest, screen

NOW = datetime(2025, 1, 1, tzinfo=UTC)
ALLOW = "User-agent: *\nAllow: /"
DENY = "User-agent: *\nDisallow: /"
TASKS = ("technical_response", "robots_access", "indexability", "keyword_intent")
# One site family per scenario. Paired queries share a family, not independent trials.
INPUTS = {
    "development": [
        ("mill", 200, ALLOW, [], ["how to mill flour", "flour"]),
        ("kiln", 200, DENY, [], ["pottery lessons near me", "kiln repair nearby"]),
        (
            "forge",
            200,
            ALLOW,
            ["noindex"],
            ["buy a steel anvil", "order a blacksmith hammer"],
        ),
        ("reed", 403, ALLOW, [], ["compare reed cutters", "best cane trimmers"]),
        ("loom", 429, ALLOW, [], ["what is a loom", "weaving guide"]),
        ("moss", 200, None, [], ["moss", "terrarium"]),
    ],
    "calibration": [
        (
            "sail",
            200,
            DENY + "\nUser-agent: Googlebot*\nAllow: /",
            ["none"],
            ["sailcloth prices", "sailcloth vs canvas"],
        ),
        (
            "glaze",
            200,
            ALLOW + "\nUser-agent: Googlebot/2.1\nDisallow: /",
            ["noindex"],
            ["where can I get glaze locally", "glaze shop around me"],
        ),
        (
            "rivet",
            200,
            ALLOW,
            ["index", "noindex"],
            ["rivet fitting instructions", "explain pop rivets"],
        ),
        (
            "flute",
            404,
            ALLOW,
            [],
            ["reserve a flute lesson", "enroll in flute training"],
        ),
        ("orchard", 503, ALLOW, [], ["orchard", "pear"]),
        (
            "quartz",
            200,
            "User-agent: *\nDisallow: /quartz\nAllow: /quartz$",
            [],
            ["crystal atlas login", "crystal atlas official website"],
        ),
    ],
}


def population(inputs):
    from sga.keyword_audit.intent import normalize

    groups = {}
    seen = set()
    previous = []
    for split, rows in inputs.items():
        cases = []
        for family, status, policy, meta, queries in rows:
            path = "/" + family
            scenario = digest(
                [
                    status,
                    policy.replace(path, "/{family}").strip() if policy else None,
                    sorted(meta),
                ]
            )
            for key in [
                ("family", family.casefold()),
                ("scenario", scenario),
                *(("query", normalize(q)) for q in queries),
            ]:
                if key in seen:
                    raise ValueError("population collision: " + key[0])
                seen.add(key)
            cases.append(
                {
                    "id": family,
                    "host": family + ".invalid",
                    "scenario": scenario,
                    "policy": policy,
                    "queries": queries,
                    "pages": [
                        {
                            "url": path,
                            "status": status,
                            "meta": meta,
                            "canonical": [path],
                        }
                    ],
                }
            )
        # screen is pure. Never use intake/history or the P3 runner here.
        groups[split] = {"register": screen(cases, previous), "cases": cases}
        previous.extend(cases)
    return groups


def references():
    # Synthetic oracle, never derived from observed outputs. None means evidence insufficient.
    eligible = "technically indexable"
    excluded = "explicitly non-indexable"
    restricted = "potentially restricted"
    return {
        "mill": ("allow", eligible, ["informational", None]),
        "kiln": ("disallow", restricted, ["local", "local"]),
        "forge": ("allow", excluded, ["transactional", "transactional"]),
        "reed": ("allow", excluded, ["commercial", "commercial"]),
        "loom": ("allow", None, ["informational", "informational"]),
        "moss": (None, None, [None, None]),
        "sail": ("allow", excluded, ["commercial", "commercial"]),
        "glaze": ("disallow", restricted, ["local", "local"]),
        "rivet": ("allow", "conflicting", ["informational", "informational"]),
        "flute": ("allow", excluded, ["transactional", "transactional"]),
        "orchard": ("allow", None, [None, None]),
        "quartz": ("allow", eligible, ["navigational", "navigational"]),
    }


def unit(task, expected, actual, band=None, missing=False):
    state = (
        "missing"
        if missing
        else "decisive"
        if actual is not None
        else "justified"
        if expected is None
        else "incorrect_abstention"
    )
    return {
        "task": task,
        "expected": expected,
        "actual": actual,
        "state": state,
        "band": band,
        "correct": actual == expected if state == "decisive" else None,
    }


def measure(case, reference):
    from sga.crawler.schemas import CrawlResponse, PageEvidence, RobotsPolicyEvidence
    from sga.keyword_audit.intent import interpret
    from sga.orchestration.investigation import observations

    root = "https://" + case["host"]
    record = case["pages"][0]
    address = root + record["url"]
    page = PageEvidence(
        final_url=address,
        http_status=record["status"],
        headings=[],
        meta_robots=record["meta"],
        canonical_declarations=record["canonical"],
        indexability_declarations_complete=True,
        internal_links=[],
        outbound_links=[],
        images=[],
        main_text="",
        word_count=0,
        fetched_at=NOW,
        content_fingerprint=digest(record),
    )
    robots = root + "/robots.txt"
    policies = (
        []
        if case["policy"] is None
        else [
            RobotsPolicyEvidence(
                url=robots,
                final_url=robots,
                http_status=200,
                user_agent="Googlebot",
                content=case["policy"],
                captured_at=NOW,
            )
        ]
    )
    crawl = CrawlResponse(
        requested_url=address,
        pages=[page],
        robots_evidence=policies,
        failures=[],
        request_count=1 + len(policies),
        elapsed_ms=1,
        completed_at=NOW,
    )
    findings = list(observations(crawl, NOW))
    if len(findings) > 1:
        raise ValueError("unexpected finding count")
    access, state, intents = reference
    predictions = [None] * 3
    if findings:
        x = findings[0]
        predictions = [
            x.response,
            None if x.access == "unknown" else x.access,
            None if x.indexability == "insufficient" else x.indexability,
        ]
    units = [
        unit(task, expected, actual, missing=not findings)
        for task, expected, actual in zip(
            TASKS[:3], [str(record["status"]), access, state], predictions, strict=True
        )
    ]
    for query, target in zip(case["queries"], intents, strict=True):
        result = interpret(query)
        units.append(
            unit(
                TASKS[3],
                target,
                None if result.primary == "unknown" else result.primary,
                result.confidence,
            )
        )
    return units


def ratio(a, b):
    return a / b if b else None


def coverage(rows):
    counts = Counter(r["state"] for r in rows)
    n = len(rows)
    return {
        "eligible": n,
        "decisive": counts["decisive"],
        "correct_decisive": sum(r["correct"] is True for r in rows),
        "justified": counts["justified"],
        "incorrect_abstention": counts["incorrect_abstention"],
        "missing": counts["missing"],
        "effective": ratio(counts["decisive"] + counts["justified"], n),
        "decisive_rate": ratio(counts["decisive"], n),
    }


def reliability(rows, forecast):
    """Development frequencies are a study-only proxy, never native SGA probabilities."""
    bands = {}
    squared = absolute = 0
    scored = 0
    for name in ("low", "medium", "insufficient", None):
        group = [r for r in rows if r["band"] == name]
        values = [int(r["correct"]) for r in group if r["state"] == "decisive"]
        p = forecast.get(name)
        y = ratio(sum(values), len(values))
        bands[name or "unbanded"] = {
            "n": len(group),
            "decisive": len(values),
            "observed": y,
            "proxy": p,
        }
        if p is not None and values:
            absolute += len(values) * abs(p - y)
            squared += sum((p - v) ** 2 for v in values)
            scored += len(values)
    return {
        "bands": bands,
        "scored": scored,
        "native_probabilities": 0,
        "missing_native": len(rows),
        "abstained": sum(
            r["state"] in {"justified", "incorrect_abstention"} for r in rows
        ),
        "ece": ratio(absolute, scored),
        "brier": ratio(squared, scored),
    }


def priorities(properties):
    """None means unknown eligibility. Empty groups require affirmative context
    to confirm zero actions. Nonempty groups establish eligibility independently
    of whether context permits ordering the tied action groups.
    """
    unknown = 0
    credited = slots = rankable = excluded = potential = no_action = false_positive = 0
    records = []
    for family, groups, context, ranking in properties:
        if groups is not None and any(not group for group in groups):
            raise ValueError("empty tie group")
        actions = [item for group in (groups or []) for item in group]
        if len(actions) != len(set(actions)):
            raise ValueError("duplicate reference")
        k = min(5, len(actions))
        if groups is None or (not k and context is not True):
            unknown += 1
            state = "priority_unscorable_eligibility"
            k = None
            score = None
        elif not k:
            no_action += 1
            false_positive += len(ranking)
            state = "no_action"
            score = None
        elif not context:
            excluded += 1
            potential += k
            state = "priority_unscorable_context"
            score = None
        else:
            bands = [group for group in groups for _ in group]
            score = sum(
                item in bands[i] and item not in ranking[:i]
                for i, item in enumerate(ranking[:k])
            )
            credited += score
            slots += k
            rankable += 1
            state = "rankable"
        records.append(
            {
                "family": family,
                "groups": groups,
                "ranking": ranking,
                "state": state,
                "k": k,
                "credit": score,
            }
        )
    return {
        "kind": "illustrative only",
        "records": records,
        "eligible": len(records),
        "rankable": rankable,
        "coverage": ratio(rankable, len(records)),
        "excluded": excluded,
        "excluded_slots": potential,
        "unknown_eligibility": unknown,
        "no_action": no_action,
        "false_positive_actions": false_positive,
        "credited": credited,
        "slots": slots,
        "primary": ratio(credited, slots),
    }


def business():
    five = [[x] for x in "ABCDE"]
    return priorities(
        [
            ("complete", five, True, list("ABCDE")),
            ("incomplete", five[:2], False, ["A"]),
            ("no_action", [], True, []),
            ("duplicate", five, True, list("AACDE")),
            ("missing", five, True, list("ABC")),
            ("tied", [["A", "B"], ["C"]], True, list("BAC")),
        ]
    )


def wilson(rate, n):
    z = NormalDist().inv_cdf(0.975)
    scale = 1 + z * z / n
    mid = (rate + z * z / (2 * n)) / scale
    delta = z * math.sqrt(rate * (1 - rate) / n + z * z / (4 * n * n)) / scale
    return [max(0.0, mid - delta), min(1.0, mid + delta)]


def design(properties, m, icc):
    if properties <= 0 or m <= 0 or not 0 <= icc <= 1:
        raise ValueError("design")
    deff = 1 + (m - 1) * icc
    n = properties * m / deff
    return {
        "properties": properties,
        "units_per_property": m,
        "icc": icc,
        "design_effect": deff,
        "effective_n": n,
        "illustrative_wilson_95": {
            name: wilson(p, n)
            for name, p in (
                ("accuracy", 0.95),
                ("recommendations", 0.90),
                ("priorities", 0.85),
            )
        },
        "provenance_lower_95": 0.05 ** (1 / n),
        "harm_upper_95": 1 - 0.05 ** (1 / n),
        "any_event_property_upper_95": 1 - 0.05 ** (1 / properties),
    }


def study():
    groups = population(INPUTS)
    truth = references()
    if {c["id"] for g in groups.values() for c in g["cases"]} != set(truth):
        raise ValueError("reference population mismatch")
    proxy = {}
    for split in ("development", "calibration"):
        group = groups[split]
        units = []
        group["judgments"] = {}
        for case in group["cases"]:
            group["judgments"][case["id"]] = measure(case, truth[case["id"]])
            units.extend(group["judgments"][case["id"]])
        group["judgment_digest"] = digest(group["judgments"])
        group["coverage"] = {
            t: coverage([r for r in units if r["task"] == t]) for t in TASKS
        }
        group["total"] = coverage(units)
        group["native_probability_missing"] = len(units)
        keywords = [r for r in units if r["task"] == TASKS[3]]
        group["keyword_reliability"] = reliability(keywords, proxy)
        if split == "development":
            proxy = {
                k: v["observed"]
                for k, v in group["keyword_reliability"]["bands"].items()
                if k in ("low", "medium") and v["observed"] is not None
            }
    return {
        "kind": "synthetic only",
        "development_proxy_digest": digest(proxy),
        "populations": groups,
        "reference_digest": digest(truth),
        "illustrative_priorities": business(),
        "illustrative_design": [
            design(n, 5, rho) for n in (20, 60, 200) for rho in (0, 0.25, 0.5, 1)
        ],
    }


def offline(event, args):
    if event.startswith("socket.") or event in ("subprocess.Popen", "os.system"):
        raise RuntimeError("offline study")
    if event == "open" and any(
        part in str(args[0]).lower()
        for part in (
            "holdout",
            "blind-evidence",
            "synthetic-checks",
            "predictions.json",
        )
    ):
        raise RuntimeError("restricted fixture")


if __name__ == "__main__":
    sys.addaudithook(offline)
    print(json.dumps(study(), indent=2, sort_keys=True, allow_nan=False))
