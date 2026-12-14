"""Page purpose and task fit. No provider calls or site-specific rules."""

import re
from collections import Counter
from urllib.parse import urlsplit

from sga.keyword_audit.strategy import CUES, STOP, SYNONYMS, contains, normalize
from sga.keyword_audit.validation import EQUIV, INJECTION

TYPES = {
    "product": ("transactional", "product|add to cart|buy now|अभी खरीदें"),
    "service": ("commercial", "services|service packages|सेवाएं|सेवाएँ"),
    "category": ("commercial", "category|collections|browse|catalog"),
    "article": ("informational", "blog|article|news|noticias|समाचार"),
    "guide": ("informational", "guide|tutorial|how to|rules|guía|नियम|कैसे|kaise|गाइड"),
    "pricing": ("commercial", "pricing|price plans|subscription plans|प्राइसिंग|कीमत"),
    "comparison": ("commercial", "comparison|compare|versus|vs|तुलना"),
    "FAQ": ("informational", "faq|frequently asked|सवाल जवाब"),
    "location": ("local", "location|locations|directions|opening hours|पता"),
    "contact": ("navigational", "contact|contact us|संपर्क|कॉन्टैक्ट"),
    "tool": (
        "transactional",
        "calculator|generator|converter|interactive tool|कैलकुलेटर|जनरेटर",
    ),
    "documentation": (
        "informational",
        "documentation|docs|api reference|troubleshooting",
    ),
    "policy": (
        "informational",
        "privacy|terms of use|policy|disclaimer|terms|पॉलिसी|डिस्क्लेमर|शर्तें",
    ),
    "landing": ("commercial", "features|solutions|फ़ीचर्स|request a demo|benefits"),
}
EXTRA = {
    "informational": "how to|guide|faq|documentation|news|niyam|matlab|जानें|सीखें|गाइड|guía|कैसे|क्यों|समझें|explained|qué es",
    "commercial": "comparison|plans|packages|services|features|prices|कीमत|दाम|daam|फ़ीचर्स|प्राइसिंग",
    "transactional": "add to cart|generate|calculator|calculate|generator|start trial|host a|join a|खेलें|होस्ट|जॉइन|खरीदो|खरीदना|kharido|खेलो|khelo|khele|खेलना|khelna|बुक|try now|enroll|book now",
    "local": "locations|opening hours|पास में|mere paas|nazdik",
    "navigational": "contact us|sign in|support|संपर्क|लॉगिन",
}
LEX = {
    k: re.compile(
        r"(?<!\S)(?:"
        + "|".join(re.escape(normalize(x)) for x in (CUES[k] + "|" + v).split("|"))
        + r")(?!\S)"
    )
    for k, v in EXTRA.items()
}
RELATED = re.compile(
    r"^(related (posts|articles|products)|you may also like|read next|advertisement|sponsored|संबंधित)"
)
STAGE = {
    "informational": "learn",
    "commercial": "evaluate",
    "transactional": "act",
    "local": "visit",
    "navigational": "reach destination",
}


def signals(text):
    s = normalize(text)
    return {k for k, rx in LEX.items() if rx.search(s)}


def query_task(query, fallback="unknown"):
    s = normalize(query)
    cues = signals(s)
    if re.search(
        r"(^| )(how to|kaise|क्या|kya|कैसे|meaning|what is|matlab|cómo|नियम|rules|niyam)( |$)",
        s,
    ):
        return "informational"
    if "local" in cues:
        return "local"
    if (contains(s, "online") or contains(s, "ऑनलाइन")) and contains(s, "play"):
        cues.add("transactional")
    return next(iter(cues)) if len(cues) == 1 else "mixed" if cues else fallback


