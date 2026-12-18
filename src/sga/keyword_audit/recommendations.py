"""Evidence boundaries for the keyword decision register. No live verification."""

from sga.technical_audit.indexability import _canonical_declarations


def canonical_state(page, failed=()):
    declarations = _canonical_declarations(page)
    targets = {row["resolved_target"] for row in declarations}
    if (
        not page.indexability_declarations_complete
        or page.canonical_link_headers is None
    ):
        return "incomplete"
    if None in targets:
        return "invalid"
    if len(targets) > 1:
        return "conflict"
    if not targets:
        return "missing"
    if targets.intersection(failed):
        return "broken"
    if all(row["source"].startswith("Legacy") for row in declarations):
        return "incomplete"
    return "self" if targets == {str(page.final_url)} else "cross-page"


BOUNDARIES = {
    "restriction": (
        "The offer explicitly limits eligibility or service coverage.",
        "Confirm the intended boundary with the owner. Preserve existing access controls and exclusions.",
        "Compare the cited terms with the approved eligibility policy.",
        "The stated restriction matches the approved policy.",
    ),
    "availability": (
        "The requested offer is unavailable in the captured copy.",
        "Ask operations to verify availability and the accuracy of the public notice. Do not change inventory.",
        "Compare the dated notice with the current offer or appointment calendar.",
        "The notice accurately describes current availability.",
    ),
    "content defect": (
        "The same named offer has contradictory stock statements.",
        "Have the owner reconcile the cited statements with the authoritative offer before drafting a correction.",
        "Check the exact variant, time period and rendered copy together.",
        "Different variants or periods explain the apparent conflict.",
    ),
    "review": (
        "The observed evidence needs clarification.",
        "Confirm the intended page behavior with the owner before proposing changes.",
        "Check the cited observation against the intended behavior.",
        "The observation is intentional and accurately communicated.",
    ),
}


def apply_boundary(action, kind):
    reason, step, verify, stop = BOUNDARIES[kind]
    action.update(
        reason=reason,
        instructions=step,
        solution=step,
        verification=verify,
        benefit="Clarify whether the public offer accurately represents the approved policy.",
        exception=stop,
        dependencies="Owner confirmation of offer, policy and timing",
        measurement="Record the policy decision and compare dated page captures.",
        owner="Business owner",
        confidence="limited",
    )


def document(action, kind, business):
    """Attach the internal category without replacing the public projection."""
    observed = action["observed"]
    refs = [action["ref"]]
    if isinstance(observed, dict):
        refs.extend(p["ref"] for p in observed.get("passages", []) if p.get("ref"))
        if isinstance(observed.get("cta"), dict) and observed["cta"].get("ref"):
            refs.append(observed["cta"]["ref"])
        refs.extend(observed.get("support_refs", []))
    confirmed = kind in {"technical defect", "content defect"}
    return {
        "kind": kind,
        "confirmed": confirmed,
        "references": list(dict.fromkeys(refs)),
        "owner_context": business or None,
        "observation": "captured evidence",
        "assessment": "direct finding" if confirmed else "analytical inference",
        "mechanism": "hypothesis",
        "outcome": "not verified",
        "uncertainty": "Heuristic evidence strength only. No causal effect established.",
        "no_intervention": BOUNDARIES[kind][3]
        if kind in BOUNDARIES and action["issue"] == "mismatch"
        else "Withhold changes if the finding is not reproducible or owner policy explains it. Check "
        + action["exception"],
    }
