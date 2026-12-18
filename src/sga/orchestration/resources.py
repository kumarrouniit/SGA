"""Pure accounting over immutable records. Caller holds the workflow lock."""

from .contracts import ResourceBudget, Usage
from .control_models import Reservation

FIELDS = tuple(k for k in Usage.model_fields if k != "currency")


def balances(budget: ResourceBudget, rows: tuple[Reservation, ...], provider=None):
    limits = budget.limit
    if provider:
        specific = next(
            (p.limit for p in budget.provider_limits if p.id == provider), None
        )
        if specific:
            limits = Usage(
                **{k: min(getattr(limits, k), getattr(specific, k)) for k in FIELDS}
            )
    result = {}
    for k in FIELDS:
        reserved, consumed, unknown = [
            getattr(x, k) for x in (budget.reserved, budget.consumed, budget.unresolved)
        ]
        released = 0
        for row in rows:
            if provider and row.operation.provider != provider:
                continue
            amount = getattr(row.operation.ceiling, k)
            if row.state in ("reserved", "possible_dispatch"):
                reserved += amount
            elif row.state == "unresolved":
                unknown += amount
            else:
                used = getattr(row.actual, k) if row.actual and k != "concurrent" else 0
                consumed += used
                released += max(0, amount - used)
        # Python integers retain aggregate overruns without wrapping.
        result[k] = {
            "limit": getattr(limits, k),
            "reserved": reserved,
            "consumed": consumed,
            "unresolved": unknown,
            "released": released,
            "remaining": getattr(limits, k) - reserved - consumed - unknown,
        }
    return result


def fits(budget, rows, op):
    return all(
        getattr(op.ceiling, k) <= v["remaining"]
        for provider in (None, op.provider)
        for k, v in balances(budget, rows, provider).items()
    )
