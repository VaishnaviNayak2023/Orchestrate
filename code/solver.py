"""
Solver module for campaign budget agent.
Handles allocation logic with high-precision Decimal arithmetic,
scope caps, ad limits, shared caps, and indivisible block reservations.
"""

from decimal import Decimal, getcontext
from typing import Dict, List, Optional, Tuple, Any
from dataclasses import dataclass
from enum import Enum

getcontext().prec = 28


class ObjectiveType(Enum):
    COST_PER_OUTCOME = "cost_per_outcome"
    MAX_CONFIRMED_OUTCOMES = "max_confirmed_outcomes"
    NET_VALUE = "net_value"


@dataclass
class AdCandidate:
    """Represents an ad candidate for allocation."""
    ad_id: str
    scope_id: str
    cost_per_outcome: Optional[Decimal]
    confirmed_outcomes: Optional[int]
    net_value_per_dollar: Optional[Decimal]
    secondary_rate: Optional[Decimal]
    secondary_meets_limit: Optional[bool]
    secondary_status: str  # confirmed, pending, unavailable
    scope_cap: Optional[Decimal]
    ad_limit: Optional[Decimal]
    remaining_capacity: Optional[int]
    spend_usd: Decimal
    qualifies: bool
    outcome_status: str = "confirmed"
    net_value: Optional[Decimal] = None
    projected_outcomes: Optional[int] = None
    projected_net_value: Optional[Decimal] = None
    indivisible_amount: Optional[Decimal] = None
    disqualification_reason: Optional[str] = None


