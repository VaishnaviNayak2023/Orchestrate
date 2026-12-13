"""
Gates module for campaign budget agent.
Validates plans and performs deterministic repair before emitting conservative fallback.
"""

from typing import Dict, List, Optional, Any, Tuple
from enum import Enum


class GateResult(Enum):
    """Result of gate validation."""
    PASS = "pass"
    FAIL = "fail"
    REPAIRABLE = "repairable"


class Gate:
    """A validation gate."""

    def __init__(self, name: str, description: str):
        self.name = name
        self.description = description

    def validate(self, plan: Dict[str, Any], context: Dict[str, Any]) -> Tuple[GateResult, Optional[str]]:
        raise NotImplementedError


class BudgetReconciliationGate(Gate):
    """Validates that allocated + unallocated = budget."""

    def __init__(self):
        super().__init__("budget_reconciliation", "Allocated + unallocated must equal budget")

    def validate(self, plan: Dict[str, Any], context: Dict[str, Any]) -> Tuple[GateResult, Optional[str]]:
        budget = float(context.get("budget_usd", 0))
        allocations = plan.get("allocations_json", [])
        unallocated = float(plan.get("unallocated_budget_usd", 0))
        allocated = sum(float(a.get("allocation_usd", 0)) for a in allocations)
        total = allocated + unallocated
        if abs(total - budget) > 0.01:
            return GateResult.FAIL, f"Budget reconciliation failed: ${allocated} + ${unallocated} != ${budget}"
        if any(float(a.get("allocation_usd", 0)) < 0 for a in allocations) or unallocated < -0.01:
            return GateResult.FAIL, "Negative allocation or unallocated budget detected"
        return GateResult.PASS, None


class SecondaryLimitGate(Gate):
    """Validates that all FUNDED ads meet the secondary limit."""

    def __init__(self):
        super().__init__("secondary_limit", "All funded ads must meet secondary limit")

    def validate(self, plan: Dict[str, Any], context: Dict[str, Any]) -> Tuple[GateResult, Optional[str]]:
        allocations = plan.get("allocations_json", [])
        funded_pairs = {
            (a.get("ad_variant_id"), a.get("scope", {}).get("scope_id"))
            for a in allocations
            if float(a.get("allocation_usd", 0)) > 0
        }
        if not funded_pairs:
            return GateResult.PASS, None

        metrics = plan.get("decision_metrics_json", [])
        metric_map = {
            (m.get("ad_variant_id"), m.get("scope", {}).get("scope_id")): m
            for m in metrics
        }
        for pair in funded_pairs:
            m = metric_map.get(pair)
            if m and m.get("secondary"):
                meets = m["secondary"].get("meets_limit")
                if meets is not True:
                    return GateResult.FAIL, f"Funded {pair} has meets_limit={meets}"
        return GateResult.PASS, None


class EligibilityGate(Gate):
    """Validates that all allocated ads are in eligible scopes and not blocked."""

    def __init__(self):
        super().__init__("eligibility", "All allocated ads must be in eligible scopes")

    def validate(self, plan: Dict[str, Any], context: Dict[str, Any]) -> Tuple[GateResult, Optional[str]]:
        eligible_scope_ids = context.get("eligible_scope_ids", set())
        disqualified_pairs = context.get("disqualified_pairs", set())
        for allocation in plan.get("allocations_json", []):
            scope_id = allocation.get("scope", {}).get("scope_id")
            ad_id = allocation.get("ad_variant_id")
            if scope_id not in eligible_scope_ids:
                return GateResult.FAIL, f"Scope {scope_id} is not eligible"
            if (ad_id, scope_id) in disqualified_pairs:
                return GateResult.FAIL, f"Pair ({ad_id}, {scope_id}) is disqualified"
        return GateResult.PASS, None


class CapGate(Gate):
    """Validates scope caps, (scope_id, ad_id) ad limits, and shared caps."""

    def __init__(self):
        super().__init__("caps", "Allocations must respect scope caps, ad limits, and shared caps")

    def validate(self, plan: Dict[str, Any], context: Dict[str, Any]) -> Tuple[GateResult, Optional[str]]:
        scope_caps = context.get("scope_caps", {})
        ad_limits = context.get("ad_limits", {})  # keyed by (scope_id, ad_id) or ad_id
        shared_caps = context.get("shared_caps", [])
        allocations = plan.get("allocations_json", [])

        scope_allocations: Dict[str, float] = {}
        pair_allocations: Dict[Tuple[str, str], float] = {}
        ad_allocations: Dict[str, float] = {}

        for allocation in allocations:
            scope_id = allocation.get("scope", {}).get("scope_id")
            ad_id = allocation.get("ad_variant_id")
            amount = float(allocation.get("allocation_usd", 0))
            scope_allocations[scope_id] = scope_allocations.get(scope_id, 0.0) + amount
            pair_allocations[(scope_id, ad_id)] = pair_allocations.get((scope_id, ad_id), 0.0) + amount
            ad_allocations[ad_id] = ad_allocations.get(ad_id, 0.0) + amount

        for scope_id, allocated in scope_allocations.items():
            cap = scope_caps.get(scope_id)
            if cap is not None and allocated > float(cap) + 0.01:
                return GateResult.FAIL, f"Scope {scope_id} allocation ${allocated} exceeds cap ${cap}"

        for (scope_id, ad_id), allocated in pair_allocations.items():
            limit = ad_limits.get((scope_id, ad_id))
            if limit is None:
                limit = ad_limits.get(ad_id)
            if limit is not None and allocated > float(limit) + 0.01:
                return GateResult.FAIL, f"Ad {ad_id} in {scope_id} allocation ${allocated} exceeds limit ${limit}"

        for grp in shared_caps:
            grp_ads = set(grp.get("ad_ids", []))
            grp_cap = float(grp["cap_usd"])
            grp_total = sum(ad_allocations.get(aid, 0.0) for aid in grp_ads)
            if grp_total > grp_cap + 0.01:
                return GateResult.FAIL, f"Shared cap {sorted(grp_ads)} allocation ${grp_total} exceeds cap ${grp_cap}"

        return GateResult.PASS, None