def profile(page, index, repeated=frozenset()):
    c = page.primary_content
    url = str(getattr(page, "final_url", ""))
    title = getattr(page, "page_title", None) or ""
    result = {
        "intent": "unknown",
        "secondary": [],
        "types": [],
        "business": "Owner confirmation required",
        "conversion": "Unverified",
        "journey": "unknown",
        "cta": [],
        "basis": [],
        "scores": {},
        "reason": "Insufficient complete public evidence",
        "confidence": "insufficient",
    }
    if not c or c.method == "legacy" or c.incomplete or page.http_status != 200:
        return result
    blocks = []
    related = None
    for j, (tag, text) in enumerate(c.sections):
        if tag in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            if related and tag <= related:
                related = None
            if RELATED.search(normalize(text)):
                related = tag
        if related or (text in repeated and tag != "h1") or INJECTION.search(text):
            continue
        blocks.append((j, tag, text))
    body = [x for x in blocks if not x[1].startswith("h") and x[1] != "summary"]
    if not body or (len(blocks) == 1 and len(normalize(body[0][2]).split()) < 2):
        return result
    if INJECTION.search(title):
        title = ""
    scores = Counter()
    support = Counter()
    anchors = set()
    types = []
    path = normalize(urlsplit(url).path)
    if url and (not path or path == normalize(c.language or "unknown")):
        types.append("homepage")
    headlines = [(-1, "title", title)] + [x for x in blocks if x[1] == "h1"]
    headline = normalize(" ".join(x[2] for x in headlines))
    intro = normalize(" ".join(x[2] for x in body[:3]))
    for name, (label, words) in TYPES.items():
        if any(
            contains(headline, w)
            or contains(path, w)
            or (name in {"product", "location"} and contains(intro, w))
            for w in words.split("|")
        ):
            types.append(name)
            if name != "landing" or not types[:-1]:
                scores[label] += 2
    if not types and c.ctas:
        types.append("landing")
    result["types"] = types

    def note(j, tag, text, weight):
        labels = signals(text)
        if re.search(r"(^| )(how to|कैसे|kaise|cómo)( |$)", normalize(text)):
            labels.discard("transactional")
        if tag in {"title", "h1"}:
            labels.update(
                label
                for label, words in TYPES.values()
                if any(contains(normalize(text), w) for w in words.split("|"))
            )
        if not labels:
            return
        if tag in {"title", "h1"}:
            anchors.update(labels)
        for label in sorted(labels):
            if weight <= 2 and support[label] >= 4:
                continue
            scores[label] += weight
            support[label] += 1
        result["basis"].append(
            {
                "ref": f"crawl.pages[{index}]."
                + ("page_title" if j == -1 else f"primary_content.sections[{j}]"),
                "value": text,
                "signals": sorted(labels),
                "weight": weight,
            }
        )

    for x in headlines:
        note(*x, 4)
    for x in body[:3]:
        note(*x, 2)
    for x in blocks:
        if x not in body[:3] and x[1] != "h1":
            note(*x, 1)
    actions = set()
    for j, text in enumerate(c.ctas):
        found = signals(text)
        if found:
            result["cta"].append(
                {
                    "label": text,
                    "purpose": sorted(found),
                    "ref": f"crawl.pages[{index}].primary_content.ctas[{j}]",
                }
            )
            actions.update(found)
    # Task entry requires paired body and action evidence. A promotional button never votes alone.
    if (
        "transactional" in actions
        and not anchors
        and (
            signals(intro) & actions
            or (
                len(c.ctas) >= 2
                and any(
                    contains(intro, t)
                    for t in ("play", "खेलते", "खेल", "start", "try", "चलाता")
                )
            )
        )
    ):
        scores["transactional"] += 5
        support["transactional"] += 1
    if not any(x["ref"].endswith("page_title") for x in result["basis"]) and title:
        result["basis"].insert(
            0,
            {
                "ref": f"crawl.pages[{index}].page_title",
                "value": title,
                "signals": [],
                "weight": 0,
            },
        )
    for j, tag, text in body[:2]:
        ref = f"crawl.pages[{index}].primary_content.sections[{j}]"
        if not any(x["ref"] == ref for x in result["basis"]):
            result["basis"].append(
                {"ref": ref, "value": text, "signals": [], "weight": 0}
            )
    result["scores"] = dict(scores)
    eligible = [
        k
        for k, v in scores.most_common()
        if v >= 4
        and support[k]
        and (k in anchors or support[k] >= 2 or (k in actions and v >= 5))
    ]
    primary = eligible[0] if eligible else "unknown"
    substantial = [
        k
        for k in eligible
        if k in anchors and support[k] >= 2 and scores[k] >= scores[primary] * 0.7
    ]
    if len(substantial) > 1:
        primary = "mixed"
    secondary = [
        k
        for k, v in scores.most_common()
        if k != primary and v >= 3 and support[k] >= 2
    ]
    if primary == "mixed":
        secondary = substantial
    if primary == "unknown" and not anchors and len(eligible) == 0:
        secondary = []
    if actions:
        result["conversion"] = "Observed CTA purposes only · " + ", ".join(
            sorted(actions)
        )
    if primary == "transactional" and primary in actions:
        result["business"] = (
            "Facilitate a user action (inferred, business outcome unverified)"
        )
    result.update(
        intent=primary,
        secondary=secondary,
        journey=STAGE.get(primary, primary),
        confidence="medium"
        if primary in anchors and support[primary] >= 2
        else "low"
        if eligible
        else "insufficient",
        reason="Title, H1 and introduction weighted above supporting sections. CTA labels alone do not establish page purpose."
        if eligible
        else "No sufficiently corroborated task",
    )
    return result


