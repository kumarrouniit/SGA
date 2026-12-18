"""Decide landing fit from retained primary passages. No functional probing."""

import re

from sga.keyword_audit.intent import interpret, normalize
from sga.keyword_audit.landing import PRICE
from sga.keyword_audit.validation import INJECTION

# Strip task vocabulary from subject matching, never from action evaluation.
TASK_WORDS = {
    "guide",
    "tutorial",
    "instructions",
    "explain",
    "best",
    "compare",
    "comparison",
    "review",
    "reviews",
    "price",
    "cost",
    "buy",
    "purchase",
    "order",
    "booking",
    "reserve",
    "schedule",
    "login",
    "signin",
    "sign",
    "account",
    "customer",
    "official",
    "near",
    "nearby",
    "open",
    "now",
    "area",
    "and",
    "vs",
    "versus",
    "alternatives",
    "location",
    "how",
    "what",
    "why",
}
SOLD_OUT = re.compile(
    r"\b(discontinued|temporarily unavailable|sold out|out of stock|orders closed|no orders accepted|currently unavailable|no longer available|bookings closed|fully booked)\b"
)
AVAILABLE = re.compile(
    r"\b(in stock|available|ready to ship|ships within|open slots)\b"
)
ACTION = {
    "purchase": r"\b(buy|purchase|order|add to (?:cart|basket)|checkout)\b",
    "booking": r"\b(book|reserve|schedule|appointment|booking)\b",
    "access": r"\b(log ?in|sign ?in|access account)\b",
    "download": r"\b(download|install)\b",
}
NEGATIVE = re.compile(r"\b(no|not|never|cannot|disabled|unavailable|without|closed)\b")


def supporting_sources(page, index):
    """Retain references, not raw markup or destination URLs."""
    base = f"crawl.pages[{index}]"
    links = {}
    for i, link in enumerate(getattr(page, "internal_links", [])):
        if link.anchor_text and not INJECTION.search(link.anchor_text):
            links.setdefault(normalize(link.anchor_text), []).append(
                f"{base}.internal_links[{i}]"
            )
    controls = [
        (
            normalize(label),
            f"{base}.primary_content.ctas[{i}]",
            links.get(normalize(label), []),
        )
        for i, label in enumerate(page.primary_content.ctas)
        if not INJECTION.search(label)
    ]
    markup = [
        (f"{base}.structured_data_markup[{i}]", frozenset(normalize(m.markup).split()))
        for i, m in enumerate(getattr(page, "structured_data_markup", []))
        if not INJECTION.search(m.markup)
    ]
    return {"controls": controls, "markup": markup}


def commercial_support(query, row, rows):
    """Require the named offer and separate decision criteria in nearby copy."""
    ref, raw, _ = row
    text = normalize(raw)
    if len(PRICE.findall(raw)) >= 2 and re.search(
        r"\b(versus|compare|vs|whereas|options|plans)\b", text
    ):
        return [ref]
    if re.search(r"\b(pricing|prices?|fees?|costs?|rates?|how much)\b", query):
        return []
    start = rows.index(row)
    nearby = [(r, normalize(t)) for r, t, _ in rows[start + 1 : start + 5]]
    if re.search(r"\b(compare|tiers?|packages|options|plans)\b", text):
        options = [
            (r, t)
            for r, t in nearby
            if len(t.split()) >= 5
            and re.search(r"\b(includes?|offers?|provides?|supports?|allows?)\b", t)
            and not NEGATIVE.search(t)
        ]
        if len({t for _, t in options}) >= 2:
            return [ref, *[r for r, _ in options[:2]]]
    if re.search(
        r"\b(include[sd]?|deliverables|covers?|scope of work)\b", text
    ) and re.search(r"\b(depends on|based on|varies with|determined by)\b", text):
        for r, t in [(ref, text), *nearby]:
            if re.search(
                r"\b(quote|estimate|consultation|proposal)\b", t
            ) and not NEGATIVE.search(t):
                return list(dict.fromkeys([ref, r]))
    return []


