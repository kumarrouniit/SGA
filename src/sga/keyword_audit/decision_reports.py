"""Offline export for comparing two analyses of the same frozen page and keyword set."""

import json
from collections import Counter
from html import escape
from urllib.parse import urlsplit

from sga.keyword_audit.decisions import NONE, READY, RULES


def safe(value):
    text = escape(str(value), quote=False).replace("\n", " ")
    for mark in ("\\", "|", "[", "]", "`", "*", "_", "!"):
        text = text.replace(mark, "\\" + mark)
    return text


def table(head, rows):
    return [
        "| " + " | ".join(safe(x) for x in row) + " |"
        for row in [head, ["---"] * len(head), *rows]
    ]


def counts(items):
    return (
        ", ".join(f"{name} ({count})" for name, count in Counter(items).most_common())
        or "None"
    )


def display_observation(item):
    obs = item["observed"]
    if item["issue"] == "schema" and isinstance(obs, list):
        return " · ".join(
            " / ".join(map(str, x[1:])) + " (" + str(x[0]) + ")" for x in obs
        )
    if isinstance(obs, dict) and "query" in obs and "metrics" in obs:
        sample = obs["metrics"] or {}
        cta = obs.get("cta")
        return (
            f"“{obs['query']}” · {sample.get('impressions')} impressions, {sample.get('clicks')} clicks"
            + (
                f" · “{cta['label']}” ({cta['ref']})"
                if cta
                else " · " + obs.get("reason", "")
            )
        )
    if isinstance(obs, dict) and "heading" in obs:
        return f"Title “{obs['title']}” · H1 “{obs['heading']}”"
    return json.dumps(obs, ensure_ascii=False)


def next_step(item):
    obs = item["observed"]
    if item["issue"] == "schema" and isinstance(obs, list) and obs:
        if obs[0][1] == "price":
            return (
                "Trace the offer to its product and check whether "
                + ", ".join(" ".join(map(str, x[2:])) for x in obs if x[1] == "price")
                + " are visible for that same offer and currency. A shared offer can explain the difference."
            )
        if obs[0][1] == "headline":
            return "Compare the structured headline with the H1 and introduction for meaning. Exact wording need not match."
    if item["issue"] == "journey":
        return f"Start with the query “{obs['query']}”. Check whether “{obs['cta']['label']}” leads to the intended task. Record the first obstacle and compare completion on the original and proposed paths before adopting a change."
    return item["instructions"]


def action_rows(items):
    if not items:
        return ["No actions met these criteria."]
    rows = []
    for key, a in items:
        r = a["rationale"]
        decision = a.get("decision", {})
        rows.extend(
            [
                "",
                f"### {key} · {a['issue'].title()} · {a['priority']}",
                "",
                f"{a['category']} · {safe(a['url'])}",
                "",
                f"- **Evidence** · {safe(a['ref'])} · {safe(a['timestamp'])} · {safe(display_observation(a))}",
                f"- **Interpretation** · {safe(a['reason'])}. Cause · {a['cause']}. Check for {safe(a['exception']).lower()}.",
                f"- **Purpose** · {a['primary']} primary, {', '.join(a['secondary']) or 'no established secondary task'}. {a['business']}.",
                f"- **Priority** · {a['score']} points. {r['reach']} affected page(s). {r['page_impressions'] if r['page_impressions'] is not None else 'No usable'} page impressions in retained history. "
                + ", ".join(f"{k} {v}" for k, v in r["points"].items())
                + ".",
                f"- **Owner and effort** · {a['owner']} · {a['effort']}.",
                f"- **Implementation** · {safe(next_step(a))}"
                + (
                    f" Proposed value · {safe(a['solution'])}"
                    if a["solution"] != a["instructions"]
                    else ""
                ),
                f"- **Decision** · {safe(decision.get('kind', a['category']))} · Confirmed defect {safe(decision.get('confirmed', 'unverified'))} · Outcome unverified.",
                f"- **Withhold changes** · {safe(decision.get('no_intervention', a['exception']))}",
                f"- **Dependencies** · {safe(a['dependencies'])}.",
                f"- **Possible benefit** · {a['benefit']}",
                f"- **Verify** · {a['verification']} {a['measurement']}",
            ]
        )
    return rows