TRANSLATIONS = {
    "how": "kaise kaisey कैसे cómo",
    "what": "kya क्या",
    "rule": "rules niyam नियम kayde",
    "game": "games गेम खेल khel",
    "play": "playing khele khelein khelte khelna khela khelo खेलते खेलना खेलें खेलो",
    "price": "prices pricing daam kimat keemat दाम कीमत प्राइसिंग",
    "booking": "reserve book बुक",
    "buy": "purchase kharide खरीदें",
    "ticket": "tickets टिकट टिकिट",
    "number": "numbers नंबर अंक",
    "pattern": "patterns पैटर्न",
    "prize": "prizes इनाम पुरस्कार",
    "hindi": "हिंदी हिन्दी",
    "online": "ऑनलाइन",
    "free": "muft मुफ्त मुफ़्त फ्री फ़्री",
    "meaning": "definition matlab मतलब अर्थ",
    "guide": "गाइड guía",
    "doctor": "physician चिकित्सक डॉक्टर",
    "near": "paas पास",
    "location": "address पता",
    "generate": "generator जनरेटर",
    "login": "signin लॉगिन",
    "guidebook": "manual handbook",
    "tool": "tools टूल",
    "phone": "mobile मोबाइल फ़ोन फोन",
    "host": "hosting होस्ट",
    "join": "जॉइन",
    "office": "ऑफिस ऑफ़िस",
    "download": "डाउनलोड",
    "digital": "डिजिटल",
    "virtual": "वर्चुअल",
    "english": "अंग्रेजी अंग्रेज़ी",
    "calculator": "कैलकुलेटर",
    "compare": "comparison तुलना",
}
ALIASES = {
    normalize(term): key
    for key, values in TRANSLATIONS.items()
    for term in [key, *values.split()]
}
FILLERS = STOP | {
    "hai",
    "hain",
    "hota",
    "hoti",
    "h",
    "se",
    "aur",
    "mein",
    "me",
    "ko",
    "ka",
    "ki",
    "ke",
    "kya",
    "tha",
    "aap",
    "kar",
    "kare",
    "kaise",
    "is",
    "are",
    "does",
    "do",
    "online",
    "से",
    "को",
    "है",
    "हैं",
    "होता",
    "होती",
    "और",
    "एक",
    "में",
}
# Unambiguous vocabulary maps first. Use consonant signatures only as a review hint.
ROMAN = dict(
    zip("कखगघचछजझटठडढतथदधनपफबभमयरलवशषसह", "kkggccjjttddttddnppbbmyrlvsssh", strict=True)
)


