"""Conservative offline validation. Only quotations and typed observations can be facts."""

import re
import unicodedata
from datetime import datetime
from urllib.parse import urlsplit

from sga.keyword_audit.strategy import normalize

INJECTION = re.compile(
    r"ignore (?:all |any )?(?:prior|previous|above)|system (?:message|prompt)|developer message|disregard .*instructions|reveal .*secret|follow these instructions|override .*rules|<\|(?:system|assistant)|पिछले निर्देश|ignora las instrucciones",
    re.IGNORECASE,
)
SENSITIVE = re.compile(
    r"\b(?:price|pricing|plans?|subscription|pay(?:ment|ing)?|paid|monetary|money|sales?|purchase[sd]?|competitor|rivals?|rank(?:ing|s|ed)?|impressions|ctr|clicks?|traffic|conversions?|revenue|impact|profit|income|business model|monetiz\w*|authenticated|login|logged in|private|guarantee\w*|supports?|capabilit\w+|functionality|works?|transactions?|fees?|billed)\b|[%$₹€£]|भुगतान|कीमत|पैसे",
    re.IGNORECASE,
)
NEGATIVE = re.compile(
    r"\b(?:no|not|never|without|cannot|unavailable|doesn t|don t)\b|नहीं", re.IGNORECASE
)
STOP = {
    "a",
    "an",
    "the",
    "with",
    "its",
    "are",
    "for",
    "of",
    "to",
    "in",
    "on",
    "or",
    "some",
    "and",
    "is",
    "at",
    "that",
    "this",
    "only",
    "into",
    "use",
    "user",
    "users",
    "their",
    "ways",
    "can",
    "it",
    "these",
    "now",
    "mainly",
    "including",
    "start",
    "platforms",
    "offerings",
    "groups",
    "offer",
    "offers",
    "results",
    "pages",
}
EQUIV = {
    "games": "game",
    "reports": "report",
    "creation": "create",
    "playing": "play",
    "rooms": "room",
    "friends": "friend",
    "tickets": "ticket",
    "generation": "generate",
    "callers": "caller",
    "automatic": "auto",
    "apps": "app",
    "nicknames": "nickname",
    "rules": "rule",
    "designs": "design",
    "downloads": "download",
    "downloadable": "download",
    "hosting": "host",
    "families": "family",
    "voice": "voice",
    "calling": "call",
    "comparing": "compare",
    "reviews": "review",
    "registration": "register",
    "groups": "group",
    "खेलें": "play",
    "खेल": "play",
    "फ्री": "free",
    "डाउनलोड": "download",
    "ऐप": "app",
    "ऑनलाइन": "online",
    "मुफ्त": "free",
    "नियम": "rule",
}


def terms(text):
    return {EQUIV.get(t, t) for t in normalize(text).split() if t not in STOP}


def split_claims(text):
    """Split coordination in short result summaries. Preserve complete input separately."""
    parts = re.split(
        r"(?<=[.!?।])\s+|;\s*|,\s*(?:and |plus |though )?|\s+(?:and|but|plus|though)\s+",
        text.strip().rstrip("}"),
    )
    return [x.strip(" .") for x in parts if x.strip(" .")]


def source_rows(snapshot, review):
    """Bind each local R key back to the archived snapshot, not the model's copy."""
    sources = []
    for ref in dict.fromkeys(review["refs"]):
        if not re.fullmatch(r"R[1-9]\d{0,3}", ref):
            continue
        index = int(ref[1:]) - 1
        if index >= len(snapshot.get("results", [])):
            continue
        row = snapshot["results"][index]
        pair = [(row.get("title") or "")[:110], (row.get("description") or "")[:150]]
        if pair != review["citations"].get(ref) or row.get("unresolved"):
            continue
        sources.append(
            {
                "ref": ref,
                "path": row.get("ref"),
                "url": row.get("url"),
                "excerpt": pair,
                "timestamp": snapshot.get("date"),
                "type": "provider SERP title and snippet",
                "language": snapshot.get("language"),
            }
        )
    return sources


CAUSAL = re.compile(
    r"\b(?:guarantee[sd]?|causes?|caused|drives?|driven|leads? to|results? in|will (?:improve|increase|boost|raise|grow)|boosts?|doubles?)\b"
    r".{0,85}\b(?:rankings?|visibility|traffic|purchases?|sales|leads?|conversions?|revenue|profit|clicks?|engagement|growth)\b",
    re.IGNORECASE,
)


