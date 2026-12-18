"""Human review register derived exclusively from recorded first-party evidence."""

from collections import Counter, defaultdict
from urllib.parse import urldefrag

from sga.keyword_audit.purpose import (
    align,
    concepts,
    index_page,
    profile,
    protocol_aliases,
)
from sga.keyword_audit.recommendations import apply_boundary, canonical_state, document
from sga.keyword_audit.search_review import unique_history
from sga.keyword_audit.strategy import normalize
from sga.keyword_audit.validation import INJECTION

READY = "Implementation-ready correction"
REVIEW = "Manual review required"
DEFECT = "Confirmed technical defect"
CONTENT = "Content optimization opportunity"
STRATEGY = "Strategic opportunity"
EXPERIMENT = "Experiment recommended"
UNKNOWN = "Insufficient evidence"
NONE = "No action required"

# Required observation, false positive, action, verification, role, severity.
RULES = {
    "title": (
        "Absent title with one unique relevant H1 and self canonical",
        "Incomplete head, non-indexable page or shared heading",
        "Use the verified H1 as the proposed title after editorial approval.",
        "Check one title in response and rendered head.",
        "SEO editor",
        3,
    ),
    "metadata": (
        "Missing, repeated or unrelated title or description",
        "Shared templates, intentional variants or paraphrases",
        "Compare metadata with the dominant task and confirm any need for unique wording.",
        "Inspect page source, rendered head and sibling URLs.",
        "SEO editor",
        2,
    ),
    "duplicate": (
        "Repeated identical head elements",
        "Conflicting, capped or incomplete declarations",
        "Keep one identical declaration and remove redundant copies in the head template.",
        "Confirm one unchanged declaration after rendering.",
        "Frontend developer",
        2,
    ),
    "heading": (
        "Unclear main heading, gap in levels or topic disagreement",
        "Component labels and legitimate level changes",
        "Compare the outline with the reading order before revising levels.",
        "Inspect accessible outline and page topic.",
        "Content designer",
        1,
    ),
    "mismatch": (
        "Different supported query and primary tasks",
        "Secondary tasks, ambiguous phrases, language mismatch",
        "Check the user journey against a matching landing page before changing the target.",
        "Confirm a representative user can complete the stated task.",
        "SEO strategist",
        2,
    ),
    "gap": (
        "Observed query, scoped SERP agreement and absent topic",
        "Alternative terms or incomplete extraction",
        "Look for an existing answer before briefing a new section.",
        "Record a quoted answer or a confirmed uncovered step.",
        "Content editor",
        2,
    ),
    "link": (
        "Relevant mention and no observed target link",
        "Legal copy, wrong language or alternate path",
        "Validate contextual fit and existing navigation before suggesting a link.",
        "Check the source anchor and final HTTP 200 target.",
        "SEO editor",
        1,
    ),
    "broken": (
        "Observed source href and terminal HTTP 404 or 410",
        "Timeout, blocked or unchecked destination",
        "Confirm the destination. Choose a verified equivalent or remove the obsolete link.",
        "Recheck the original href and any replacement for HTTP 200.",
        "Frontend developer",
        3,
    ),
    "redirect": (
        "Repeated hops or diagnosed redirect loop",
        "Intentional protocol upgrade or localization",
        "Trace each hop and confirm intended final URL before shortening.",
        "Retest the chain and canonical with a public request.",
        "Platform engineer",
        3,
    ),
    "canonical": (
        "Conflicting declarations or observed broken canonical target",
        "Intentional syndication or equivalent relative URLs",
        "Confirm the preferred URL with the owner before normalizing declarations.",
        "Verify one intended target, HTTP 200 and target directives.",
        "Technical SEO",
        3,
    ),
    "indexability": (
        "Explicit noindex directive",
        "Deliberate exclusion or staging",
        "Confirm publication intent before changing any directive.",
        "Verify HTML and headers independently of Google indexing.",
        "Technical SEO",
        3,
    ),
    "schema": (
        "Unmatched structured markup or invalid JSON",
        "Formatting, shared offers and synonymous headlines",
        "Compare the identified node with visible copy, scope and linked entity.",
        "Check the same field in rendered markup and visible copy.",
        "Structured data specialist",
        2,
    ),
    "image": (
        "Absent or generic alternative text",
        "Decorative images may need empty alt",
        "Determine image purpose and describe meaningful content only.",
        "Inspect accessible names for the cited images.",
        "Accessibility editor",
        1,
    ),
    "similar": (
        "Substantial five-token shingle overlap",
        "Translations, policies and shared components",
        "Compare unique tasks and intended language before considering differentiation.",
        "Confirm each variant serves an intended audience.",
        "Content strategist",
        1,
    ),
    "language": (
        "Cross-language lexical gap or script mismatch",
        "Transliteration, bilingual copy or regional synonym",
        "Have a fluent reviewer map the query to a specific passage.",
        "Record the equivalent term and section or missing information.",
        "Language editor",
        1,
    ),
    "orphan": (
        "No recorded inbound links in complete crawl",
        "Sampled crawl, unobserved navigation, excluded pages",
        "Check sitemap entry, intended indexability and navigation path.",
        "Verify a relevant public inbound path if intended.",
        "Technical SEO",
        2,
    ),
    "freshness": (
        "Inconsistent or future publication date",
        "Timezone, scheduled release or archival page",
        "Check the byline and editorial revision history.",
        "Confirm visible dates agree with markup.",
        "Content editor",
        1,
    ),
    "competition": (
        "Same cohort switching, overlap and combined decline",
        "Protocol aliases, complementary intent or seasonality",
        "Inspect query cohorts and distinct page tasks before any consolidation.",
        "Compare combined clicks and CTR over equivalent windows.",
        "SEO analyst",
        2,
    ),
    "journey": (
        "Relevant task with uncertain path to completion",
        "CTA wording alone cannot verify functionality",
        "Test the task from the landing page without assuming a conversion.",
        "Record whether the visitor can reach the intended next step.",
        "UX researcher",
        1,
    ),
    "capture": (
        "Incomplete public evidence",
        "Blocked or protected content",
        "Review publicly accessible fields only.",
        "Confirm capture completeness before proposing edits.",
        "Technical SEO",
        1,
    ),
}