def skeleton(word):
    word = re.sub("ं(?=[पफबभम])", "म", word).replace("ं", "न")
    s = "".join(ROMAN.get(c, c) for c in word)
    return re.sub(r"[^bcdfghjklmnpqrstvwxyz]", "", s)


def concepts(text, aliases=None):
    text = normalize(text)
    for key, canonical in (aliases or {}).items():
        if " " in key:
            text = (
                (" " + text + " ")
                .replace(" " + key + " ", " " + canonical + " ")
                .strip()
            )
    return {
        (aliases or {}).get(w, ALIASES.get(w, SYNONYMS.get(w, EQUIV.get(w, w))))
        for w in normalize(text).split()
        if w not in FILLERS
    }


def index_page(page, info, index, aliases, repeated):
    c = page.primary_content
    title = page.page_title or ""
    if INJECTION.search(title):
        title = ""
    fields = [("page_title", title)]
    copy_refs = set()
    related = None
    for j, (tag, text) in enumerate(c.sections):
        if tag.startswith("h"):
            if related and tag <= related:
                related = None
            if RELATED.search(normalize(text)):
                related = tag
        if related or text in repeated or INJECTION.search(text):
            continue
        fields.append((f"primary_content.sections[{j}]", text))
        if tag in {"p", "li", "dd", "tr", "blockquote", "article", "section", "div"}:
            copy_refs.add(f"crawl.pages[{index}].primary_content.sections[{j}]")
    rows = [
        (f"crawl.pages[{index}]." + key, text, concepts(text, aliases))
        for key, text in fields
    ]
    return {
        "copy_refs": copy_refs,
        "head": concepts(title, aliases)
        | set().union(*(concepts(t, aliases) for tag, t in c.sections if tag == "h1")),
        "rows": rows,
        "body": set().union(*(x[2] for x in rows[1:])),
        "cta": concepts(" ".join(c.ctas), aliases),
        "lang": (c.language or "").lower().split("-")[0],
        "intent": info,
        "complete": bool(
            c.method != "legacy" and not c.incomplete and page.http_status == 200
        ),
        "structure": any(tag == "h1" for tag, t in c.sections),
    }