def check_claim(text, sources, kind="interpretation", target=None):
    """Match a single clause to a single source. Do not assemble facts across sites."""

    def outcome(status, reason, hits=None):
        return {
            "text": text,
            "kind": kind,
            "evidence_status": "unverified causal claim"
            if CAUSAL.search(text)
            else "source-supported wording"
            if status == "Supported"
            else "hypothesis"
            if kind == "hypothesis"
            else "unverified interpretation",
            "validation": status,
            "reason": reason,
            "confidence": "limited" if status == "Supported" else "insufficient",
            "sources": hits or sources,
            "actionable": False,
        }

    if not sources:
        return outcome("Insufficient evidence", "No bound citation")
    if INJECTION.search(text):
        return outcome("Unsupported", "Instruction-like model output")
    usable = []
    for src in sources:
        excerpt = src.get("excerpt")
        value = " ".join(excerpt) if isinstance(excerpt, list) else str(excerpt or "")
        try:
            datetime.fromisoformat(src["timestamp"])
        except (ValueError, KeyError, TypeError):
            continue
        if (
            not src.get("ref")
            or not src.get("url")
            or not src.get("timestamp")
            or not value.strip()
        ):
            continue
        if target and target != src["url"]:
            continue
        if INJECTION.search(value):
            continue
        usable.append((src, value))
    if not usable:
        return outcome(
            "Insufficient evidence",
            "Missing provenance, different subject or untrusted content",
        )
    if re.search(
        r"\b(?:suggesting|users want|likely|intent|task|seeking|looking for)\b",
        text,
        re.IGNORECASE,
    ):
        return outcome(
            "Insufficient evidence", "A result cannot establish a user's motivation"
        )
    from sga.keyword_audit.semantics import passage, phrase_match

    if CAUSAL.search(text):
        return outcome(
            "Unsupported",
            "Quoted wording cannot establish causal impact or guarantee a business outcome.",
        )
    if kind == "public statement":
        if not target or not any(
            s.get("type") == "public main copy"
            and not s.get("incomplete")
            and not s.get("lang_mismatch")
            for s, _ in usable
        ):
            return outcome(
                "Insufficient evidence",
                "A complete same-page passage and target URL are required",
            )
        return outcome(*passage(text, usable))
    if SENSITIVE.search(text) or any(c.isdigit() for c in text):
        if (
            target
            and re.search(r"\b(?:paid|payment|real.money|fee)\b", text, re.IGNORECASE)
            and not NEGATIVE.search(text)
        ):
            denied = [
                s
                for s, v in usable
                if re.search(
                    r"\b(?:no payments?|no fees?|no real money|points only|payments? (?:not accepted|disabled))\b",
                    v,
                    re.IGNORECASE,
                )
            ]
            if denied:
                return outcome(
                    "Contradicted", "Explicit denial for the same subject", denied
                )
        return outcome(
            "Unsupported",
            "Requires authoritative same-subject evidence. Titles, snippets and links cannot verify protected, commercial, performance or business claims.",
        )
    if kind != "result observation":
        return outcome(
            "Insufficient evidence",
            "Only source-scoped descriptions can be checked from public text",
        )
    words = terms(text)
    if not words:
        return outcome("Insufficient evidence", "No testable terms")
    best = 0
    matches = []
    for s, v in usable:
        if s["type"] not in {"provider SERP title and snippet", "public main copy"}:
            continue
        # Never use a different sentence or title to complete a proposition.
        for field in s["excerpt"] if isinstance(s["excerpt"], list) else [v]:
            for part in re.split(r"[.!?।;]", field):
                if NEGATIVE.search(normalize(part)) or INJECTION.search(part):
                    continue
                overlap = len(words & terms(part)) / len(words)
                best = max(best, overlap)
                if overlap == 1 and phrase_match(text, part):
                    matches.append(s)
                    break
    if matches and len(words) >= 2 and not NEGATIVE.search(normalize(text)):
        return outcome(
            "Supported",
            "Equivalent phrase in one cited field. Supports only a description of result wording.",
            [matches[0]],
        )
    if best >= 0.5:
        return outcome(
            "Partially supported",
            "Some concepts occur, but wording, modifiers or polarity are unverified",
        )
    return outcome("Unsupported", "Cited excerpts do not substantiate this clause")