def export_bundle(folder, baseline, review, benchmark, protocol, source_hash):
    """Never overwrite prior exports. Require complete ID parity before comparison."""
    old = {
        m["id"]: m
        for row in baseline["offline_onpage"].values()
        for m in row["alignment"]
    }
    source = {m["id"]: m for m in baseline["mappings"]}
    mappings = review["alignment"]
    profiles = review["profiles"]
    if (
        len(source) != len(mappings)
        or set(source) != {m["id"] for m in mappings}
        or set(profiles) != set(baseline["offline_primary"])
    ):
        raise ValueError("Baseline coverage differs")
    for m in mappings:
        prev = source[m["id"]]
        if m["observed_url"] != prev["url"] or m["query"] != prev["query"]:
            raise ValueError("Mapping identity changed")
    mixed = [m for m in mappings if old.get(m["id"], {}).get("page_task") == "mixed"]
    gaps = [
        m
        for m in mappings
        if old.get(m["id"], {}).get("assessment") == "review topic coverage"
    ]
    associated = [m for m in mappings if m["observed_url"] != m["url"]]
    pairs = [(f"A{i:02}", a) for i, a in enumerate(review["actions"], 1)]
    work = [item for item in pairs if item[1]["category"] != NONE]
    technical = {
        "schema",
        "title",
        "metadata",
        "duplicate",
        "redirect",
        "canonical",
        "indexability",
        "broken",
        "orphan",
        "image",
        "capture",
    }
    ready = [item for item in work if item[1]["category"] == READY]
    site = urlsplit(baseline["live_crawl"]["requested_url"]).hostname
    stamp = f"{site} · Saved crawl `{baseline['crawl_id']}` · {baseline['live_crawl']['completed_at'][:10]} · Offline analysis"

    def document(title):
        return ["# " + title, "", stamp, ""]

    summary = document("Search intent and page fit")
    summary.extend(
        [
            f"**{len(profiles)} pages and {len(mappings)} historical query–page observations reviewed.** {len(ready)} corrections are ready for human implementation. No website changes were made.",
            "",
            f"Of {len(mixed)} previously mixed observations, {sum(x['primary'] == 'mixed' for x in mixed)} still show two substantial purposes. A button can indicate a next step without defining the main purpose of a guide.",
            "",
            "**Page fit** · " + counts(x["classification"] for x in mappings) + ".",
            "",
            f"**Decisions** · {counts(a['category'] for _, a in pairs)}.",
            "",
            "## First reviews",
            "",
        ]
    )
    for key, a in work[:2]:
        summary.append(f"- **{key}** · {safe(a['url'])} · {safe(next_step(a))}")
    summary += [
        "",
        f"{len(associated)} historical URL observations were associated using saved redirect and canonical records. Historical totals were preserved. These findings do not establish ranking or revenue changes.",
        "",
        "[Action register](actions.md) · [Page intent](pages.md) · [Engineering comparison](comparison.md)",
        "",
        "[Keyword alignment](alignment.md) · [Technical recommendations](technical.md) · [Content opportunities](content.md) · [Evidence](evidence.md)",
    ]
    actions = (
        document("Prioritized action register")
        + [
            "Corrections require human approval. Review flags and experiments do not authorize edits. Search demand and conversion effects are unknown.",
            "",
            "Severity contributes 2–6 points. Retained impressions contribute 1 above zero and 2 at 100 or more. Multiple affected pages, possible task friction, an inferred objective and a small ready edit each add one. Direct evidence adds two. Unresolved review dependencies subtract one. High requires at least nine and a confirmed defect or ready correction. Medium starts at five. No-action decisions are held at zero.",
            "",
        ]
        + action_rows(work)
    )
    actions += ["", "## Withheld changes", ""] + table(
        ["ID", "Page", "Check", "Why withheld", "Source"],
        [
            [key, a["url"], a["issue"], a["exception"], a["ref"]]
            for key, a in pairs
            if a["category"] == NONE
        ],
    )
    page_doc = document("Page-level purpose and journey") + [
        "Page labels are inferred from public copy. Transactional includes starting a task. It does not imply a monetary transaction. Business goals need owner confirmation.",
        "",
    ]
    for u, info in profiles.items():
        page_doc.extend(
            [
                f"## {safe(u)}",
                "",
                f"**{info['intent']}** · {info['confidence']} confidence · {', '.join(info['types']) or 'unclassified'}",
                "",
                f"- Secondary · {', '.join(info['secondary']) or 'none established'}",
                f"- Journey · {info['journey']} · {info['business']}",
                f"- Conversion · {info['conversion']}",
                f"- Basis · {info['reason']}",
            ]
        )
        for b in info["basis"][:3]:
            page_doc.append(f"- {safe(b['ref'])} · {safe(b['value'])}")
        for c in info["cta"][:3]:
            page_doc.append(
                f"- {safe(c['ref'])} · {safe(c['label'])} → {', '.join(c['purpose'])}"
            )
        page_doc.append("")
    keyword = document("Keyword-to-page alignment") + [
        "The observed URL retains the original metrics. Associated pages supply current public evidence only. Market references are scoped hypotheses. Transliteration hints never prove strong alignment.",
        "",
    ]
    for m in mappings:
        metric = m["metrics"] or {}
        keyword.extend(
            [
                f"### {m['id']} · {safe(m['query'])}",
                "",
                f"{safe(m['observed_url'])}"
                + (f" → {safe(m['url'])}" if m["url"] != m["observed_url"] else ""),
                "",
                f"**{m['classification']}** · {m['reason']}",
                f"- Query · {m['query_task']} · Page · {m['primary']} · Secondary · {', '.join(m['secondary']) or 'none established'}",
                f"- Search Console · {metric.get('clicks', '—')} clicks, {metric.get('impressions', '—')} impressions, mean position {metric.get('average_position', '—')}. SERP · {', '.join(m['market_refs']) or 'no matching medium-confidence snapshot'}",
                f"- Topic evidence · {safe(', '.join(m.get('matched', [])) or 'none')} · Cross-script hints · {safe(m.get('transliteration_hints') or 'none')}",
            ]
        )
        fit = m.get("fit", {})
        if "topical_relevance" in fit:
            keyword.append(
                f"- Topic · {fit['topical_relevance']} · Entity · {fit['entity_relevance']} · Task · {fit['task_satisfaction']} · Observed capability · {fit['capability']} · Completion unverified"
            )
        for b in m["evidence"][:1]:
            keyword.append(f"- {safe(b['ref'])} · {safe(b['excerpt'])}")
        keyword.append("")
    tech = (
        document("Technical implementation guidance")
        + ["## Implementation-ready corrections", ""]
        + action_rows(ready)
        + ["", "## Confirmed defects and technical reviews", ""]
        + action_rows(
            [
                (k, a)
                for k, a in work
                if a["issue"] in technical and a["category"] != READY
            ]
        )
    )
    content = (
        document("Content optimization and experiments")
        + [
            "Check the public passage and intended audience before briefing new copy. A spelling variant alone is insufficient.",
            "",
        ]
        + action_rows(
            [
                (k, a)
                for k, a in work
                if a["issue"] not in technical and a["category"] != READY
            ]
        )
    )
    appendix = (
        document("Evidence and decision boundaries")
        + [
            f"Source archive SHA-256 · `{source_hash}`",
            "",
            "The JSON retains the original crawl, adaptive content, Search Console history and snapshots. For primary sections use the final URL from the cited page index to find the adaptive record. K IDs retain source row indices. S references are one-based snapshot indices.",
            "",
            "## Required evidence and reasons to withhold an edit",
            "",
        ]
        + table(
            ["Check", "Required evidence", "Exclusion or review"],
            [[k, v[0], v[1]] for k, v in RULES.items()],
        )
    )
    appendix += ["", "## Canonical associations", ""] + table(
        ["Observed", "HTTP", "Destination", "Checked", "Self canonical"],
        [
            [u, x["status"], x["target"], x["checked"], x["canonical"]]
            for u, x in review["protocol"].items()
        ],
    )
    appendix += ["", "## Decision evidence", ""]
    for key, a in pairs:
        appendix += [
            f"- {key} · {safe(a['url'])} · {safe(a['ref'])} · {safe(display_observation(a))}"
        ]
    comp = (
        document("Engineering comparison")
        + [
            "No crawl, external model call or paid enrichment was used. This compares a change in interpretation against identical source observations.",
            "",
        ]
        + table(
            ["Cohort", "Baseline", "Re-evaluation"],
            [
                [
                    "Pages",
                    len(profiles),
                    counts(x["intent"] for x in profiles.values()),
                ],
                ["Previously mixed", len(mixed), counts(m["primary"] for m in mixed)],
                [
                    "Previous topic reviews",
                    len(gaps),
                    counts(m["classification"] for m in gaps),
                ],
                [
                    "Unmatched URL observations",
                    sum(m["id"] not in old for m in baseline["mappings"]),
                    f"{len(associated)} associated",
                ],
                [
                    "Structured data reviews",
                    sum(
                        len(x["markup_review"]) > 0
                        for x in baseline["offline_onpage"].values()
                    ),
                    counts(a["category"] for _, a in pairs if a["issue"] == "schema"),
                ],
                [
                    "Link opportunities",
                    sum(
                        len(x["link_reviews"])
                        for x in baseline["offline_onpage"].values()
                    ),
                    counts(a["category"] for _, a in pairs if a["issue"] == "link"),
                ],
                [
                    "Ready",
                    sum(
                        f["status"] == "Ready"
                        for x in baseline["offline_onpage"].values()
                        for f in x["issues"]
                    ),
                    len(ready),
                ],
            ],
        )
    )
    comp += [
        "",
        f"Priority calculations exclude {len(review['quarantined_indices'])} colliding protocol observations. Retained impression input · {sum(review['ranking_impressions'].values())}. The historical series remains unchanged. No same-day rows were summed across protocol variants.",
        "",
        "A title or H1 signal contributes four points, early copy two and later evidence one with capped contributions. Type cues and paired task-entry evidence can contribute separately. Mixed requires two anchored signals with corroboration and at least 70% of the leading score. These weights are heuristics, not calibrated probabilities.",
        "",
        "## Developer-authored evaluation",
        "",
        benchmark["origin"]
        + ". No independent human labels were available for the new decisions. Intent micro metrics exclude unknown as a positive class. The correction benchmark measures only missing or redundant title cases.",
        "",
    ]
    comp += table(
        ["Measure", "N", "Accuracy", "Precision", "Recall", "FP", "FN", "Abstention"],
        [
            [
                key,
                b["n"],
                f"{b['accuracy']:.1%}",
                f"{r['precision']:.1%}",
                f"{r['recall']:.1%}",
                r["fp"],
                r["fn"],
                f"{b['abstention']:.1%}",
            ]
            for key, b, r in [
                ("Intent", benchmark["intent"], benchmark["intent"]["micro"]),
                (
                    "Ready title correction",
                    benchmark["defect"],
                    benchmark["defect"]["labels"]["True"],
                ),
            ]
        ],
    )
    comp += ["", "## Fixture errors", ""] + [
        f"- {r['industry']} · {safe(r['title'])} · expected {r['expected']}, got {r['predicted']}. Defect present {r['defect']}, ready {r['ready']}."
        for r in benchmark["cases"]
        if r["expected"] != r["predicted"] or r["defect"] != r["ready"]
    ]
    comp += ["", "## Previous topic reviews", ""] + table(
        ["ID", "Query", "New result"],
        [[m["id"], m["query"], m["classification"]] for m in gaps],
    )
    folder.mkdir(exist_ok=False, mode=0o700)
    for name, lines in {
        "executive": summary,
        "actions": actions,
        "pages": page_doc,
        "alignment": keyword,
        "technical": tech,
        "content": content,
        "evidence": appendix,
        "comparison": comp,
    }.items():
        (folder / f"{name}.md").write_text("\n".join(lines) + "\n", encoding="utf8")
    (folder / "evidence.json").write_text(
        json.dumps(
            {
                "baseline": baseline,
                "source_sha256": source_hash,
                "protocol_observations": protocol,
                "review": review,
                "benchmark": benchmark,
                "rules": RULES,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf8",
    )