def assess(out, page, need, entities):
    task, primary = out["query_task"], out["primary"]
    interpretation = interpret(out["query"])
    query = normalize(out["query"])
    subject = (need - TASK_WORDS) | entities
    rows = [row for row in page["rows"] if row[0] in page["copy_refs"]]
    passages = [row for row in rows if subject and subject <= row[2]]
    related = [row for row in rows if subject & row[2]]
    heading_subject = subject - (
        {"configure", "install", "reset", "use", "repair"}
        if task == "informational"
        else set()
    )
    scope = out["market_evidence"]
    trace = {
        "topical_relevance": "substantive"
        if passages
        else "partial"
        if related
        else "not established",
        "entity_relevance": "not supplied"
        if not entities
        else "observed"
        if any(entities <= r[2] for r in rows)
        else "unresolved",
        "query_confidence": interpretation.confidence,
        "page_confidence": page["intent"]["confidence"],
        "query_abstention": interpretation.abstention,
        "task_satisfaction": "unresolved",
        "market_scope": [
            {
                k: s.get(k)
                for k in ("ref", "market", "language", "device", "intent", "confidence")
            }
            for s in scope
        ],
        "association": "observed only" if out["metrics"] else "not supplied",
        "association_refs": out["gsc_indices"],
        "page_objectives": [primary, *out["secondary"]],
        "subject": sorted(subject),
        "entity_terms": sorted(entities),
        "heading_support": bool(heading_subject and heading_subject <= page["h1"]),
        "title_support": bool(subject and subject <= page["rows"][0][2]),
        "subheading_refs": [
            ref
            for ref, _, words in page["rows"]
            if ref in page["subheadings"] and subject and subject <= words
        ][:3],
        "price_refs": [ref for ref, raw, _ in passages if PRICE.search(raw)][:3],
        "availability_refs": [
            ref
            for ref, raw, _ in passages
            if SOLD_OUT.search(normalize(raw)) or AVAILABLE.search(normalize(raw))
        ][:3],
        "form_evidence": "not retained by primary extraction",
        "topic_refs": [r[0] for r in related[:3]],
        "answer_refs": [],
        "control_refs": [],
        "internal_link_refs": [],
        "declaration_refs": [],
        "contradiction_refs": [],
        "complete": page["complete"],
        "geography": "unresolved" if task == "local" else "not requested",
        "capability": "not established",
        "completion_verified": False,
        "objectives": list(interpretation.secondary) if task == "mixed" else [task],
        "confidence": "insufficient",
    }
    out["fit"] = trace

    def decide(label, reason, row=None):
        if row:
            ref, text, words = row
            out["evidence"] = [
                {"ref": ref, "excerpt": text, "concepts": sorted(words & need)}
            ] + [x for x in out["evidence"] if x["ref"] != ref][:2]
        if label in {"Strong alignment", "Intent mismatch"}:
            trace["confidence"] = "medium"
        elif label != "Insufficient evidence" and task != "unknown":
            trace["confidence"] = "low"
        trace["task_satisfaction"] = {
            "Strong alignment": "supported",
            "Intent mismatch": "contradicted",
            "Partial alignment": "partial" if task != "unknown" else "unresolved",
        }.get(label, "unresolved")
        return label, reason

    def conflict(row, reason):
        trace["contradiction_refs"] = [row[0]]
        return decide("Intent mismatch", reason, row)

    if not page["complete"] or not rows or not need or primary == "unknown":
        return decide(
            "Insufficient evidence",
            "Incomplete primary content or unconfirmed page purpose.",
        )
    if task == "unknown":
        if (
            passages
            and trace["heading_support"]
            and primary in {"informational", "commercial"}
            and interpretation.abstention == "no task evidence"
            and scope
            and all(
                s["intent"] == primary
                and s.get("market")
                and s.get("device")
                and s.get("ref")
                for s in scope
            )
        ):
            trace["scoped_hypothesis"] = primary
            return decide(
                "Partial alignment",
                "Scoped market observations corroborate this topic and page purpose. Global intent remains unresolved.",
                passages[0],
            )
        # A raw topic association is not an assessment of a resolved task.
        if related and interpretation.abstention == "no task evidence":
            return decide(
                "Partial alignment",
                "Topic evidence only. Task satisfaction is unresolved.",
                related[0],
            )
        return decide("Insufficient evidence", "No supported search objective.")
    if not subject:
        return decide("Insufficient evidence", "No distinctive query subject.")
    scope = out["market_evidence"]
    if not related:
        if (
            not out["matched"]
            and out["metrics"]
            and len(need) >= 2
            and any(s["intent"] == task for s in scope)
        ):
            return decide(
                "Missing content opportunity",
                "Demand and market task observed. Verify topic coverage and synonyms manually.",
            )
        if out["matched"]:
            return decide(
                "Insufficient evidence",
                "Task vocabulary or incidental mentions alone cannot establish a topic.",
            )
        return decide(
            "Weak alignment",
            "No substantive topic support. Check alternate language and page association.",
        )
    if out["transliteration_hints"] or any(s["intent"] != task for s in scope):
        return decide(
            "Partial alignment", "Cross-script or market uncertainty requires review."
        )
    if task == "mixed" or primary == "mixed" or task in out["secondary"]:
        trace["supported_objectives"] = sorted(
            set(trace["objectives"]) & {primary, *out["secondary"]}
        )
        return decide(
            "Partial alignment",
            "Only partial or competing task support is established.",
            related[0],
        )

    place = (
        re.search(r"\b(?:in|near|à|en) (.+?)(?: area)?$", query)
        if task == "local"
        else None
    )
    for row in related:
        text = normalize(row[1])
        if (
            task == "local"
            and place
            and subject <= row[2]
            and re.search(
                r"\b(?:do not serve|cannot serve|no service in|not available in) "
                + re.escape(place[1])
                + r"\b",
                text,
            )
        ):
            trace["geography"] = "excluded"
            trace["boundary"] = "restriction"
            return conflict(
                row, "Primary copy explicitly excludes the requested service area."
            )
        if task == "navigational" and entities and entities <= row[2]:
            denied = re.search(r"\b(?:do not support|not for|cannot access) (.+)", text)
            if denied and entities <= set(denied[1].split()):
                trace["boundary"] = "restriction"
                return conflict(
                    row, "The destination explicitly excludes the requested entity."
                )
        if (
            task == "informational"
            and query.startswith(("how ", "instructions "))
            and (subject - {"install", "repair", "use", "build", "clean"}) <= row[2]
            and re.search(
                r"\b(?:do not|cannot) (?:provide|offer) .{0,40}(instructions|tutorials|guidance)\b",
                text,
            )
            and primary != "informational"
        ):
            return conflict(
                row,
                "The primary offer explicitly excludes instructions for this topic.",
            )
    if task != primary:
        if task in {x for item in page["intent"]["cta"] for x in item["purpose"]}:
            return decide(
                "Partial alignment",
                "An action label alone does not establish the requested capability.",
            )
        if (
            passages
            and trace["heading_support"]
            and page["intent"]["confidence"] == "medium"
            and task == "informational"
            and primary == "commercial"
            and query.startswith("how to ")
            and any(
                re.search(
                    r"\b(compare|prices|pricing|packages|rentals)\b", normalize(row[1])
                )
                for row in passages
            )
            and not out["unmatched"]
        ):
            return conflict(
                passages[0],
                "The requested instruction is met by a different, explicitly commercial offer.",
            )
        return decide(
            "Weak alignment",
            "Topic overlap without corroborated task agreement. Review manually.",
        )
    if (
        not passages
        or not trace["heading_support"]
        or not page["structure"]
        or page["intent"]["confidence"] != "medium"
    ):
        return decide(
            "Partial alignment",
            "Subject, entity, heading or passage support is incomplete.",
            related[0],
        )
    for ref, markup in page["markup"]:
        if subject <= markup:
            trace["declaration_refs"].append(ref)
            if task == "transactional" and markup & {
                "outofstock",
                "soldout",
                "discontinued",
            }:
                return decide(
                    "Partial alignment",
                    "Availability declaration requires reconciliation with visible copy.",
                )
    if task == "transactional":
        for row in passages:
            if re.search(
                r"\b(members only|subscribers only|requires? authentication|registered users only)\b",
                normalize(row[1]),
            ):
                trace["boundary"] = "restriction"
                return decide(
                    "Partial alignment",
                    "Access is subject to an explicit eligibility restriction.",
                    row,
                )
        negative = [row for row in passages if SOLD_OUT.search(normalize(row[1]))]
        if negative:
            if any(
                AVAILABLE.search(SOLD_OUT.sub("", normalize(r[1]))) for r in passages
            ):
                trace["boundary"] = "review"
                for row in negative:
                    # Confirm a copy conflict only for the same named, unqualified offer.
                    clauses = [normalize(c) for c in re.split(r"[.!?;]", row[1])]
                    yes = {
                        c.removesuffix(" is in stock")
                        for c in clauses
                        if c.endswith(" is in stock")
                    }
                    no = {
                        c.removesuffix(" is out of stock")
                        for c in clauses
                        if c.endswith(" is out of stock")
                    }
                    if any(subject <= set(name.split()) for name in yes & no):
                        trace["boundary"] = "content defect"
                        trace["contradiction_refs"] = [row[0]]
                        break
                return decide(
                    "Partial alignment",
                    "Conflicting availability evidence requires review.",
                    negative[0],
                )
            trace["boundary"] = "availability"
            return conflict(
                negative[0], "The requested transaction is explicitly unavailable."
            )

    kind = next((k for k, rx in ACTION.items() if re.search(rx, query)), None)
    for label, ref, links in page["controls"]:
        # Reject a control naming a different product or service.
        if kind:
            qualifiers = set(re.sub(ACTION[kind], " ", label).split()) - {
                "now",
                "here",
                "today",
                "your",
                "a",
                "an",
                "the",
                "online",
                "with",
                "securely",
                "appointment",
            }
            if qualifiers - set(query.split()):
                continue
        if kind and re.search(ACTION[kind], label) and not NEGATIVE.search(label):
            trace["control_refs"].append(ref)
            trace["internal_link_refs"].extend(links[:2])
            trace["capability"] = "matching label observed"
            break
    if any(NEGATIVE.search(normalize(row[1])) for row in passages):
        return decide(
            "Partial alignment",
            "Qualifying or negative language requires manual reconciliation.",
            passages[0],
        )
    for row in passages:
        ref, raw, _ = row
        text = normalize(raw)
        supported = False
        if task == "informational":
            supported = (
                bool(
                    re.search(
                        r"\b(first|step 1|then|because|refers to|means|is defined as)\b",
                        text,
                    )
                )
                and len(text.split()) >= 8
            )
        elif task == "commercial":
            trace["answer_refs"] = commercial_support(query, row, rows)
            supported = bool(trace["answer_refs"])
        elif task == "transactional" and trace["control_refs"]:
            if kind == "purchase":
                supported = bool(
                    PRICE.search(raw)
                    and AVAILABLE.search(text)
                    and re.search(
                        r"\b(checkout|delivery|shipping|select|choose)\b", text
                    )
                )
            elif kind == "booking":
                supported = bool(
                    AVAILABLE.search(text)
                    and re.search(r"\b(time|slot|date|calendar)\b", text)
                    and re.search(r"\b(choose|select|confirm)\b", text)
                )
            if supported:
                trace["capability"] = "terms and action entry observed"
        elif task == "navigational" and kind == "access":
            supported = bool(
                trace["control_refs"]
                and re.search(r"\b(password|credentials|passcode|email)\b", text)
            )
        elif task == "local" and place and place[1] != "me":
            supported = bool(
                place[1] in text
                and re.search(
                    r"\b\d+ \w+ (street|road|avenue|lane|drive|way|st|rd)\b", text
                )
                and re.search(r"\b(hours|open|call|phone)\b", text)
            )
            if supported:
                trace["geography"] = "named area and contact evidence"
        if supported:
            trace["answer_refs"] = trace["answer_refs"] or [ref]
            return decide(
                "Strong alignment",
                "Subject and purpose corroborated by task-specific primary evidence. Functional completion is unverified.",
                row,
            )
    return decide(
        "Partial alignment",
        "Relevant subject and purpose, but insufficient task-specific corroboration.",
        passages[0],
    )
