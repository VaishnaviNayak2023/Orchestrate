"""
Evidence ledger module for campaign budget agent.
Central repository of facts that the plan writer and evaluator may cite.
"""

from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field


@dataclass
class EvidenceItem:
    """A single piece of evidence."""
    source_id: str
    source_type: str  # case, scope, outcome_report, secondary_report, delivery, ad_limit, comparison, video_segment, creative
    fact: str
    value: Any
    metadata: Dict[str, Any] = field(default_factory=dict)
    quote: Optional[str] = None


class EvidenceLedger:
    """Central repository of evidence for plan writing."""

    def __init__(self):
        self.evidence: List[EvidenceItem] = []
        self.source_index: Dict[str, List[EvidenceItem]] = {}

    def add_evidence(self, item: EvidenceItem) -> None:
        """Add an evidence item to the ledger (deduplicating identical source_id + fact)."""
        for existing in self.source_index.get(item.source_id, []):
            if existing.fact == item.fact:
                return
        self.evidence.append(item)
        self.source_index.setdefault(item.source_id, []).append(item)

    def add_case_evidence(self, case_id: str, detail: str) -> None:
        self.add_evidence(EvidenceItem(
            source_id=case_id,
            source_type="case",
            fact=detail,
            value=detail,
        ))

    def add_scope_evidence(
        self, scope_id: str, region: str, eligible: int, max_spend_usd: Optional[float]
    ) -> None:
        status = "Eligible" if eligible == 1 else "Ineligible"
        cap_txt = f"Spend cap ${max_spend_usd:g}." if max_spend_usd is not None else "No scope spend cap."
        self.add_evidence(EvidenceItem(
            source_id=scope_id,
            source_type="scope",
            fact=f"{status} placement in {region}. {cap_txt}",
            value=max_spend_usd,
            metadata={"region": region, "eligible": eligible, "max_spend_usd": max_spend_usd},
        ))

    def add_ad_limit_evidence(
        self, limit_id: str, scope_id: str, ad_id: str, max_spend_usd: Optional[float], effective_on: str, reason: str
    ) -> None:
        self.add_evidence(EvidenceItem(
            source_id=limit_id,
            source_type="ad_limit",
            fact=f"{ad_id} in {scope_id} limit ${max_spend_usd} effective {effective_on}: {reason}",
            value=max_spend_usd,
            metadata={"scope_id": scope_id, "ad_id": ad_id, "effective_on": effective_on, "reason": reason},
        ))

    def add_outcome_evidence(
        self,
        report_id: str,
        delivery_id: str,
        event: str,
        count: Optional[int],
        status: str,
        reported_on: str,
        settles_on: Optional[str] = None,
        measurement_definition: Optional[str] = None,
    ) -> None:
        if status == "confirmed":
            desc = f"Outcome {event} for {delivery_id}: {count} confirmed (reported {reported_on})."
        elif status == "pending":
            desc = f"Outcome {event} for {delivery_id}: pending settlement ({settles_on or 'unknown'})."
        else:
            desc = f"Outcome {event} for {delivery_id}: unavailable."
        if measurement_definition:
            desc += f" Note: {measurement_definition}"
        self.add_evidence(EvidenceItem(
            source_id=report_id,
            source_type="outcome_report",
            fact=desc,
            value=count,
            metadata={
                "delivery_id": delivery_id,
                "event": event,
                "status": status,
                "reported_on": reported_on,
                "settles_on": settles_on,
            },
        ))

    def add_secondary_evidence(
        self,
        report_id: str,
        delivery_id: str,
        metric: str,
        numerator: Optional[int],
        denominator: Optional[int],
        rate: Optional[float],
        status: str,
        operator: Optional[str],
        limit: Optional[float],
        meets_limit: Optional[bool],
        window_days: Optional[int] = None,
        settles_on: Optional[str] = None,
    ) -> None:
        win_txt = f" over {window_days} days" if window_days else ""
        if status == "confirmed" and rate is not None:
            desc = f"{metric} for {delivery_id} was {numerator} of {denominator} ({rate:.2f}%){win_txt}; limit {operator} {limit}% -> {'PASS' if meets_limit else 'FAIL'}."
        elif status == "pending":
            desc = f"{metric} for {delivery_id} is pending (expected {settles_on or 'after cutoff'})."
        else:
            desc = f"{metric} for {delivery_id} is unavailable."
        self.add_evidence(EvidenceItem(
            source_id=report_id,
            source_type="secondary_report",
            fact=desc,
            value=rate,
            metadata={
                "delivery_id": delivery_id,
                "metric": metric,
                "numerator": numerator,
                "denominator": denominator,
                "status": status,
                "operator": operator,
                "limit": limit,
                "meets_limit": meets_limit,
                "window_days": window_days,
                "settles_on": settles_on,
            },
        ))

    def add_delivery_evidence(
        self,
        delivery_id: str,
        scope_id: str,
        ad_id: str,
        spend_usd: float,
        impressions: int,
        clicks: int,
        delivery_date: str,
    ) -> None:
        self.add_evidence(EvidenceItem(
            source_id=delivery_id,
            source_type="delivery",
            fact=f"{ad_id} ran in {scope_id} on {delivery_date}. ${spend_usd:g} spent, {impressions:,} impressions, {clicks:,} clicks.",
            value=spend_usd,
            metadata={
                "delivery_id": delivery_id,
                "scope_id": scope_id,
                "ad_id": ad_id,
                "impressions": impressions,
                "clicks": clicks,
                "delivery_date": delivery_date,
            },
        ))

    def add_comparison_evidence(
        self,
        comparison_id: str,
        verdict: str,
        reason: str,
        isolated_element: Optional[str],
        finding: Optional[str] = None,
    ) -> None:
        self.add_evidence(EvidenceItem(
            source_id=comparison_id,
            source_type="comparison",
            fact=finding or f"Comparison {comparison_id} ({verdict}): {reason}",
            value=verdict,
            metadata={
                "comparison_id": comparison_id,
                "verdict": verdict,
                "reason": reason,
                "isolated_element": isolated_element,
            },
        ))

    def add_video_segment_evidence(
        self,
        segment_report_id: str,
        delivery_id: str,
        timestamp_label: str,
        starts: int,
        cta_clicks: int,
        rate_per_100: Optional[float],
    ) -> None:
        rate_txt = f" ({rate_per_100:.2f} per 100 starts)" if rate_per_100 is not None else ""
        self.add_evidence(EvidenceItem(
            source_id=segment_report_id,
            source_type="video_segment",
            fact=f"Video segment {timestamp_label} ({delivery_id}): {cta_clicks} CTA clicks across {starts} starts{rate_txt}.",
            value=rate_per_100,
            metadata={"delivery_id": delivery_id, "timestamp": timestamp_label},
        ))

    def add_creative_evidence(
        self,
        ad_id: str,
        element: str,
        finding: str,
        reference: Optional[str] = None,
    ) -> None:
        self.add_evidence(EvidenceItem(
            source_id=ad_id,
            source_type="creative",
            fact=f"Creative {ad_id} {element}: {finding}",
            value=finding,
            metadata={"ad_id": ad_id, "element": element, "reference": reference},
        ))

    def get_evidence_by_source(self, source_id: str) -> List[EvidenceItem]:
        return self.source_index.get(source_id, [])

    def get_evidence_by_type(self, source_type: str) -> List[EvidenceItem]:
        return [e for e in self.evidence if e.source_type == source_type]

    def get_evidence_summary(self, max_items: int = 80) -> str:
        lines = ["Evidence Ledger:"]
        for item in self.evidence[:max_items]:
            lines.append(f"  - [{item.source_type}] {item.source_id}: {item.fact}")
        return "\n".join(lines)

    def clear(self) -> None:
        self.evidence = []
        self.source_index = {}
