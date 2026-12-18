"""Deterministic query interpretation. Page and market evidence stay separate."""

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

CUES = {
    "local": "near me|nearby|open now|directions|cerca de mí|près de moi|بالقرب مني|मेरे पास|नज़दीक",
    "informational": "how|what|why|explain|meaning|definition|kaise|kya|kaun|guide|tutorial|learn|rule|rules|tips|when|cómo|qué|guía|cómo hacer|comment|guide pratique|كيف|ما هو|كيفية|دليل|क्या|कैसे|नियम|जानकारी",
    "navigational": "login|log in|sign in|official|contact|support|portal|iniciar sesión|acceso|connexion|تسجيل الدخول|الموقع الرسمي|लॉगिन|संपर्क",
    "commercial": "best|review|reviews|vs|compare|comparison|alternatives|pricing|price|prices|cost|mejor|mejores|precio|comparar|prix|meilleur|أفضل|مقارنة|سعر|कीमत|सबसे अच्छा|तुलना",
    "transactional": "buy|purchase|order|book|reserve|download|subscribe|hire|register|sign up|request a quote|free trial|comprar|reservar|descargar|acheter|réserver|شراء|احجز|تحميل|खरीदें|बुक करें|डाउनलोड",
}


def normalize(value):
    text = unicodedata.normalize("NFKC", value or "").casefold()
    # Keep combining marks in Hindi and other scripts.
    return " ".join(
        "".join(
            c if c.isalnum() or unicodedata.category(c).startswith("M") else " "
            for c in text
        ).split()
    )


def contains(text, phrase):
    return bool(phrase) and f" {phrase} " in f" {text} "


# Additional query cues must not silently change page-profile scoring.
_QUERY = {
    "informational": "explained|troubleshooting|faq|documentation|niyam|matlab|क्यों|गाइड|pourquoi|wie funktioniert|warum|anleitung|explicación",
    "commercial": "versus|top rated|costs|rates|worth buying|worth it|pros and cons|kosten|preis|vergleich|bewertung|avis|tarifs|दाम",
    "transactional": "schedule|enroll|add to cart|start trial|quote|checkout|kaufen|bestellen|buchen|खरीदो|kharido|खेलें|khelo",
    "navigational": "official website|about us|account settings|support center|customer service|anmeldung|kundenportal|se connecter|adresse du|adresse de",
    "local": "opening hours|open today|around me|in der nähe|पास में|mere paas|nazdik",
}


def _pattern(phrases):
    return re.compile(
        r"(?<!\S)(?:"
        + "|".join(re.escape(normalize(p)) for p in phrases.split("|"))
        + r")(?!\S)"
    )


_PATTERNS = {k: _pattern(v + "|" + _QUERY[k]) for k, v in CUES.items()}
_SERVICE = _pattern(
    "doctor|dentist|clinic|hospital|pharmacy|vet|lawyer|plumber|mechanic|electrician|locksmith|barber|salon|restaurant|bakery|garage|hotel|plombier|dentiste|électricien|boulangerie|fontanero|dentista|arzt|zahnarzt"
)
_ACCOUNT = _pattern(
    "my|customer|client|member|employee|student|patient|merchant|vendor|admin|user|account"
)
_ENROLL = _pattern("signups|event|class|training|course|conference|workshop|webinar")
_TIME = _pattern("late night|24 hour|24 hours|emergency|weekend|overnight|after hours")
_NEGATED = re.compile(
    r"(?<!\S)(?:not|never|no|without|avoid|don t|do not|sin|sans|nicht) (?:looking to |want to |to )?(?:\S+)(?: (?:up|in))?(?!\S)"
)
_RESEARCH = re.compile(
    r"^(?:which|what (?!is |are )\w+ should|should i|should we|is it worth|is .+ worth|do i need|welche|cuál|quel)\b"
)
_LEARN = re.compile(
    r"^(?:how|why|when|what is|what are|can i|can we|where to|is there|कैसे|kaise|cómo|pourquoi|wie|warum|كيفية)\b"
)
_AFTER = _pattern(
    "return|refund|exchange|defective|broken|cancel|cancelled|canceled|failed|expired|warranty|repair|track|dispute|cancelar|devolver"
)
_JOINT = _pattern("and|then|also|et|y|und|और")
_LESSON = _pattern(
    "tutorial|guide|instructions|definition|meaning|explained|troubleshooting|anleitung|guía"
)
_ACTION = _pattern("play|convert|calculate|watch|stream|apply")
_URGENT = _pattern("now|immediately|today|asap|right away")
_QUESTION_ONLY = _pattern(
    "how|how to|why|what|what is|when|where|which|cómo|por qué|qué|pourquoi|comment|wie|warum|कैसे|क्या|كيف|كيفية"
)
_AMBIGUOUS = _pattern(
    "book|support|order|contact|quote|review|trial|download|price|hours|portal|dashboard|schedule"
)