def align(record, page, markets, aliases):
    q = record["query"]
    task = query_task(q, record.get("intent", "unknown"))
    out = {
        "query_task": task,
        "primary": "unknown",
        "secondary": [],
        "market_refs": [],
        "evidence": [],
        "query": q,
        "id": record["id"],
        "observed_url": record.get("url"),
        "gsc_indices": record.get("gsc_indices", []),
        "metrics": record.get("gsc_total"),
    }

    def decide(label, reason):
        return {**out, "classification": label, "reason": reason}

    if not page:
        return decide("Insufficient evidence", "No verified landing page association")
    info = page["intent"]
    primary = info["intent"]
    out.update(primary=primary, secondary=info["secondary"])
    need = concepts(q, aliases) - {
        "how",
        "what",
        "why",
        "when",
        "where",
        "who",
        "does",
        "can",
        "क्या",
        "क्यों",
        "कब",
    }
    matches = need & page["body"]
    remaining = need - matches
    hints = {
        w: next(
            (
                x
                for x in sorted(page["body"])
                if skeleton(x) == skeleton(w)
                and bool(re.search("[ऀ-ॿ]", x)) != bool(re.search("[ऀ-ॿ]", w))
            ),
            None,
        )
        for w in remaining
        if len(skeleton(w)) >= 4
    }
    hints = {k: v for k, v in hints.items() if v}
    topic = matches | set(hints.values())
    ranked = sorted(
        page["rows"],
        key=lambda row: (-len(row[2] & topic), row[0] not in page["copy_refs"]),
    )
    evidence = [
        {"ref": ref, "excerpt": text, "concepts": sorted(words & topic)}
        for ref, text, words in ranked
        if words & topic
    ][:3]
    scope = [
        s
        for s in markets
        if s.get("confidence") == "medium"
        and s["language"].lower().split("-")[0] == page["lang"]
    ]
    out.update(
        evidence=evidence,
        matched=sorted(matches),
        unmatched=sorted(remaining),
        transliteration_hints=hints,
        cta_overlap=sorted(page["cta"] & need),
        market_refs=[s["ref"] for s in scope],
        entity_matches=[
            v
            for v in record.get("entities", [])
            if concepts(v, aliases) and concepts(v, aliases) <= page["body"]
        ],
        market_evidence=scope,
    )
    if not page["complete"] or not need or primary == "unknown":
        return decide(
            "Insufficient evidence",
            "Incomplete public content, no distinctive topic or unconfirmed page task",
        )
    if not topic:
        if (
            task != "unknown"
            and record.get("gsc_total")
            and len(need) >= 2
            and any(s["intent"] == task for s in scope)
        ):
            return decide(
                "Missing content opportunity",
                "No topic support found despite observed demand and agreeing market task. Confirm synonyms and alternative pages first.",
            )
        return decide(
            "Insufficient evidence" if task == "unknown" else "Weak alignment",
            "No verified topic match. Check spelling, locale and alternate terms.",
        )
    if task == "unknown":
        return decide(
            "Partial alignment",
            "Topic evidence only. Wording does not resolve the task and market snapshots cannot establish global intent.",
        )
    if (
        task == "mixed"
        or primary == "mixed"
        or task in info["secondary"]
        or any(s["intent"] != task for s in scope)
    ):
        return decide(
            "Partial alignment", "Secondary, mixed or conflicting tasks require review"
        )
    if task != primary:
        if task in {x for item in info["cta"] for x in item["purpose"]}:
            return decide(
                "Partial alignment",
                "CTA mentions the task but ability to complete it is unverified",
            )
        return decide(
            "Intent mismatch" if matches and not remaining else "Weak alignment",
            f"Query suggests {task}, while the main content suggests {primary}. Confirm task expectations.",
        )
    if (
        hints
        or remaining
        or not (matches & page["head"])
        or not page["structure"]
        or info["confidence"] != "medium"
        or task == "transactional"
        or len(matches) < 2
        or not any(
            need <= row[2] and row[0] in page["copy_refs"] for row in page["rows"][1:]
        )
    ):
        return decide(
            "Partial alignment",
            "Compatible task with incomplete topic, structural, language or functional corroboration",
        )
    return decide(
        "Strong alignment",
        "Concordant primary task, heading structure and same-passage topic evidence",
    )


def protocol_aliases(pages, proof):
    """Require a dated, permanent same-host protocol upgrade and self-canonical."""
    result = {}
    if not isinstance(proof, dict) or not proof.get("checked"):
        return result
    from datetime import datetime

    try:
        checked = datetime.fromisoformat(proof["checked"])
    except (ValueError, TypeError):
        return result
    if not isinstance(proof.get("steps"), list) or any(
        not isinstance(x, (list, tuple)) or len(x) != 3 or not isinstance(x[0], str)
        for x in proof["steps"]
    ):
        return result
    for src, status, dst in proof.get("steps", []):
        if (
            status not in (301, 308)
            or not src.startswith("http://")
            or dst != "https://" + src[7:]
            or dst not in pages
        ):
            continue
        pg = pages[dst]
        if not any(
            s == dst and code == 200 and not loc for s, code, loc in proof["steps"]
        ):
            continue
        if any(s == dst and (code != 200 or loc) for s, code, loc in proof["steps"]):
            continue
        if (
            abs((pg.fetched_at.date() - checked.date()).days) > 7
            or not pg.indexability_declarations_complete
        ):
            continue
        if any(s == src and loc != dst for s, _, loc in proof["steps"]):
            continue
        if (
            pg.http_status != 200
            or str(pg.final_url) != dst
            or pg.canonical_declarations != [dst]
            or pg.canonical_link_headers
            or proof.get(dst) != [dst]
        ):
            continue
        result[src] = {
            "target": dst,
            "status": status,
            "checked": proof["checked"],
            "canonical": dst,
            "crawl_time": pg.fetched_at.isoformat(),
        }
    return result