def repeated_copy(pages):
    counts = Counter(
        t
        for p in pages
        if getattr(p, "primary_content", None)
        for t in {x[1] for x in p.primary_content.sections}
    )
    return {k for k, v in counts.items() if v >= max(3, len(pages) * 0.6)}


def evaluate(crawl, plan, history, proof=None, *, cached_reviews=None):
    pages = {
        str(p.final_url): p
        for p in getattr(crawl, "pages", [])
        if getattr(p, "primary_content", None) and p.http_status == 200
    }
    if not pages:
        return {}
    ids = {str(p.final_url): i for i, p in enumerate(crawl.pages)}
    repeated = repeated_copy(list(pages.values()))
    profiles = {u: profile(pg, ids[u], repeated) for u, pg in pages.items()}
    aliases = protocol_aliases(pages, proof or {})
    dictionary = {
        normalize(k): normalize(v)
        for k, v in plan.get("brief", {}).get("aliases", {}).items()
    }
    index = {
        u: index_page(pg, profiles[u], ids[u], dictionary, repeated)
        for u, pg in pages.items()
    }
    mappings = []
    groups = defaultdict(list)
    clusters = {
        key: i
        for i, c in enumerate(plan.get("clusters", []))
        for key in c.get("ids", [])
    }
    owner = plan.get("brief", {}).get("business_context") or {}
    for r in plan["records"]:
        url = r.get("url")
        dest = aliases.get(url, {}).get("target", url)
        scopes = (
            plan.get("query_intents", {})
            .get(normalize(r["query"]), {})
            .get("markets", [])
        )
        m = align(r, index.get(dest), scopes, dictionary)
        # Preserve topic-only associations in the index, but abstain in the
        # decision register when no user objective can be established.
        fit = m["fit"]
        fit["cluster_ref"] = (
            f"clusters[{clusters[r['id']]}]" if r["id"] in clusters else None
        )
        fit["owner_context_refs"] = [
            "brief.business_context." + k for k, v in owner.items() if v
        ]
        if (
            m["query_task"] == "unknown"
            and m["classification"] == "Partial alignment"
            and not fit.get("scoped_hypothesis")
        ):
            m.update(
                classification="Insufficient evidence",
                reason="Topic overlap alone cannot establish the search objective.",
            )
        m["url"] = dest
        mappings.append(m)
        groups[dest].append(m)
    unique, conflicts = unique_history(history)
    visits = defaultdict(list)
    ambiguous = set()
    for i, row in unique:
        url = row["page_url"]
        dest = aliases.get(url, {}).get("target", url)
        key = (dest, row["query"], row["day"], row.get("country"), row.get("device"))
        visits[key].append((i, row))
    exposure = Counter()
    for key, items in visits.items():
        if len(items) > 1:
            ambiguous.update(i for i, _ in items)
            continue
        exposure[key[0]] += items[0][1]["impressions"]
    errors = {
        f.url: f
        for f in getattr(crawl, "failures", [])
        if f.code == "http_error" and f.http_status in (404, 410)
    }
    failed_pages = {
        str(pg.requested_url or pg.final_url): pg
        for pg in crawl.pages
        if pg.http_status in {404, 410}
    }
    incoming = set()
    titles = Counter(normalize(pg.page_title) for pg in pages.values() if pg.page_title)
    h1s = Counter(
        normalize(t)
        for pg in pages.values()
        for tag, t in pg.primary_content.sections
        if tag == "h1"
    )
    actions = []

    def add(u, rule, ref, value, category=REVIEW, proposal=None, *, boundary=None):
        obs, exception, action, verify, role, severity = RULES[rule]
        info = profiles[u]
        certain = category in {READY, DEFECT}
        if category == READY and pages[u].primary_content.incomplete:
            category = UNKNOWN
            certain = False
        actions.append(
            {
                "url": u,
                "issue": rule,
                "category": category,
                "ref": ref,
                "observed": value,
                "reason": obs,
                "exception": exception,
                "cause": "Unestablished",
                "primary": info["intent"],
                "secondary": info["secondary"],
                "business": info["business"],
                "solution": proposal or action,
                "instructions": action,
                "benefit": "May improve clarity or task access. Search and conversion effects remain unknown.",
                "owner": role,
                "dependencies": exception
                + " · Owner confirmation before implementation",
                "verification": verify,
                "measurement": "Record pass or fail on the cited URL. Compare equivalent query cohorts only after an approved change.",
                "severity": severity,
                "confidence": "direct" if certain else "limited",
                "effort": "Small · single head field"
                if category == READY
                else "Review · requires contextual checks",
                "timestamp": pages[u].fetched_at.isoformat(),
            }
        )

        item = actions[-1]
        kind = (
            boundary
            or {
                READY: "technical defect",
                DEFECT: "technical defect",
                CONTENT: "optimization",
                STRATEGY: "optimization",
                EXPERIMENT: "experiment",
                REVIEW: "review",
                UNKNOWN: "insufficient",
                NONE: "no action",
            }[category]
        )
        if boundary:
            apply_boundary(item, kind)
        item["decision"] = document(item, kind, owner)
        item["decision"]["implementation_ready"] = category == READY

    for u, pg in pages.items():
        ref = f"crawl.pages[{ids[u]}]"
        row = plan.get("onpage", {}).get(u, {})
        hp = [t for tag, t in pg.primary_content.sections if tag == "h1"]
        canonical = canonical_state(pg, errors.keys() | failed_pages.keys())
        directives = pg.meta_robots + list(pg.x_robots_tags or [])
        blocked = any(
            "noindex" in d.lower() or d.lower().strip() == "none" for d in directives
        )
        safe = (
            pg.metadata_declarations_available
            and pg.indexability_declarations_complete
            and not blocked
            and canonical == "self"
            and not pg.primary_content.incomplete
        )
        absent = not pg.title_declarations and not pg.page_title
        confirmed = absent and pg.metadata_declarations_available
        eligible = (
            confirmed
            and safe
            and len(hp) == 1
            and h1s[normalize(hp[0])] == 1
            and not titles[normalize(hp[0])]
            and 0 < len(hp[0]) < 150
            and not INJECTION.search(hp[0])
            and profiles[u]["intent"] not in {"unknown", "mixed"}
        )
        if absent:
            subject = (
                concepts(hp[0])
                - {
                    "guide",
                    "tutorial",
                    "buy",
                    "order",
                    "booking",
                    "product",
                    "service",
                    "news",
                    "how",
                    "contact",
                    "home",
                    "welcome",
                    "page",
                    "best",
                    "compare",
                    "price",
                }
                if eligible
                else set()
            )
            support = next(
                (
                    (key, text)
                    for key, text, terms in index[u]["rows"]
                    if key in index[u]["copy_refs"] and subject and subject <= terms
                ),
                None,
            )
            observed = {
                "titles": [] if confirmed else "not captured",
                "h1": hp[0] if len(hp) == 1 else None,
            }
            if support:
                observed.update(
                    support=support[1],
                    support_refs=[support[0], ref + ".primary_content.sections"],
                )
                add(u, "title", ref + ".title_declarations", observed, READY, hp[0])
            else:
                add(
                    u,
                    "title",
                    ref + ".title_declarations",
                    observed,
                    DEFECT if confirmed else UNKNOWN,
                )
                actions[-1].update(
                    reason="No title declaration observed in the captured response."
                    if confirmed
                    else "Title extraction is incomplete.",
                    instructions="Confirm indexability, preferred URL, subject and unique editorial wording before proposing a title."
                    if confirmed
                    else "Recapture the complete document head before assessing the title.",
                    solution="No replacement proposed",
                    verification="Check raw and rendered title declarations and the intended page policy.",
                )
        desc = pg.meta_description_declarations
        if (
            safe
            and 1 < len(desc) < 10
            and len(set(desc)) == 1
            and 0 < len(desc[0]) < 2000
            and not INJECTION.search(desc[0])
        ):
            add(
                u,
                "duplicate",
                ref + ".meta_description_declarations",
                desc,
                READY,
                desc[0],
            )
        for f in row.get("issues", []):
            field = f["ref"].split("].")[-1]
            if field == "page_title" and absent:
                continue
            rule = {
                "primary_content.limits": "capture",
                "title_declarations": "duplicate",
                "primary_content.sections": "heading",
                "images": "image",
                "structured_data_markup": "schema",
                "primary_content.dates": "freshness",
            }.get(field, "metadata")
            add(
                u,
                rule,
                f["ref"],
                {"incomplete": True, "limits": f["observed"]}
                if rule == "capture"
                else f["observed"],
                READY
                if f["status"] == "Ready"
                and safe
                and rule == "duplicate"
                and 1 < len(pg.title_declarations) < 10
                and len(set(pg.title_declarations)) == 1
                and pg.title_declarations[0].strip()
                and not INJECTION.search(pg.title_declarations[0])
                else UNKNOWN
                if rule == "capture"
                else REVIEW,
            )
        for field in ("title_declarations", "meta_description_declarations"):
            vals = getattr(pg, field)
            if len(set(vals)) > 1:
                add(u, "metadata", ref + "." + field, vals)
        if (
            hp
            and not concepts(hp[0]) & concepts(pg.page_title or "")
            and pg.page_title
            and concepts(hp[0])
            and concepts(pg.page_title)
        ):
            add(u, "heading", ref, {"title": pg.page_title, "heading": hp[0]})
        if blocked:
            add(u, "indexability", ref, directives)
        if canonical not in {"self", "cross-page"}:
            add(
                u,
                "canonical",
                ref,
                {
                    "html": pg.canonical_declarations,
                    "headers": pg.canonical_link_headers,
                    "state": canonical,
                    "support_refs": [
                        ref + ".canonical_declarations",
                        ref + ".canonical_link_headers",
                    ],
                },
                UNKNOWN if canonical == "incomplete" else REVIEW,
            )
            actions[-1].update(
                reason=f"Canonical evidence is {canonical}. Search engine selection is unknown.",
                instructions="Verify complete HTML and HTTP declarations against the approved destination before any change.",
                solution="No replacement proposed",
                exception="A missing declaration may be intentional. An incomplete capture cannot establish absence.",
            )
        if len(pg.redirects) > 1:
            add(
                u,
                "redirect",
                ref + ".redirects",
                [x.model_dump(mode="json") for x in pg.redirects],
            )
        for j, link in enumerate(pg.internal_links):
            target = urldefrag(str(link.url))[0]
            if target != u:
                incoming.add(target)
            end = failed_pages.get(target)
            failure = errors.get(target)
            if failure or (end and end.http_status in {404, 410}):
                dest = failure or end
                add(
                    u,
                    "broken",
                    f"{ref}.internal_links[{j}]",
                    {
                        "href": link.raw_destination,
                        "target": target,
                        "final": str(dest.final_url or target),
                        "status": dest.http_status,
                    },
                    DEFECT,
                )
        for other in row.get("similar", []):
            if u < other["url"]:
                other_pg = pages[other["url"]]
                bilingual = (
                    pg.primary_content.language != other_pg.primary_content.language
                )
                add(
                    u,
                    "similar",
                    ref,
                    other,
                    NONE
                    if bilingual
                    and "policy" in profiles[u]["types"]
                    and any(
                        "authoritative" in t.lower()
                        for x in (pg, other_pg)
                        for _, t in x.primary_content.sections
                    )
                    else REVIEW,
                )
        for link in row.get("link_reviews", []):
            add(
                u,
                "link",
                link["ref"],
                link,
                NONE if "policy" in profiles[u]["types"] else REVIEW,
            )
        for m in groups[u]:
            boundary = m["fit"].get("boundary")
            if boundary:
                add(
                    u,
                    "mismatch",
                    m["id"],
                    {
                        "query": m["query"],
                        "metrics": m["metrics"],
                        "passages": m["evidence"],
                        "reason": m["reason"],
                    },
                    REVIEW,
                    boundary=boundary,
                )
        for label, rule, category in [
            ("Intent mismatch", "mismatch", CONTENT),
            ("Missing content opportunity", "gap", CONTENT),
            ("Weak alignment", "language", REVIEW),
        ]:
            candidates = [
                m
                for m in groups[u]
                if m["classification"] == label
                and m["metrics"]
                and not m["fit"].get("boundary")
            ]
            if candidates:
                m = max(candidates, key=lambda x: x["metrics"].get("impressions") or 0)
                add(
                    u,
                    rule,
                    m["id"],
                    {
                        "query": m["query"],
                        "metrics": m["metrics"],
                        "passages": m["evidence"],
                        "reason": m["reason"],
                    },
                    category,
                )
        trial = [
            m
            for m in groups[u]
            if not m["fit"].get("boundary")
            and not m["unmatched"]
            and m["query_task"] == "transactional"
            and m["classification"] == "Partial alignment"
            and m["metrics"]
            and m["matched"]
        ]
        task_ctas = [x for x in profiles[u]["cta"] if "transactional" in x["purpose"]]
        trial = [
            m
            for m in trial
            if not (
                {"download", "buy", "booking", "generate", "login"}
                & concepts(m["query"]) - index[u]["cta"]
            )
        ]
        if trial and task_ctas and profiles[u]["intent"] == "transactional":
            m = max(trial, key=lambda x: x["metrics"].get("impressions") or 0)
            if not m["unmatched"] or m["cta_overlap"]:
                add(
                    u,
                    "journey",
                    m["id"],
                    {"query": m["query"], "metrics": m["metrics"], "cta": task_ctas[0]},
                    EXPERIMENT,
                )
    for f in getattr(crawl, "failures", []):
        if f.code in {"redirect_loop", "redirect_limit"}:
            for u, pg in pages.items():
                for j, link in enumerate(pg.internal_links):
                    if str(link.url) == f.url:
                        add(
                            u,
                            "redirect",
                            f"crawl.pages[{ids[u]}].internal_links[{j}]",
                            {"target": f.url, "error": f.code},
                            DEFECT,
                        )
    if getattr(crawl, "crawl_coverage_complete", False) and all(
        x.link_evidence_complete for x in pages.values()
    ):
        for u in pages.keys() - incoming - {str(crawl.requested_url)}:
            add(
                u, "orphan", "crawl.pages", "No observed inbound public links", STRATEGY
            )
    for pair in plan.get("relationships", []):
        urls = pair["urls"]
        if (
            pair["potential_dilution"]
            and all(u in pages for u in urls)
            and len({aliases.get(u, {}).get("target", u) for u in urls}) > 1
        ):
            add(urls[0], "competition", "relationships", pair, STRATEGY)
    affected = defaultdict(set)
    for action in actions:
        if action["category"] != NONE:
            affected[action["issue"]].add(action["url"])
    counts = Counter({rule: len(urls) for rule, urls in affected.items()})
    for a in actions:
        u = a["url"]
        points = {
            "severity": a["severity"] * 2,
            "visibility": 2 if exposure[u] >= 100 else int(exposure[u] > 0),
            "scope": int(counts[a["issue"]] > 1),
            "evidence": 2 if a["confidence"] == "direct" else 0,
            "business": int(profiles[u]["business"] != "Owner confirmation required"),
            "effort": int(a["category"] == READY),
            "task_access": int(a["issue"] in {"broken", "redirect", "journey"}),
            "dependencies": -int(a["category"] not in {READY, DEFECT}),
        }
        a["score"] = sum(points.values()) if a["category"] not in {NONE, UNKNOWN} else 0
        a["priority"] = (
            "High"
            if a["score"] >= 9 and a["category"] in {READY, DEFECT}
            else "Medium"
            if a["score"] >= 5
            else "Low"
            if a["score"]
            else "Hold"
        )
        if a["category"] == NONE:
            a.update(
                solution="Leave unchanged on current evidence.",
                instructions="No implementation proposed.",
                benefit="Avoid speculative edits.",
                effort="None",
            )
        elif a["category"] != READY:
            a["effort"] = (
                "Medium · cross-check the referenced page and destination or schema"
                if a["issue"]
                in {"schema", "link", "broken", "competition", "language", "journey"}
                else "Small · inspect one page and its source"
            )
        a["rationale"] = {
            "points": points,
            "page_impressions": exposure.get(u),
            "demand": "Unknown, impressions measure visibility only",
            "reach": counts[a["issue"]],
            "impact": "Potential task friction, unmeasured",
        }
    result = {
        "profiles": profiles,
        "protocol": aliases,
        "alignment": mappings,
        "actions": sorted(actions, key=lambda a: (-a["score"], a["url"], a["issue"])),
        "quarantined_indices": sorted(ambiguous),
        "conflicting_keys": conflicts,
        "ranking_impressions": dict(exposure),
    }
    from sga.keyword_audit.context_review import attach

    return attach(result, plan, pages, ids, index, history, cached_reviews)


