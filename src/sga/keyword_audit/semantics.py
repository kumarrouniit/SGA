"""Conservative single-passage comparison. No embedding or generative requests."""

import re
import unicodedata
from decimal import Decimal

from sga.keyword_audit.strategy import normalize

CONDITION = re.compile(
    r"\b(?:if|unless|only|after|before|when|until|except|minimum|requires?|from|starting|may|could|eligible|limited|trial|excluding|permitted|solo|si)\b|अगर|केवल|शर्त|यदि",
    re.IGNORECASE,
)
NEG = re.compile(
    r"\b(?:not|no|never|unavailable|without|cannot|isn't|doesn't)\b|नहीं|बिना",
    re.IGNORECASE,
)
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
HIGH_RISK = re.compile(
    r"\b(?:revenue|guaranteed?|conversions?|traffic|rankings?|competitors?|authenticated|login|private|payments?|real.money|sales|supports?|transactions?|subscription|logged in)\b",
    re.IGNORECASE,
)
WORDS = {
    "monthly": "month",
    "yearly": "year",
    "annually": "year",
    "delivery": "shipping",
    "dispatch": "dispatch",
    "complimentary": "free",
    "gratis": "free",
    "envío": "shipping",
    "बिना": "without",
    "मुफ्त": "free",
    "निःशुल्क": "free",
    "डिलीवरी": "shipping",
    "costs": "price",
    "cost": "price",
    "pricing": "price",
    "fees": "fee",
    "annum": "year",
    "reservation": "booking",
    "reservations": "booking",
    "bookings": "booking",
    "available": "available",
    "unavailable": "available",
}
CURRENCIES = {
    "₹": " inr ",
    "€": " eur ",
    "£": " gbp ",
    "$": " dollar ",
    "¥": " yen_symbol ",
    "%": " percent ",
}


def canonical(value):
    value = unicodedata.normalize("NFKC", value.casefold())
    for symbol, replacement in CURRENCIES.items():
        value = value.replace(symbol, replacement)
    value = re.sub(r"\bat no (?:extra )?charge\b|\bfree of charge\b", "free", value)
    value = re.sub(r"\bper\s+(month|year)\b", r"\1", value)
    value = re.sub(r"(?<=\D)(?=\d)|(?<=\d)(?=[^\d.,])", " ", value)
    return value


def signature(text):
    value = canonical(text)
    numbers = NUMBER.findall(value)

    def number(s):
        if "," in s:
            return s
        return Decimal(s)

    tokens = normalize(NUMBER.sub(" amount ", value)).split()
    return (
        [
            WORDS.get(t, t)
            for t in tokens
            if t
            not in {
                "is",
                "are",
                "the",
                "a",
                "at",
                "of",
                "for",
                "not",
                "no",
                "never",
                "नहीं",
                "है",
            }
        ],
        list(map(number, numbers)),
        bool(NEG.search(value)),
    )


def passage(text, usable):
    """Compare whole predicates with their qualifiers. Never merge unrelated passages."""
    if HIGH_RISK.search(text):
        return (
            "Insufficient evidence",
            "Requires independent verification beyond public wording",
            None,
        )
    words, nums, negative = signature(text)
    if not words or not any(
        x not in {"amount", "inr", "eur", "gbp", "usd", "dollar", "price", "percent"}
        for x in words
    ):
        return "Insufficient evidence", "No identifiable subject", None
    accepted = []
    rejected = []
    partial = []
    for s, raw in usable:
        if (
            s.get("type") != "public main copy"
            or s.get("incomplete")
            or s.get("role") in {"heading", "question", "cta"}
        ):
            continue
        if s.get("lang_mismatch"):
            continue
        for value in re.split(r"(?<!\d)\.\s+|[!?।]\s+", raw):
            tokens, observed, neg = signature(value)
            if not (set(tokens) & set(words)) - {
                "free",
                "amount",
                "price",
                "month",
                "year",
                "percent",
                "usd",
                "inr",
                "eur",
                "gbp",
            }:
                continue
            if (
                CONDITION.search(value)
                or CONDITION.search(text)
                or re.search(r"[<>+~–]|\d-\d", text + value)
            ):
                if canonical(value).strip(" .") == canonical(text).strip(" ."):
                    accepted.append(s)
                else:
                    partial.append(s)
                continue
            if words == tokens and len(nums) == len(observed):
                if negative == neg and nums == observed:
                    accepted.append(s)
                elif (nums == observed and negative != neg) or (
                    not neg
                    and not negative
                    and len(nums) == 1
                    and not re.search("[,–<>+~]", text + value)
                ):
                    rejected.append(s)
                else:
                    partial.append(s)
            elif (set(tokens) & set(words)) - {
                "amount",
                "free",
                "price",
                "available",
                "month",
                "year",
                "inr",
                "eur",
                "usd",
                "gbp",
                "percent",
            } and len(set(tokens) & set(words)) / len(set(words)) >= 0.5:
                partial.append(s)
    if accepted and rejected:
        return (
            "Insufficient evidence",
            "Conflicting same-subject passages",
            accepted + rejected,
        )
    if rejected:
        return (
            "Contradicted",
            "Matched subject and units with different value or polarity",
            rejected,
        )
    if accepted:
        return (
            "Supported",
            "Equivalent stated wording on this public page only",
            accepted,
        )
    if partial:
        return (
            "Partially supported",
            "Check subject, units, qualifiers or scope",
            partial,
        )
    return "Unsupported", "Unrelated or unverified passage", None


def phrase_match(claim, field):
    """Only wording, never the existence of the advertised feature."""
    from sga.keyword_audit.validation import EQUIV

    if CONDITION.search(field) or NEG.search(field) or NEG.search(claim):
        return False

    def phrase(t):
        return " ".join(EQUIV.get(x, x) for x in normalize(t).split())

    claim = re.sub(
        r"^(?:including |results (?:mix |offer (?:ways to )?)?)",
        "",
        claim,
        flags=re.IGNORECASE,
    )
    tokens = phrase(claim)
    # Common nominalizations. Keep the object intact, never reorder arbitrary subjects.
    parts = normalize(claim).split()
    candidates = {tokens}
    if len(parts) == 2 and parts[1] in {"generation", "registration", "creation"}:
        verb = {
            "generation": "generate",
            "registration": "register",
            "creation": "create",
        }[parts[1]]
        candidates.add(verb + " " + phrase(parts[0]))
    return len(parts) >= 2 and any(f" {x} " in f" {phrase(field)} " for x in candidates)
