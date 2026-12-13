"""
Data models for campaign budget agent output.
Defines Pydantic models for all output fields matching dataset/output_json.md.
"""

import json
from typing import Optional, List, Any, Union
from pydantic import BaseModel, Field


def _clean_number(val: Union[int, float]) -> Union[int, float]:
    """Convert whole-number floats like 15.0 to 15 when clean, else round to 2 decimals."""
    if isinstance(val, int):
        return val
    rounded = round(float(val), 2)
    if rounded == int(rounded):
        return int(rounded)
    return rounded


class ScopeRef(BaseModel):
    scope_id: str


class Allocation(BaseModel):
    ad_variant_id: str
    scope: ScopeRef
    allocation_usd: Union[int, float]


class PrimaryMetric(BaseModel):
    name: str
    value: Optional[float] = None
    unit: str
    status: str  # confirmed, pending, unavailable, partial_window, projected


class SecondaryMetric(BaseModel):
    name: str
    value: Optional[float] = None
    unit: str
    status: str  # confirmed, pending, unavailable, partial_window, projected
    operator: str  # <=, >=, <, >, =
    limit: float
    meets_limit: Optional[bool] = None


class DecisionMetric(BaseModel):
    ad_variant_id: str
    scope: ScopeRef
    primary: PrimaryMetric
    secondary: Optional[SecondaryMetric] = None
    spend_usd: Optional[float] = None
    qualifying_outcomes: Optional[int] = None


class CreativeRecommendation(BaseModel):
    ad_variant_id: Optional[str] = None
    element: str
    proposed_change: str
    reference: Optional[str] = None
    reason: Optional[str] = None
    source_id: Optional[str] = None

    def to_clean_dict(self) -> dict:
        d = {
            "ad_variant_id": self.ad_variant_id,
            "element": self.element,
            "proposed_change": self.proposed_change,
        }
        if self.reference is not None:
            d["reference"] = self.reference
        if self.reason is not None:
            d["reason"] = self.reason
        if self.source_id is not None:
            d["source_id"] = self.source_id
        return d


class Comparison(BaseModel):
    status: str  # analyzed, proposed
    comparison_id: Optional[str] = None
    arms: List[str] = Field(default_factory=list)
    varied: List[str] = Field(default_factory=list)
    held_fixed: List[str] = Field(default_factory=list)
    finding: Optional[str] = None
    decision_rule: Optional[str] = None
    estimated_cost_usd: Optional[float] = None
    available_for_test_usd: Optional[float] = None
    fits_budget: Optional[bool] = None
    fits_deadline: Optional[bool] = None

    def to_clean_dict(self) -> dict:
        d: dict = {
            "status": self.status,
            "comparison_id": self.comparison_id,
            "arms": self.arms,
            "varied": self.varied,
            "held_fixed": self.held_fixed,
        }
        if self.finding is not None:
            d["finding"] = self.finding
        if self.decision_rule is not None:
            d["decision_rule"] = self.decision_rule
        if self.estimated_cost_usd is not None:
            d["estimated_cost_usd"] = _clean_number(self.estimated_cost_usd)
        if self.available_for_test_usd is not None:
            d["available_for_test_usd"] = _clean_number(self.available_for_test_usd)
        if self.fits_budget is not None:
            d["fits_budget"] = self.fits_budget
        if self.fits_deadline is not None:
            d["fits_deadline"] = self.fits_deadline
        return d


class EvidenceRef(BaseModel):
    source_id: str
    detail: str


class CampaignPlan(BaseModel):
    case_id: str
    allocations_json: List[Allocation]
    unallocated_budget_usd: Union[int, float]
    decision_metrics_json: List[DecisionMetric]
    creative_recommendations_json: List[CreativeRecommendation]
    comparisons_json: List[Comparison]
    evidence_refs_json: List[EvidenceRef]
    rationale: str

    def to_csv_row(self) -> dict:
        """Convert to CSV row dict with compact single-line JSON."""
        allocs = [
            {
                "ad_variant_id": a.ad_variant_id,
                "scope": {"scope_id": a.scope.scope_id},
                "allocation_usd": _clean_number(a.allocation_usd),
            }
            for a in self.allocations_json
        ]
        metrics = [m.model_dump() for m in self.decision_metrics_json]
        creatives = [c.to_clean_dict() for c in self.creative_recommendations_json]
        comparisons = [c.to_clean_dict() for c in self.comparisons_json]
        evidences = [e.model_dump() for e in self.evidence_refs_json]

        return {
            "case_id": self.case_id,
            "allocations_json": json.dumps(allocs, separators=(',', ':'), ensure_ascii=False),
            "unallocated_budget_usd": _clean_number(self.unallocated_budget_usd),
            "decision_metrics_json": json.dumps(metrics, separators=(',', ':'), ensure_ascii=False),
            "creative_recommendations_json": json.dumps(creatives, separators=(',', ':'), ensure_ascii=False),
            "comparisons_json": json.dumps(comparisons, separators=(',', ':'), ensure_ascii=False),
            "evidence_refs_json": json.dumps(evidences, separators=(',', ':'), ensure_ascii=False),
            "rationale": self.rationale,
        }
