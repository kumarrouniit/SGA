from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from sga.errors import ClaudeBudgetExceededError
from sga.llm.budget import AuditBudget, BudgetCoordinator


def test_unreported_attempt_is_charged_at_its_reserved_maximum() -> None:
    coordinator = BudgetCoordinator(0.50)
    budget = coordinator.begin_audit()

    budget.reserve(0.30, 0.50).reconcile(None)

    assert budget.spent_usd == pytest.approx(0.30)
    assert budget.remaining_usd == pytest.approx(0.20)
    with pytest.raises(ClaudeBudgetExceededError):
        budget.reserve(0.21, 0.50)

    budget.close()


def test_concurrent_audits_cannot_reserve_the_same_shared_budget() -> None:
    coordinator = BudgetCoordinator(0.50)
    audits = [coordinator.begin_audit(), coordinator.begin_audit()]
    start = Barrier(2)

    def try_reserve(audit: AuditBudget) -> bool:
        start.wait()
        try:
            audit.reserve(0.40, 0.50)
        except ClaudeBudgetExceededError:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(try_reserve, audits))

    assert sorted(results) == [False, True]
    for audit in audits:
        audit.close()


def test_reconciled_actual_cost_releases_the_unused_reservation() -> None:
    coordinator = BudgetCoordinator(0.50)
    first, second = coordinator.begin_audit(), coordinator.begin_audit()
    reservation = first.reserve(0.40, 0.50)

    reservation.reconcile(0.10)
    next_reservation = second.reserve(0.40, 0.50)

    assert first.spent_usd == pytest.approx(0.10)
    next_reservation.reconcile(0.20)
    first.close()
    second.close()