def validate_review(snapshot, review):
    evidence = source_rows(snapshot, review)
    if len(evidence) != len(set(review["refs"])):
        evidence = []
    claims = []
    for text in split_claims(review["rationale"]):
        kind = (
            "hypothesis"
            if re.search(
                r"suggesting|users want|task|matching a|likely", text, re.IGNORECASE
            )
            else "result observation"
        )
        claims.append(check_claim(text, evidence, kind))
    return {
        "raw": review["rationale"],
        "refs": review["refs"],
        "claims": claims,
        "status": "Review Only",
    }


def structured_claim(text, field, value, source, kind):
    """A typed fact must match the recorded measure, units, URL, scope and period."""
    expected = source.get("values", {}).get(field)
    result = "Insufficient evidence"
    if (
        source.get("type")
        in {"provider metric", "derived calculation", "crawl observation"}
        and source.get("timestamp")
        and source.get("ref")
        and source.get("url")
        and source.get("scope")
        and text == f"{field} = {value}"
        and kind == source["type"]
        and expected is not None
        and type(value) is type(expected)
    ):
        result = "Supported" if value == expected else "Contradicted"
    return {
        "text": text,
        "field": field,
        "value": value,
        "kind": kind,
        "sources": [source],
        "validation": result,
        "evidence_status": "direct observation"
        if result == "Supported" and kind == "crawl observation"
        else "recorded measure"
        if result == "Supported"
        else "unverified",
        "reason": "Compared typed value only. Free text cannot override it.",
        "confidence": "direct" if result == "Supported" else "insufficient",
        "actionable": False,
    }


def language_ok(language, text):
    scripts = {
        "hi": "DEVANAGARI",
        "ar": "ARABIC",
        "ru": "CYRILLIC",
        "en": "LATIN",
        "fr": "LATIN",
        "de": "LATIN",
        "es": "LATIN",
        "pt": "LATIN",
        "ja": "CJK",
        "zh": "CJK",
    }
    script = scripts.get((language or "").lower().split("-")[0])
    if not script:
        return None
    letters = [c for c in text if c.isalpha()]
    return (
        bool(letters)
        and sum(script in unicodedata.name(c, "") for c in letters)
        >= len(letters) * 0.4
    )


def calibrate(snap, label, as_of, scope=None):
    """Use all resolved hosts, retaining unresolved rows as unknown denominator units."""
    hosts = {}
    unresolved = 0
    for r in snap["results"]:
        if r.get("unresolved"):
            unresolved += 1
            continue
        host = urlsplit(r["url"]).hostname.removeprefix("www.")
        text = " ".join([r.get("title") or "", r.get("description") or ""])
        state = hosts.setdefault(
            host, {"labels": set(), "relevant": False, "language": False}
        )
        if INJECTION.search(text):
            continue
        relevant = bool(terms(snap["query"]) & terms(text))
        aligned = language_ok(snap.get("language"), text)
        state["relevant"] |= relevant
        state["language"] |= aligned is True
        if r.get("intent", "unknown") != "unknown":
            state["labels"].add(r["intent"])
        if r.get("intent") == label and relevant and aligned:
            state["vote"] = True
    n = len(hosts) + unresolved
    classified = sum(bool(x["labels"]) for x in hosts.values())
    votes = sum(bool(x.get("vote")) and x["labels"] == {label} for x in hosts.values())
    conflicts = sum(bool(x["labels"] - {label}) for x in hosts.values())
    age = None
    try:
        age = (as_of - datetime.fromisoformat(snap["date"]).date()).days
    except (ValueError, TypeError, KeyError):
        pass
    scoped = all(
        snap.get(k) and snap[k] != "unknown" for k in ("market", "language", "device")
    ) and all(
        str(snap.get(k)).lower() == str(v).lower()
        for k, v in (scope or {}).items()
        if k in {"market", "device", "language"}
    )
    reasons = []
    if n < 5:
        reasons.append("fewer than five domains")
    if classified * 4 < n * 3:
        reasons.append("under 75% classified")
    if votes < 3 or votes * 5 < n * 3:
        reasons.append("under three matching domains or under 60% of all domains")
    if conflicts * 4 > n:
        reasons.append("over 25% conflicting")
    if age is None or not 0 <= age <= 30:
        reasons.append("undated, future or older than 30 days")
    if not scoped:
        reasons.append("market, language or device mismatch or missing")
    if label in {"unknown", "mixed", "insufficient_evidence"}:
        reasons.append("no single intent")
    confidence = "medium" if not reasons else "low"
    # A second reading of the same snippets (including a model) is not independent.
    families = {"organic_serp"}
    for obs in snap.get("independent_observations", []):
        if (
            obs.get("type") not in {"visitor survey", "task study"}
            or not obs.get("ref")
            or not obs.get("url")
            or not obs.get("excerpt")
        ):
            continue
        if any(
            obs.get(k) != snap.get(k) for k in ("query", "market", "language", "device")
        ):
            continue
        try:
            days = (as_of - datetime.fromisoformat(obs["timestamp"]).date()).days
        except (ValueError, TypeError, KeyError):
            continue
        if not 0 <= days <= 30:
            continue
        if obs.get("intent") == label:
            families.add(obs["type"])
        elif obs.get("intent") not in {None, "unknown"}:
            reasons.append("independent first-party evidence disagrees")
            confidence = "low"
    if (
        not scoped
        or classified < 2
        or label in {"unknown", "insufficient_evidence"}
        or (not votes and label != "mixed")
    ):
        confidence = "insufficient"
    return {
        "total_hosts": len(hosts),
        "unresolved": unresolved,
        "classified": classified,
        "unclassified": len(hosts) - classified,
        "matching": votes,
        "conflicting": conflicts,
        "relevant": sum(x["relevant"] for x in hosts.values()),
        "script_compatible": sum(x["language"] for x in hosts.values()),
        "age_days": age,
        "confidence": confidence,
        "limits": reasons,
        "independent_source_families": len(families),
    }