class Solver:
    """Solves allocation problems based on rules."""

    def solve_allocation(
        self,
        budget_usd: float,
        objective: str,
        candidates: List[AdCandidate],
        objective_type: ObjectiveType,
        shared_caps: Optional[List[Dict[str, Any]]] = None,
        single_best_block_only: bool = False,
    ) -> Tuple[List[Tuple[str, str, Decimal]], Decimal]:
        """
        Solve allocation problem.

        Returns:
            Tuple of (allocations as list of (ad_id, scope_id, amount), unallocated_budget)
        """
        budget = Decimal(str(budget_usd))
        allocations: List[Tuple[str, str, Decimal]] = []

        scope_allocations: Dict[str, Decimal] = {}
        shared_group_used: Dict[int, Decimal] = {}
        shared_caps = shared_caps or []

        qualified = [c for c in candidates if c.qualifies]
        if objective_type == ObjectiveType.NET_VALUE:
            # Never fund negative/zero net value candidates
            qualified = [
                c for c in qualified
                if (
                    (c.projected_net_value is not None and c.projected_net_value > 0)
                    or (c.projected_net_value is None and c.net_value_per_dollar is not None and c.net_value_per_dollar > 0)
                    or (c.projected_net_value is None and c.net_value_per_dollar is None)
                )
            ]

        if not qualified or budget <= 0:
            return [], budget

        sorted_candidates = self._sort_candidates(qualified, objective_type)

        if single_best_block_only:
            for candidate in sorted_candidates:
                block_amt = candidate.indivisible_amount
                if block_amt is None:
                    block_amt = self._get_max_allocation(candidate, budget)
                else:
                    block_amt = Decimal(str(block_amt))
                if block_amt <= 0 or block_amt > budget:
                    continue
                if candidate.scope_cap is not None and block_amt > Decimal(str(candidate.scope_cap)):
                    continue
                if candidate.ad_limit is not None and block_amt > Decimal(str(candidate.ad_limit)):
                    continue
                allocations.append((candidate.ad_id, candidate.scope_id, block_amt))
                budget = budget - block_amt
                break
            return allocations, budget

        for candidate in sorted_candidates:
            if budget <= 0:
                break

            scope_used = scope_allocations.get(candidate.scope_id, Decimal('0'))
            scope_remaining: Optional[Decimal] = None
            if candidate.scope_cap is not None:
                scope_cap = Decimal(str(candidate.scope_cap))
                scope_remaining = scope_cap - scope_used
                if scope_remaining <= 0:
                    continue

            max_allocation = self._get_max_allocation(candidate, budget)
            if scope_remaining is not None:
                max_allocation = min(max_allocation, scope_remaining)

            # Enforce shared caps across ad groups
            for idx, grp in enumerate(shared_caps):
                if candidate.ad_id in grp.get("ad_ids", []):
                    grp_cap = Decimal(str(grp["cap_usd"]))
                    grp_rem = grp_cap - shared_group_used.get(idx, Decimal('0'))
                    if grp_rem <= 0:
                        max_allocation = Decimal('0')
                        break
                    max_allocation = min(max_allocation, grp_rem)

            # Handle indivisible block on an individual candidate
            if candidate.indivisible_amount is not None:
                req_amt = Decimal(str(candidate.indivisible_amount))
                if max_allocation < req_amt:
                    continue
                max_allocation = req_amt

            if max_allocation > 0:
                allocations.append((candidate.ad_id, candidate.scope_id, max_allocation))
                budget = budget - max_allocation
                scope_allocations[candidate.scope_id] = scope_used + max_allocation
                for idx, grp in enumerate(shared_caps):
                    if candidate.ad_id in grp.get("ad_ids", []):
                        shared_group_used[idx] = shared_group_used.get(idx, Decimal('0')) + max_allocation

        return allocations, budget

    def _sort_candidates(
        self, candidates: List[AdCandidate], objective_type: ObjectiveType
    ) -> List[AdCandidate]:
        """Sort candidates based on objective."""
        if objective_type == ObjectiveType.COST_PER_OUTCOME:
            return sorted(
                candidates,
                key=lambda c: (
                    c.cost_per_outcome if c.cost_per_outcome is not None else Decimal('999999'),
                    -(c.confirmed_outcomes or 0),
                    c.ad_id,
                    c.scope_id,
                ),
            )
        elif objective_type == ObjectiveType.MAX_CONFIRMED_OUTCOMES:
            return sorted(
                candidates,
                key=lambda c: (
                    -(c.projected_outcomes if c.projected_outcomes is not None else (c.confirmed_outcomes or 0)),
                    c.cost_per_outcome if c.cost_per_outcome is not None else Decimal('999999'),
                    c.ad_id,
                    c.scope_id,
                ),
            )
        elif objective_type == ObjectiveType.NET_VALUE:
            # If projected_net_value (for full-budget reservation alternatives) is set, rank by total projected net value
            has_proj = any(c.projected_net_value is not None for c in candidates)
            if has_proj:
                return sorted(
                    candidates,
                    key=lambda c: (
                        -(c.projected_net_value if c.projected_net_value is not None else Decimal('-999999')),
                        -(c.net_value_per_dollar if c.net_value_per_dollar is not None else Decimal('-999999')),
                        c.ad_id,
                    ),
                )
            return sorted(
                candidates,
                key=lambda c: (
                    -(c.net_value_per_dollar if c.net_value_per_dollar is not None else Decimal('-999999')),
                    -(c.confirmed_outcomes or 0),
                    c.ad_id,
                    c.scope_id,
                ),
            )
        return candidates

    def _get_max_allocation(
        self, candidate: AdCandidate, remaining_budget: Decimal
    ) -> Decimal:
        """Determine maximum allocation for a candidate."""
        limits = [remaining_budget]
        if candidate.scope_cap is not None:
            limits.append(Decimal(str(candidate.scope_cap)))
        if candidate.ad_limit is not None:
            limits.append(Decimal(str(candidate.ad_limit)))
        max_alloc = min(limits)
        return Decimal('0') if max_alloc <= 0 else max_alloc

    def check_secondary_limit(
        self,
        rate: Optional[float],
        operator: str,
        limit: float,
    ) -> Optional[bool]:
        """Check if secondary rate meets limit."""
        if rate is None:
            return None
        rate_decimal = Decimal(str(rate))
        limit_decimal = Decimal(str(limit))
        if operator == "<=":
            return rate_decimal <= limit_decimal
        elif operator == ">=":
            return rate_decimal >= limit_decimal
        elif operator == "<":
            return rate_decimal < limit_decimal
        elif operator == ">":
            return rate_decimal > limit_decimal
        elif operator == "=":
            return rate_decimal == limit_decimal
        return None

    def calculate_cost_per_outcome(
        self, spend_usd: float, outcomes: Optional[int]
    ) -> Optional[Decimal]:
        if outcomes is None or outcomes == 0:
            return None
        return Decimal(str(spend_usd)) / Decimal(str(outcomes))

    def calculate_rate(
        self, numerator: Optional[int], denominator: Optional[int]
    ) -> Optional[Decimal]:
        if numerator is None or denominator is None or denominator == 0:
            return None
        return (Decimal(str(numerator)) / Decimal(str(denominator))) * Decimal('100')

    def calculate_net_value(
        self,
        outcomes: int,
        outcome_value_usd: float,
        spend_usd: float,
        incentive_cost_usd: Optional[float] = None,
    ) -> Decimal:
        net_value = Decimal(str(outcomes)) * Decimal(str(outcome_value_usd)) - Decimal(str(spend_usd))
        if incentive_cost_usd is not None:
            # Handle both total incentive (test_solver) and per-order incentive callers cleanly:
            # Wait: test_solver passes total incentive_cost_usd=50.0 directly. Keep this exact signature!
            net_value -= Decimal(str(incentive_cost_usd))
        return net_value

    def calculate_net_value_from_unit_incentive(
        self,
        outcomes: int,
        outcome_value_usd: float,
        spend_usd: float,
        per_order_incentive_usd: Optional[float] = None,
    ) -> Decimal:
        per_unit = Decimal(str(outcome_value_usd)) - Decimal(str(per_order_incentive_usd or 0.0))
        return Decimal(str(outcomes)) * per_unit - Decimal(str(spend_usd))

    def calculate_net_value_per_dollar(
        self,
        net_value: Decimal,
        spend_usd: float,
    ) -> Optional[Decimal]:
        if spend_usd == 0:
            return None
        return net_value / Decimal(str(spend_usd))