@dataclass(frozen=True)
class Interpretation:
    primary: Literal[
        "informational",
        "navigational",
        "commercial",
        "transactional",
        "local",
        "mixed",
        "unknown",
    ]
    secondary: tuple[str, ...]
    evidence: tuple[tuple[str, str], ...]
    modifiers: tuple[str, ...]
    confidence: Literal["insufficient", "low", "medium"]
    rationale: str
    abstention: str | None = None


def interpret(query: str, brands=()) -> Interpretation:
    text = normalize(query)
    modifiers = []
    cues = {}

    def result(label, reason):
        secondary = tuple(
            k
            for k in cues
            if k != label and not (k == "transactional" and label == "informational")
        )
        confidence = (
            "insufficient"
            if label == "unknown"
            else "low"
            if label == "mixed" or modifiers or secondary
            else "medium"
        )
        return Interpretation(
            label,
            secondary,
            tuple(cues.items()),
            tuple(modifiers),
            confidence,
            reason,
            reason if label == "unknown" else None,
        )

    brand = next((normalize(b) for b in brands if contains(text, normalize(b))), None)
    if brand:
        modifiers.append("brand")
        if brand == text:
            cues["navigational"] = brand
            return result("navigational", "exact supplied entity")
    if _QUESTION_ONLY.fullmatch(text):
        return result("unknown", "missing question subject")
    if _AMBIGUOUS.fullmatch(text):
        return result("unknown", "ambiguous standalone term")

    # Ignore negated actions, retaining independent tasks elsewhere in the query.
    active = _NEGATED.sub(" ", text)
    if active != text:
        modifiers.append("negation")
        active = " ".join(active.split())
    if "negation" in modifiers and _AMBIGUOUS.fullmatch(active):
        return result("unknown", "ambiguous remaining term")
    for label, pattern in _PATTERNS.items():
        match = pattern.search(active)
        if match:
            cues[label] = match[0]

    # Destination nouns and event nouns also occur in product descriptions.
    if contains(active, "dashboard") and (brand or _ACCOUNT.search(active)):
        cues["navigational"] = "dashboard"
    if contains(active, "registration") and _ENROLL.search(active):
        cues["transactional"] = "registration"
    service = _SERVICE.search(active)
    if service and "local" not in cues:
        tail = active[service.end() :].strip()
        area = re.fullmatch(r"(?:in|at|near|around|à|en|de) (?:\w+ ){0,2}\w+", tail)
        if area or (tail and _TIME.search(active) and not _LESSON.search(active)):
            cues["local"] = service[0] + " " + tail
    if "local" in cues:
        modifiers.append("location")
    if _AFTER.search(active):
        modifiers.append("aftercare")
    if _LEARN.search(active):
        cues.setdefault("informational", active.split()[0])
    if contains(active, "online") or contains(active, "ऑनलाइन"):
        action = _ACTION.search(active)
        if action and "informational" not in cues:
            cues.setdefault("transactional", action[0] + " + online")
    if active.startswith(("get ", "send ", "deliver ", "dispatch ")) and _URGENT.search(
        active
    ):
        cues.setdefault("transactional", active.split()[0] + " + urgency")
    # An existing purchase can be the object of a support request.
    if (
        "aftercare" in modifiers
        and "transactional" in cues
        and not _JOINT.search(active)
        and active.startswith(
            ("return ", "track ", "cancel ", "exchange ", "refund ", "dispute ")
        )
    ):
        cues["informational"] = active.split()[0]
        return result("informational", "post-purchase service task")
    if (
        _RESEARCH.search(active)
        and not _JOINT.search(active)
        and ("transactional" in cues or "commercial" in cues)
    ):
        cues.setdefault("commercial", active.split()[0])
        modifiers.append("consideration")
        return result("commercial", "choice or purchase evaluation")
    if (
        "informational" in cues
        and not _JOINT.search(active)
        and (_LESSON.search(active) or _LEARN.search(active))
        and "commercial" not in cues
        and not ("local" in cues and "transactional" in cues)
    ):
        return result("informational", "instruction or explanation frames the action")
    if not cues:
        return result(
            "unknown",
            "negated objective" if "negation" in modifiers else "no task evidence",
        )
    if len(cues) > 1:
        return result("mixed", "competing task signals")
    return result(next(iter(cues)), "single supported objective")
