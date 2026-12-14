"""Client-facing keyword plan. All untrusted text passes through the exporter's escaper."""


def _metrics(sample):
    parts = []
    for field, label in (
        ("clicks", "clicks"),
        ("impressions", "impressions"),
        ("ctr_percent", "CTR %"),
        ("average_position", "average position"),
    ):
        if sample.get(field) is not None:
            parts.append(f"{label} {sample[field]}")
    return ", ".join(parts) or "No metrics supplied"


def _link(row):
    return f"[{row['id']}](#{row['id'].lower()})"


def keyword_section(plan, prose):
    if not plan:
        return []
    records = plan["records"]
    rows = [
        "",
        "## Advanced keyword research and search intent",
        "",
        f"Evidence covers {plan['page_count']} pages ({plan['crawl_scope']}) and {plan['history_count']} saved Search Console daily rows.",
        "Query metrics describe the retained sample. CTR and average position use impressions as weights. Supplied snapshots stay separate.",
        "Intent, priority and page roles are editorial hypotheses. Long-tail marks four or more words, independent of search demand. No AI forecasts or traffic projections are used.",
        f"Brand matching uses {prose(', '.join(plan['brands']))} ({plan['brand_basis']}). Confirm aliases before interpreting non-branded totals.",
        "High priority requires both a measured ranking opportunity and business relevance. Medium covers other query evidence or business fit. Low covers exploratory phrases.",
        "",
    ]
    if plan.get("decision_review"):
        from sga.keyword_audit.decisions import render

        rows.extend(render(plan["decision_review"], prose))
    if plan.get("onpage") and not plan.get("decision_review"):
        for status in ("Ready", "Review Only"):
            rows.extend(["", f"### Public landing pages · {status}", ""])
            issues = [
                f
                for page in plan["onpage"].values()
                for f in page["issues"]
                if f["status"] == status
            ]
            if not issues:
                rows.append("No findings with this evidence status.")
            for f in issues:
                rows.extend(
                    [
                        f"- {prose(f['url'])} · {prose(f['ref'])} · {prose(str(f['observed']))}",
                        f"  - {f['priority']} · {prose(f['interpretation'])} {prose(f['action'])}",
                        f"  - {prose(f['impact'])} Verify · {prose(f['verify'])}",
                    ]
                )
    for url, landing in plan.get("landing_pages", {}).items():
        rows.append(
            f"- Public page review · {prose(url)} · {landing['intent']} · {prose(landing['reason'])} · {prose(landing['ref'])} · {prose(landing['timestamp'])}"
        )
    for info in plan.get("query_intents", {}).values():
        for market in info.get("markets", []):
            c = market.get("calibration")
            if c:
                rows.append(
                    f"- {market['ref']} · {c['matching']} matching of {c['total_hosts']} hosts, {c['unclassified']} unclassified, {c['unresolved']} unresolved · {market['confidence']} · {prose(', '.join(c['limits']) or 'coverage thresholds met')}"
                )
    if "query_intents" in plan and all("gsc_total" in r for r in records):
        rows.extend(client_brief(plan, prose))
    if "shortlist" in plan:
        rows.extend(intelligence_section(plan, prose))
    if "fragments" in plan["crawl_scope"]:
        rows.append(
            "Legacy crawl fragments identify pages only. The proposed query roles rely on observed query associations. Full page text is unavailable for gap and intent checks."
        )
    if plan["sample_limited"]:
        rows.append(
            "**Limited sample.** Only the 100 highest-impression daily records are available. Totals and changes may omit other days or pages."
        )
    if not records:
        rows.append(
            "No usable crawl phrases or query-to-page evidence. Keyword mapping is Not Assessed."
        )
    rows.extend(["", "### Prioritized opportunities", ""])
    ranked = [r for r in records if r["kind"] == "Ranking opportunity"]
    if not ranked:
        rows.append(
            "No observed query and page met the position 4–20 and positive impression filter with matched crawl evidence."
        )
    for item in sorted(ranked or records, key=lambda r: -r.get("score", 0))[:8]:
        rows.append(
            f"- **{item['priority']} · {prose(item['query'])}** · {prose(item['url'])} · {_link(item)}"
        )
        rows.append(
            f"  - {prose(item['reason'])} {prose(item['business_fit'])}. {item['action']}"
        )
    rows.extend(
        [
            "",
            "### Keyword clusters",
            "",
            "Groups use normalized concepts, synonyms and intent. IDs refer to the URL map and evidence below.",
            "",
        ]
    )
    grouped = [c for c in plan["clusters"] if len(c["ids"]) > 1]
    for c in grouped:
        rows.append(
            f"- **{prose(c['topic'])}** · {c['intent']} · "
            + ", ".join(c["ids"])
            + (f" · shared ranking URLs {c['overlap']:.0%}" if "overlap" in c else "")
        )
    rows.append(
        f"{len(plan['clusters']) - len(grouped)} single-entry topics appear individually in the map."
    )
    rows.extend(
        [
            "",
            "### URL-level keyword mapping",
            "",
            "| Evidence | Landing page | Proposed role | Keyword | Intent | Brand | Long-tail |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for item in records:
        rows.append(
            f"| {_link(item)} | {prose(item['url'])} | {item['role']} | {prose(item['query'])} | {item['intent']} | {item['brand']} | {'Yes' if item['long_tail'] else 'No'} |"
        )
    rows.extend(
        [
            "",
            "### Content gaps to verify",
            "",
            "Check meaning and rendered content before creating a page. Missing terms can reflect alternate wording or incomplete extraction.",
            "",
        ]
    )
    gaps = [r for r in records if r["content_gap"]]
    if (
        not plan["history_count"]
        and not any(r["metrics"] for r in records)
        or "fragments" in plan["crawl_scope"]
    ):
        rows.append(
            "Not Assessed. Matching query evidence and full crawl fields are required."
        )
    elif not gaps:
        rows.append(
            "No content gap supported by the retained query and page comparison."
        )
    for item in gaps:
        rows.append(
            f"- {_link(item)} · {prose(item['query'])} · {prose(item['url'])} · {prose(item['reason'])}"
        )
    rows.extend(
        [
            "",
            "### Cannibalization candidates",
            "",
            "Review Only. Multiple URLs for a query do not establish lost traffic. Candidates require matching inferred page and query intent and a change in the better average position on shared dates.",
            "",
        ]
    )
    if not plan["history_count"] or "fragments" in plan["crawl_scope"]:
        rows.append(
            "Not Assessed. Daily Search Console rows and complete page intent fields are required."
        )
    elif not plan["cannibalization"]:
        rows.append(
            "No candidate met these conditions in the available daily records. Harm remains unverified."
        )
    for candidate in plan["cannibalization"]:
        rows.append(
            f"- **{prose(candidate['query'])}** · {candidate['intent']} · {prose(candidate.get('country') or 'country unknown')} / {prose(candidate.get('device') or 'device unknown')} · {candidate['confidence']} · {candidate['reason']}"
        )
        rows.append(
            "  - A and B respectively · "
            + " and ".join(prose(u) for u in candidate["urls"])
        )
        for field in candidate["page_evidence"]:
            rows.append(
                f"  - Crawl · {prose(field['url'])} · {prose(field['field'])} · {prose(field['value'])} · {prose(field['date'])} · {prose(field['ref'])}"
            )
        for observation in candidate["observations"]:
            rows.append(
                f"  - Google Search Console · {prose(observation['date'])} · A/B positions {prose(observation['positions'])}, clicks {prose(observation['clicks'])}, impressions {prose(observation['impressions'])} · {prose(', '.join(observation['refs']))}"
            )
        rows.append(f"  - {candidate['action']} {candidate['verify']}")
    rows.extend(
        [
            "",
            "### Competitor keyword gaps and SERP evidence",
            "",
            "Search results identify competing URLs for a query. Business competition and site-wide rankings require separate verification.",
            "",
        ]
    )
    if not plan["serp"]:
        rows.append(
            "**Not Assessed.** No query-level SERP evidence was retained. Domain overlap alone cannot establish a keyword gap."
        )
    gap_index = {g["snapshot"]: g for g in plan["competitor_gaps"]}
    for i, group in enumerate(plan["serp"]):
        rows.append(
            f"- **S{i + 1} · {prose(group['query'])}** · {prose(group['source'])} · market {prose(group.get('market') or 'unknown')} · {prose(group['language'])} · {prose(group.get('date') or 'date unknown')}"
        )
        if "context_intent" in group:
            rows.append(
                f"  - {prose(group.get('device', 'unknown'))} · SERP features {prose(', '.join(group.get('features', [])) or 'unavailable')} · inferred intent {group['context_intent']} · one vote per classified domain {prose(group['domain_votes'])} · recorded USD {prose(group.get('cost_usd') if group.get('cost_usd') is not None else 'unknown')}"
            )
        if "top_three_external_hosts" in group:
            rows.append(
                f"  - Distinct external hosts in the first three organic ranks · {group['top_three_external_hosts'] if group['top_three_external_hosts'] is not None else 'unavailable'}. This is a competition indicator only."
            )
        if group.get("title_signals"):
            signals = ", ".join(
                f"{k} ({len(v)})" for k, v in group["title_signals"].items()
            )
            rows.append(
                f"  - Inferred result intent · {group['result_intent']} from titles alone · organic title cues · {signals}. At least two classified titles are required."
            )
        for key, label in (
            ("estimated_monthly_volume", "monthly search volume"),
            ("estimated_difficulty", "difficulty"),
        ):
            if group.get(key) is not None:
                rows.append(f"  - Provider estimate · {label} {group[key]}")
        for result in group["results"]:
            rows.append(
                f"  - {prose('Unresolved Google redirect' if result.get('unresolved') else result['url'])} · {prose(result.get('title') or 'Title unavailable')} · organic rank {prose(result.get('rank') or 'unavailable')} · {prose(result['ref'])}"
            )
            if "page_type" in result:
                rows.append(
                    f"    - {'Identity unavailable' if result.get('unresolved') else 'Audited domain' if result['own'] else 'Search competitor only'}{' · redirect destination from supplied evidence' if result.get('redirect_destination') else ''} · inferred type {result['page_type']} · {prose(result.get('description') or 'Description unavailable')}"
                )
            if result.get("content_reference") and result.get("content_excerpt"):
                rows.append(
                    f"    - Supplied page excerpt · {prose(result['content_excerpt'])} · {prose(result['content_reference'])}"
                )
        if any(r.get("unresolved") for r in group["results"]):
            rows.append(
                "  - Competitor gap Not Assessed. At least one destination is unresolved."
            )
        if i in gap_index:
            gap = gap_index[i]
            rows.append(
                f"  - {gap['priority']} · {gap['intent']} · {gap['brand']} · Review Only · {gap['confidence']} confidence. {gap['reason']} {prose(gap['business_fit'])}."
            )
            rows.append(
                "  - First-party matches · "
                + prose(
                    ", ".join(gap["matching_ids"] + gap["related_urls"])
                    or "No retained match. Identify a relevant landing page first."
                )
            )
            rows.append(f"  - {gap['action']} {gap['verify']}")
        elif not group["results"]:
            rows.append(
                "  - Competitor gap Not Assessed. This snapshot has no organic results."
            )
    rows.extend(["", "### Keyword evidence and verification", ""])
    for item in records:
        cues = ", ".join(f"{k} ({v})" for k, v in item["intent_cues"].items())
        rows.extend(
            [
                "",
                f"#### {item['id']}",
                "",
                f"**{prose(item['query'])}** · {prose(item['url'])} · {item['priority']} · {item['confidence']} recommendation confidence",
                f"- {item['kind']} · {prose(item['reason'])} {prose(item['business_fit'])}.",
                f"- Intent cues · {prose(cues or 'Insufficient evidence')}",
            ]
        )
        if "score" in item:
            rows.append(
                f"- Intent · {item['intent']} ({item['intent_confidence']}) · page {item['page_intent']} · alignment {item['alignment']} · SERPs {', '.join(item['serp_refs']) or 'unavailable'} · entities {prose(', '.join(item['entities']) or 'none identified')}"
            )
            rows.append(
                f"- Review points {item['score']}/100 · "
                + ", ".join(
                    f"{k} {v if v is not None else 'unavailable'}"
                    for k, v in item["points"].items()
                )
            )
            if item["peer_ctr"] is not None:
                rows.append(
                    f"- Other queries in comparable country, device and rounded position groups · weighted CTR {item['peer_ctr']}%"
                )
        if item.get("ai_review"):
            rows.append(
                "- Claude hypothesis · Review Only. Model wording withheld pending independent verification."
            )
        for sample in item["metrics"]:
            rows.append(
                f"- {prose(sample['source'])} · {prose(sample['kind'])} · {prose(sample['query'])} · {prose(', '.join(sample['dates']))} · {_metrics(sample)} · {prose(', '.join(sample['refs']))}"
            )
        for source in item["crawl"]:
            rows.append(
                f"- Crawl · {prose(source['field'])} · {prose(source['value'])} · {prose(source['date'])} · {prose(source['ref'])}"
            )
        rows.extend(
            [
                f"- Review priority · {item['priority']} based on the evidence and business fit above.",
                f"- Action · {item['action']}",
                "- Expected impact · Review may clarify page fit. Ranking and traffic effects are unknown.",
                f"- Verify · {item['verify']}",
            ]
        )
    return rows


def intelligence_section(plan, prose):
    from collections import Counter

    rows = ["", "### Search intelligence coverage", ""]
    h = plan.get("periods", {})
    if h:
        rows.extend(
            [
                "| Window | Dates | Days with rows | Rows | Clicks | Impressions | CTR % | Average position |",
                "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |",
            ]
        )
        for k, period in h.items():
            if not period["days"]:
                rows.append(
                    f"| {k} | {period['start_date']} to {period['end_date']} | 0 | 0 | — | — | — | — |"
                )
                continue
            rows.append(
                f"| {k} | {period['start_date']} to {period['end_date']} | {period['days']} | {period['rows']} | {period['clicks']} | {period['impressions']} | {period['ctr_percent'] if period['impressions'] else '—'} | {period['average_position'] if period['impressions'] else '—'} |"
            )
        rows.append("")
        rows.append(
            f"Saved GSC scope · {len(plan.get('countries', []))} country codes · {prose(', '.join(plan.get('devices', [])) or 'device unavailable')}. These metrics are aggregated independently of the individual SERP markets."
        )
        for current, previous in (("current", "previous"), ("recent", "prior")):
            if current not in h or previous not in h:
                continue
            a, b = h[current], h[previous]
            if (
                a["missing"]
                or b["missing"]
                or not a["impressions"]
                or not b["impressions"]
            ):
                rows.append(
                    f"- {current} vs {previous} · Not Assessed. Incomplete saved periods."
                )
            else:
                rows.append(
                    f"- {current} vs {previous} · clicks {a['clicks'] - b['clicks']:+d}, impressions {a['impressions'] - b['impressions']:+d}, CTR {a['ctr_percent'] - b['ctr_percent']:+.2f} percentage points, average position {a['average_position'] - b['average_position']:+.2f} (lower is better)."
                )
        for k, period in h.items():
            if period["missing"]:
                rows.append(
                    f"- {k} · no saved observations on {len(period['missing'])} days · "
                    + date_ranges(period["missing"])
                )
        rows.append(
            "Missing dates cannot be treated as zero demand. Compare only complete, equivalent periods. Google can omit anonymous queries and limit daily results. Rows cover assigned hosts only."
        )
        rows.append(
            "Daily limit reached · "
            + (", ".join(plan["limited_dates"]) or "none recorded")
        )
    rows.extend(
        [
            "",
            "Query–URL intent confidence · "
            + ", ".join(
                f"{k} {v}"
                for k, v in Counter(
                    r["intent_confidence"] for r in plan["records"]
                ).items()
            ),
            "",
            "### Opportunity scoring",
            "",
            "Review points rank evidence for investigation. Missing inputs earn no points and remain unavailable. A lower score can reflect missing data. These points do not predict traffic.",
            "Owner priority earns 20 or an inferred business path 10. Observed impressions earn up to 15 linearly at 100. Positions 4–10 earn 20, above 10 through 20 earn 12. CTR below comparable queries earns 10 with at least 30 target and 100 peer impressions per peer cohort. Matching page intent earns 10. Difficulty and competitive strength remain market-specific and receive no global points. Low, medium or high supplied effort earns 10, 5 or 0.",
            "Impressions proxy visibility, not total search volume. External domain count proxies competition, not authority. SERP intent requires at least two classified domains. Conflicting signals trigger review. GSC links queries to URLs and does not establish intent alone.",
            "",
        ]
    )
    indexed = {r["id"]: r for r in plan["records"]}
    for k in plan["shortlist"]:
        r = indexed[k]
        rows.append(
            f"- {_link(r)} · {r['score']}/100 · {prose(r['query'])} · {prose(r['url'])} · {r['intent']} ({r['intent_confidence']})"
        )
    return rows


def date_ranges(days):
    from datetime import date

    ranges = []
    for d in sorted(map(date.fromisoformat, days)):
        if ranges and (d - ranges[-1][1]).days == 1:
            ranges[-1][1] = d
        else:
            ranges.append([d, d])
    return ", ".join(str(a) if a == b else f"{a} to {b}" for a, b in ranges)


def client_brief(plan, prose):
    from collections import Counter

    from sga.keyword_audit.strategy import normalize

    index = {r["id"]: r for r in plan["records"]}
    groups = plan["query_intents"]
    dist = Counter(r["intent"] for r in groups.values())
    rel = plan.get("relationships", [])
    switches = [r for r in rel if r["switches"]]
    rows = [
        "",
        "### Search decisions",
        "",
        f"{len(groups)} normalized queries across {len(index)} URL mappings. Query wording is assessed once. Market results and page alignment are assessed separately.",
        "",
        "| Query intent from wording | Queries |",
        "| --- | ---: |",
    ]
    rows.extend(
        f"| {k} | {dist[k]} |"
        for k in (
            "informational",
            "transactional",
            "commercial",
            "navigational",
            "local",
            "mixed",
            "unknown",
        )
    )
    rows.extend(
        [
            "",
            "Wording alone has low confidence. Unknown means the available cues were insufficient. A SERP describes its own date, location, language and device. Search Console does not supply query language.",
            "",
        ]
    )
    quality = plan.get("quality", {})
    if quality.get("excluded_rows"):
        rows.append(
            f"Excluded {quality['excluded_rows']} duplicate or conflicting observations from the query analysis. Reconcile the source export before interpreting period totals."
        )
    if plan.get("representatives"):
        rows.extend(
            [
                "### Representative searches for review",
                "",
                "Only the indicated country and device on mapped pages contribute to these totals. Language is a search setting. Cached results are reused. No request is launched by this report.",
                "",
                "| Query | Country / device / language | Clicks | Impressions | CTR % | Position | Intent and confidence | Source | Page references |",
                "| --- | --- | ---: | ---: | ---: | ---: | --- | --- | --- |",
            ]
        )
        for r in plan["representatives"]:
            m = r["metrics"]
            info = groups[normalize(r["query"])]
            source = "S" + str(r["cached"]) if r["cached"] else "Proposed"
            signal = next(
                (
                    v
                    for v in info["markets"]
                    if str(v["market"]) == str(r["market"])
                    and v["device"] == r["device"]
                    and v["language"] == r["language"]
                ),
                info,
            )
            source = signal.get("ref", "Proposed")
            rows.append(
                f"| {prose(r['query'])} | {prose(r['country'])} / {r['device']} / {prose(r['language'])} | {m['clicks']} | {m['impressions']} | {m['ctr_percent']} | {m['average_position']} | {signal['intent']} · {signal['confidence']} | {source} | "
                + ", ".join(_link(index[k]) for k in r["ids"])
                + " |"
            )
        rows.extend(
            [
                "",
                "Selection rewards observed impressions and clicks on a log scale, positions 4–20, business fit and unresolved intent. The first pass reserves language, confidence and intent coverage. A cached exemplar takes precedence within a cluster. One query represents each selected cluster. Related phrases retain their own intent.",
                "",
            ]
        )
    rows.extend(
        [
            "### Existing content opportunities",
            "",
            "Prioritize these page checks by observed visibility in positions 4–20. Global figures below describe all retained countries and devices.",
            "",
        ]
    )
    seen = set()
    for r in sorted(
        index.values(), key=lambda r: -(r["gsc_total"]["impressions"] or 0)
    ):
        m = r["gsc_total"]
        if (
            r["url"] in seen
            or r["role"] == "unmapped"
            or not 4 <= (m["average_position"] or 0) <= 20
        ):
            continue
        seen.add(r["url"])
        action = {
            "informational": "Check that the page answers this question early and uses a clear heading.",
            "transactional": "Verify the requested action works and is easy to find.",
            "commercial": "Check whether price, comparison or decision criteria match the request.",
            "navigational": "Check the path to the named destination.",
            "local": "Verify locality and service availability.",
        }.get(
            r["intent"],
            "Confirm the intended task against market results before editing copy.",
        )
        rows.append(
            f"- {_link(r)} **{prose(r['query'])}** · {prose(r['url'])} · {m['clicks']} clicks from {m['impressions']} impressions, position {m['average_position']}. {action}"
        )
        if len(seen) == 5:
            break
    if not seen:
        rows.append("No mapped Search Console opportunity in this position band.")
    rows.extend(
        [
            "",
            "Verify with equal complete periods for the same query, URL, country and device. Check conversions where available.",
            "",
            "### New content opportunities",
            "",
        ]
    )
    gaps = [
        r for r in plan["records"] if r["content_gap"] and r["gsc_total"]["impressions"]
    ]
    for r in gaps[:5]:
        rows.append(
            f"- {_link(r)} {prose(r['query'])} · compare related pages and confirm whether a distinct task is missing. Prefer extending an existing answer if the task is shared."
        )
    if not gaps:
        rows.append(
            "No new page is justified by the retained evidence. Verify the full copy and related pages before commissioning a separate article or landing page."
        )
    rows.extend(
        [
            "",
            "### Competing and complementary pages",
            "",
            f"{len(rel)} query, URL-pair, country and device comparisons. {len(switches)} showed a change in the better average position. {sum(x['potential_dilution'] for x in rel)} met the potential dilution screen. {sum(x['relationship'] == 'potentially complementary' for x in rel)} showed distinct intent and low content overlap.",
            "",
        ]
    )
    for x in sorted(switches, key=lambda x: not x["potential_dilution"])[:10]:
        rows.append(
            f"- **{prose(x['query'])}** · {prose(x['country'])} / {prose(x['device'])} · {prose(' and '.join(x['urls']))} · {x['switches']} switches over {len(x['shared_dates'])} shared dates. {x['relationship']}. Body similarity {x['body_jaccard'] if x['body_jaccard'] is not None else 'unavailable'}."
        )
    rows.extend(
        [
            "",
            "Review scheme variants, final destinations, canonical declarations and distinct page tasks. A switch alone cannot establish harm. Require comparable exposure, falling combined CTR and clicks, sustained switching and overlapping content before further investigation. No redirect or consolidation is authorized.",
            "",
        ]
    )
    return rows