def render(review, prose):
    rows = [
        "",
        "### Human implementation and review",
        "No site changes are authorized. Priorities use observed visibility, scope, severity, effort and evidence. Demand is not inferred from impressions.",
        "",
    ]
    rows.append(
        f"Decision register · {len(review['alignment'])} mappings · {len(review['actions'])} decisions"
    )
    for u, route in review.get("journeys", {}).items():
        for task, evidence in route.items():
            item = evidence[0]
            rows.append(
                f"- Task · {task} · {prose(u)} · {prose(item['label'])} · {prose(item['ref'])} · {item['access']} · Completion unverified"
            )
    if not any(a["category"] == READY for a in review["actions"]):
        rows.append("No implementation-ready correction met the evidence requirements.")
    for a in review["actions"]:
        rows.append(
            f"- **{a['category']} · {a['priority']}** · {prose(a['url'])} · {a['issue']}"
        )
        for k in (
            "ref",
            "observed",
            "reason",
            "cause",
            "primary",
            "secondary",
            "business",
            "instructions",
            "solution",
            "benefit",
            "rationale",
            "effort",
            "owner",
            "dependencies",
            "verification",
            "measurement",
        ):
            rows.append(f"  - {k.title()} · {prose(str(a[k]))}")
        if a.get("decision"):
            decision = a["decision"]
            rows.append(
                f"  - Decision · {decision['kind']} · Confirmed defect {decision['confirmed']} · {prose(decision['no_intervention'])}"
            )
    rows += ["", "### Query and landing-page evidence", ""]
    for m in review["alignment"]:
        rows.append(
            f"- {m['id']} · {prose(m['query'])} · {prose(str(m['observed_url']))} → {prose(str(m['url']))} · {m['query_task']} / {m['primary']} · **{m['classification']}** · {m['reason']}"
        )
        if m.get("fit", {}).get("topical_relevance"):
            fit = m["fit"]
            rows.append(
                f"  - Topic · {fit['topical_relevance']} · Entity · {fit['entity_relevance']} · Task · {fit['task_satisfaction']} · Completion unverified"
            )
        if m.get("diagnostic"):
            rows.append(
                f"  - Decision check · {m['diagnostic']['first_gate']} · {m['diagnostic']['next_check']}"
            )
        for source in m["evidence"][:1]:
            rows.append(f"  - {prose(source['ref'])} · {prose(source['excerpt'])}")
    return rows