class SchemaGate(Gate):
    """Validates that the plan has the correct schema."""

    def __init__(self):
        super().__init__("schema", "Plan must have correct schema")

    def validate(self, plan: Dict[str, Any], context: Dict[str, Any]) -> Tuple[GateResult, Optional[str]]:
        required_fields = [
            "case_id",
            "allocations_json",
            "unallocated_budget_usd",
            "decision_metrics_json",
            "creative_recommendations_json",
            "comparisons_json",
            "evidence_refs_json",
            "rationale",
        ]
        for field in required_fields:
            if field not in plan:
                return GateResult.FAIL, f"Missing required field: {field}"
        return GateResult.PASS, None


class Gates:
    """Manages all validation gates, deterministic repair, and conservative fallback."""

    def __init__(self):
        self.gates = [
            SchemaGate(),
            BudgetReconciliationGate(),
            EligibilityGate(),
            CapGate(),
            SecondaryLimitGate(),
        ]

    def validate(
        self,
        plan: Dict[str, Any],
        context: Dict[str, Any],
        allow_repair: bool = True,
    ) -> Tuple[GateResult, List[str]]:
        errors = []
        for gate in self.gates:
            result, error = gate.validate(plan, context)
            if result == GateResult.FAIL:
                errors.append(f"{gate.name}: {error}")

        if errors:
            return (GateResult.REPAIRABLE if allow_repair else GateResult.FAIL), errors
        return GateResult.PASS, []

    def repair(self, plan: Dict[str, Any], context: Dict[str, Any]) -> Dict[str, Any]:
        """Attempt deterministic repair of allocations and budget reconciliation."""
        budget = float(context.get("budget_usd", 0))
        eligible_scopes = context.get("eligible_scope_ids", set())
        disqualified_pairs = context.get("disqualified_pairs", set())
        scope_caps = context.get("scope_caps", {})
        ad_limits = context.get("ad_limits", {})
        metric_map = {
            (m.get("ad_variant_id"), m.get("scope", {}).get("scope_id")): m
            for m in plan.get("decision_metrics_json", [])
        }

        repaired_allocs = []
        remaining_budget = budget
        scope_used: Dict[str, float] = {}

        for alloc in plan.get("allocations_json", []):
            ad_id = alloc.get("ad_variant_id")
            scope_id = alloc.get("scope", {}).get("scope_id")
            amt = float(alloc.get("allocation_usd", 0))

            if scope_id not in eligible_scopes or (ad_id, scope_id) in disqualified_pairs:
                continue
            m = metric_map.get((ad_id, scope_id))
            if m and m.get("secondary") and m["secondary"].get("meets_limit") is not True:
                continue

            cap = scope_caps.get(scope_id)
            if cap is not None:
                rem_scope = max(0.0, float(cap) - scope_used.get(scope_id, 0.0))
                amt = min(amt, rem_scope)

            lim = ad_limits.get((scope_id, ad_id))
            if lim is None:
                lim = ad_limits.get(ad_id)
            if lim is not None:
                amt = min(amt, float(lim))

            amt = min(amt, remaining_budget)
            if amt > 0:
                repaired_allocs.append({
                    "ad_variant_id": ad_id,
                    "scope": {"scope_id": scope_id},
                    "allocation_usd": round(amt, 2),
                })
                remaining_budget = round(remaining_budget - amt, 2)
                scope_used[scope_id] = scope_used.get(scope_id, 0.0) + amt

        repaired = dict(plan)
        repaired["allocations_json"] = repaired_allocs
        repaired["unallocated_budget_usd"] = round(max(0.0, remaining_budget), 2)
        return repaired

    def create_conservative_fallback(
        self,
        case_id: str,
        budget_usd: float,
        context: Dict[str, Any],
    ) -> Dict[str, Any]:
        return {
            "case_id": case_id,
            "allocations_json": [],
            "unallocated_budget_usd": budget_usd,
            "decision_metrics_json": context.get("decision_metrics_json", []),
            "creative_recommendations_json": [],
            "comparisons_json": context.get("comparisons_json", []),
            "evidence_refs_json": context.get("evidence_refs_json", []),
            "rationale": "Validation failed - conservative fallback with no allocations.",
        }
