from __future__ import annotations

from dataclasses import dataclass, field
from math import isfinite
from threading import RLock

from sga.errors import ClaudeBudgetExceededError


class BudgetCoordinator:
    """Coordinates per-audit limits and a shared cap for overlapping audits."""

    def __init__(
        self,
        audit_limit_usd: float,
        request_limit_usd: float | None = None,
    ) -> None:
        if not isfinite(audit_limit_usd) or audit_limit_usd <= 0:
            raise ValueError("The Claude audit budget must be finite and positive")
        if request_limit_usd is None:
            request_limit_usd = audit_limit_usd
        if not isfinite(request_limit_usd) or request_limit_usd <= 0:
            raise ValueError("The Claude request budget must be finite and positive")
        self.limit_usd = audit_limit_usd
        self.request_limit_usd = request_limit_usd
        self._lock = RLock()
        self._active_audits = 0
        self._spent_usd = 0.0
        self._reserved_usd = 0.0

    def begin_audit(self) -> AuditBudget:
        with self._lock:
            if self._active_audits == 0:
                self._spent_usd = 0.0
                self._reserved_usd = 0.0
            self._active_audits += 1
        return AuditBudget(self)

    def _reserve(
        self,
        audit: AuditBudget,
        maximum_cost_usd: float,
        request_limit_usd: float,
    ) -> BudgetReservation:
        if (
            not isfinite(maximum_cost_usd)
            or maximum_cost_usd < 0
            or not isfinite(request_limit_usd)
            or request_limit_usd <= 0
        ):
            raise ClaudeBudgetExceededError("Invalid Claude budget reservation")
        with self._lock:
            if audit._closed:
                raise ClaudeBudgetExceededError("Claude audit budget is closed")
            local_limit = min(audit.limit_usd, request_limit_usd)
            if audit._spent_usd + audit._reserved_usd + maximum_cost_usd > local_limit:
                raise ClaudeBudgetExceededError(
                    "Conservative Claude reservation exceeds the remaining request or audit budget"
                )
            if self._spent_usd + self._reserved_usd + maximum_cost_usd > self.limit_usd:
                raise ClaudeBudgetExceededError(
                    "Concurrent Claude reservations exceed the shared audit budget"
                )
            audit._reserved_usd += maximum_cost_usd
            self._reserved_usd += maximum_cost_usd
            reservation = BudgetReservation(self, audit, maximum_cost_usd)
            audit._reservations.add(reservation)
            return reservation

    def _reconcile(
        self,
        reservation: BudgetReservation,
        actual_cost_usd: float | None,
    ) -> None:
        if actual_cost_usd is not None and (
            not isfinite(actual_cost_usd) or actual_cost_usd < 0
        ):
            raise ClaudeBudgetExceededError("Invalid actual Claude usage cost")
        with self._lock:
            if reservation._settled:
                return
            audit = reservation._audit
            reserved = reservation.maximum_cost_usd
            charged = reserved if actual_cost_usd is None else actual_cost_usd
            audit._reserved_usd -= reserved
            self._reserved_usd -= reserved
            audit._spent_usd += charged
            self._spent_usd += charged
            reservation._settled = True
            audit._reservations.discard(reservation)


@dataclass(slots=True, eq=False)
class AuditBudget:
    coordinator: BudgetCoordinator
    limit_usd: float = field(init=False)
    _spent_usd: float = 0.0
    _reserved_usd: float = 0.0
    _reservations: set[BudgetReservation] = field(default_factory=set)
    _closed: bool = False

    def __post_init__(self) -> None:
        self.limit_usd = min(
            self.coordinator.limit_usd,
            self.coordinator.request_limit_usd,
        )

    @property
    def remaining_usd(self) -> float:
        with self.coordinator._lock:
            local_remaining = (
                self.limit_usd - self._spent_usd - self._reserved_usd
            )
            shared_remaining = (
                self.coordinator.limit_usd
                - self.coordinator._spent_usd
                - self.coordinator._reserved_usd
            )
            return max(0.0, min(local_remaining, shared_remaining))

    @property
    def spent_usd(self) -> float:
        with self.coordinator._lock:
            return self._spent_usd

    def reserve(
        self,
        maximum_cost_usd: float,
        request_limit_usd: float,
    ) -> BudgetReservation:
        return self.coordinator._reserve(self, maximum_cost_usd, request_limit_usd)

    def close(self) -> None:
        with self.coordinator._lock:
            if self._closed:
                return
            for reservation in tuple(self._reservations):
                self.coordinator._reconcile(reservation, None)
            self._closed = True
            self.coordinator._active_audits -= 1
            if self.coordinator._active_audits == 0:
                self.coordinator._spent_usd = 0.0
                self.coordinator._reserved_usd = 0.0


@dataclass(slots=True, eq=False)
class BudgetReservation:
    coordinator: BudgetCoordinator
    _audit: AuditBudget
    maximum_cost_usd: float
    _settled: bool = False

    def reconcile(self, actual_cost_usd: float | None) -> None:
        self.coordinator._reconcile(self, actual_cost_usd)