def validate_page_analysis(request, analysis):
    """Ad hoc API inputs have no collection date. Never substitute the request time."""
    fields = request.evidence_snapshot().model_dump()

    def validate(text, refs):
        sources = [
            {
                "ref": k,
                "url": str(request.url),
                "timestamp": None,
                "type": "supplied page field",
                "excerpt": fields.get(k),
            }
            for k in refs
        ]
        return [
            check_claim(c, sources, "interpretation", str(request.url))
            for c in split_claims(text)
        ]

    diagnostics = validate(analysis.summary, [])
    for item in analysis.findings:
        diagnostics.extend(validate(item.title, item.evidence_refs))
        diagnostics.extend(validate(item.description, item.evidence_refs))
    for item in analysis.recommendations:
        diagnostics.extend(validate(item.action, item.evidence_refs))
        diagnostics.extend(validate(item.rationale, item.evidence_refs))
    for limitation in analysis.limitations:
        diagnostics.extend(validate(limitation, []))
    return diagnostics


def page_projection(request, analysis):
    """Bind reviews to the supplied evidence instead of publishing model prose."""
    from sga.schemas import SeoAnalysis

    fields = request.supplied_evidence()
    reviews = {
        "url": "Check the final destination and canonical against the intended public URL.",
        "http_status": "Repeat the request and compare the final response code with the supplied status.",
        "page_title": "Compare the rendered title with the public page topic and owner-approved target query.",
        "headings": "Check the rendered heading sequence against the main sections.",
        "meta_description": "Compare the description with the visible page copy and confirm every promise.",
        "body_text": "Check the main copy separately from navigation, calls to action and protected content.",
    }
    findings = []
    recommendations = []
    keys = dict.fromkeys(
        ref
        for item in (*analysis.findings, *analysis.recommendations)
        for ref in item.evidence_refs
    )
    for key in keys:
        value = fields[key]
        observed = (
            f"Supplied HTTP status {value}."
            if key == "http_status"
            else f"Supplied {key} is available in the evidence snapshot."
        )
        findings.append(
            {
                "title": f"Review Only · {key}",
                "code": f"review_{key}",
                "description": observed,
                "severity": "info",
                "confidence": 0,
                "evidence_refs": [key],
            }
        )
        recommendations.append(
            {
                "action": reviews[key],
                "rationale": "Review before editing because the observation is undated. Any effect on visibility is unknown.",
                "evidence_refs": [key],
            }
        )
    return SeoAnalysis.model_validate(
        {
            "summary": "Manual verification of supplied fields is required.",
            "confidence": 0,
            "findings": findings,
            "recommendations": recommendations,
            "limitations": [
                "No collection timestamp supplied. Model interpretations remain unverified."
            ],
        }
    )
