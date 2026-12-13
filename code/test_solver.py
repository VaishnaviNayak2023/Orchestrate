"""
Test script to verify solver logic.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from solver import Solver, AdCandidate, ObjectiveType
from decimal import Decimal


def test_cost_per_outcome_allocation():
    """Test allocation by cost per outcome."""
    print("Testing cost per outcome allocation...")

    solver = Solver()

    candidates = [
        AdCandidate(
            ad_id="ad_1",
            scope_id="scope_1",
            cost_per_outcome=Decimal('5.0'),
            confirmed_outcomes=10,
            net_value_per_dollar=None,
            secondary_rate=Decimal('5.0'),
            secondary_meets_limit=True,
            secondary_status="confirmed",
            scope_cap=Decimal('100'),
            ad_limit=None,
            remaining_capacity=None,
            spend_usd=Decimal('50'),
            qualifies=True,
        ),
        AdCandidate(
            ad_id="ad_2",
            scope_id="scope_2",
            cost_per_outcome=Decimal('3.0'),
            confirmed_outcomes=15,
            net_value_per_dollar=None,
            secondary_rate=Decimal('7.0'),
            secondary_meets_limit=True,
            secondary_status="confirmed",
            scope_cap=Decimal('100'),
            ad_limit=None,
            remaining_capacity=None,
            spend_usd=Decimal('45'),
            qualifies=True,
        ),
        AdCandidate(
            ad_id="ad_3",
            scope_id="scope_3",
            cost_per_outcome=Decimal('10.0'),
            confirmed_outcomes=5,
            net_value_per_dollar=None,
            secondary_rate=Decimal('4.0'),
            secondary_meets_limit=True,
            secondary_status="confirmed",
            scope_cap=Decimal('100'),
            ad_limit=None,
            remaining_capacity=None,
            spend_usd=Decimal('50'),
            qualifies=True,
        ),
    ]

    budget = 300.0
    allocations, unallocated = solver.solve_allocation(
        budget, "cost_per_outcome", candidates, ObjectiveType.COST_PER_OUTCOME
    )

    print(f"  Budget: ${budget}")
    print(f"  Allocations: {len(allocations)}")
    for ad_id, scope_id, amount in allocations:
        print(f"    {ad_id} @ {scope_id}: ${amount}")
    print(f"  Unallocated: ${unallocated}")

    # Should allocate to cheapest first (ad_2 at $3, then ad_1 at $5, then ad_3 at $10)
    assert len(allocations) == 3, f"Expected 3 allocations, got {len(allocations)}"
    assert allocations[0][0] == "ad_2", "Should allocate to ad_2 first (cheapest)"
    assert allocations[1][0] == "ad_1", "Should allocate to ad_1 second"
    assert allocations[2][0] == "ad_3", "Should allocate to ad_3 third"

    print("  Cost per outcome allocation test passed!")


def test_max_outcomes_allocation():
    """Test allocation by max confirmed outcomes."""
    print("\nTesting max outcomes allocation...")

    solver = Solver()

    candidates = [
        AdCandidate(
            ad_id="ad_1",
            scope_id="scope_1",
            cost_per_outcome=Decimal('5.0'),
            confirmed_outcomes=10,
            net_value_per_dollar=None,
            secondary_rate=Decimal('5.0'),
            secondary_meets_limit=True,
            secondary_status="confirmed",
            scope_cap=Decimal('100'),
            ad_limit=None,
            remaining_capacity=None,
            spend_usd=Decimal('50'),
            qualifies=True,
        ),
        AdCandidate(
            ad_id="ad_2",
            scope_id="scope_2",
            cost_per_outcome=Decimal('3.0'),
            confirmed_outcomes=20,
            net_value_per_dollar=None,
            secondary_rate=Decimal('7.0'),
            secondary_meets_limit=True,
            secondary_status="confirmed",
            scope_cap=Decimal('100'),
            ad_limit=None,
            remaining_capacity=None,
            spend_usd=Decimal('60'),
            qualifies=True,
        ),
    ]

    budget = 150.0
    allocations, unallocated = solver.solve_allocation(
        budget, "max_confirmed_outcomes", candidates, ObjectiveType.MAX_CONFIRMED_OUTCOMES
    )

    print(f"  Budget: ${budget}")
    print(f"  Allocations: {len(allocations)}")
    for ad_id, scope_id, amount in allocations:
        print(f"    {ad_id} @ {scope_id}: ${amount}")
    print(f"  Unallocated: ${unallocated}")

    # Should allocate to most outcomes first (ad_2 with 20)
    assert allocations[0][0] == "ad_2", "Should allocate to ad_2 first (most outcomes)"

    print("  Max outcomes allocation test passed!")


def test_secondary_limit_filtering():
    """Test that candidates not meeting secondary limit are filtered."""
    print("\nTesting secondary limit filtering...")

    solver = Solver()

    candidates = [
        AdCandidate(
            ad_id="ad_1",
            scope_id="scope_1",
            cost_per_outcome=Decimal('5.0'),
            confirmed_outcomes=10,
            net_value_per_dollar=None,
            secondary_rate=Decimal('5.0'),
            secondary_meets_limit=True,
            secondary_status="confirmed",
            scope_cap=Decimal('100'),
            ad_limit=None,
            remaining_capacity=None,
            spend_usd=Decimal('50'),
            qualifies=True,
        ),
        AdCandidate(
            ad_id="ad_2",
            scope_id="scope_2",
            cost_per_outcome=Decimal('3.0'),
            confirmed_outcomes=20,
            net_value_per_dollar=None,
            secondary_rate=Decimal('15.0'),
            secondary_meets_limit=False,
            secondary_status="confirmed",
            scope_cap=Decimal('100'),
            ad_limit=None,
            remaining_capacity=None,
            spend_usd=Decimal('60'),
            qualifies=False,  # Does not qualify due to secondary limit
        ),
    ]

    budget = 150.0
    allocations, unallocated = solver.solve_allocation(
        budget, "cost_per_outcome", candidates, ObjectiveType.COST_PER_OUTCOME
    )

    print(f"  Budget: ${budget}")
    print(f"  Allocations: {len(allocations)}")
    for ad_id, scope_id, amount in allocations:
        print(f"    {ad_id} @ {scope_id}: ${amount}")
    print(f"  Unallocated: ${unallocated}")

    # Should only allocate to ad_1 (ad_2 doesn't qualify)
    assert len(allocations) == 1, f"Expected 1 allocation, got {len(allocations)}"
    assert allocations[0][0] == "ad_1", "Should only allocate to ad_1"

    print("  Secondary limit filtering test passed!")


def test_scope_cap():
    """Test that scope cap limits allocation."""
    print("\nTesting scope cap...")

    solver = Solver()

    candidates = [
        AdCandidate(
            ad_id="ad_1",
            scope_id="scope_1",
            cost_per_outcome=Decimal('5.0'),
            confirmed_outcomes=10,
            net_value_per_dollar=None,
            secondary_rate=Decimal('5.0'),
            secondary_meets_limit=True,
            secondary_status="confirmed",
            scope_cap=Decimal('50'),  # Cap at $50
            ad_limit=None,
            remaining_capacity=None,
            spend_usd=Decimal('50'),
            qualifies=True,
        ),
    ]

    budget = 150.0
    allocations, unallocated = solver.solve_allocation(
        budget, "cost_per_outcome", candidates, ObjectiveType.COST_PER_OUTCOME
    )

    print(f"  Budget: ${budget}")
    print(f"  Allocations: {len(allocations)}")
    for ad_id, scope_id, amount in allocations:
        print(f"    {ad_id} @ {scope_id}: ${amount}")
    print(f"  Unallocated: ${unallocated}")

    # Should allocate only $50 due to scope cap
    assert len(allocations) == 1
    assert allocations[0][2] == Decimal('50'), f"Expected $50 allocation, got ${allocations[0][2]}"
    assert unallocated == Decimal('100'), f"Expected $100 unallocated, got ${unallocated}"

    print("  Scope cap test passed!")


def test_calculations():
    """Test calculation methods."""
    print("\nTesting calculation methods...")

    solver = Solver()

    # Cost per outcome
    cpo = solver.calculate_cost_per_outcome(100.0, 20)
    assert cpo == Decimal('5.0'), f"Expected 5.0, got {cpo}"
    print(f"  Cost per outcome: {cpo}")

    # Rate calculation
    rate = solver.calculate_rate(5, 100)
    assert rate == Decimal('5.0'), f"Expected 5.0, got {rate}"
    print(f"  Rate: {rate}%")

    # Net value
    nv = solver.calculate_net_value(20, 10.0, 100.0)
    assert nv == Decimal('100'), f"Expected 100, got {nv}"
    print(f"  Net value: ${nv}")

    # Net value with incentive
    nv_inc = solver.calculate_net_value(20, 10.0, 100.0, 50.0)
    assert nv_inc == Decimal('50'), f"Expected 50, got {nv_inc}"
    print(f"  Net value with incentive: ${nv_inc}")

    # Net value per dollar
    nvpd = solver.calculate_net_value_per_dollar(Decimal('100'), 100.0)
    assert nvpd == Decimal('1.0'), f"Expected 1.0, got {nvpd}"
    print(f"  Net value per dollar: {nvpd}")

    # Secondary limit check
    meets = solver.check_secondary_limit(5.0, "<=", 10.0)
    assert meets == True, f"Expected True, got {meets}"
    print(f"  Secondary limit check (5 <= 10): {meets}")

    fails = solver.check_secondary_limit(15.0, "<=", 10.0)
    assert fails == False, f"Expected False, got {fails}"
    print(f"  Secondary limit check (15 <= 10): {fails}")

    print("  Calculations test passed!")


if __name__ == "__main__":
    test_cost_per_outcome_allocation()
    test_max_outcomes_allocation()
    test_secondary_limit_filtering()
    test_scope_cap()
    test_calculations()
    print("\nAll solver tests passed!")
