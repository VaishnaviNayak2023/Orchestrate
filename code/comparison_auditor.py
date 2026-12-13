"""
Comparison auditor module for campaign budget agent.
Audits A/B test comparisons for causal validity, pools multi-delivery arms,
and computes primary/secondary arm summaries.
"""

import re
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from llm_client import LLMClient, QuotaExceeded, extract_json_object
from prompts import COMPARISON_AUDITOR_SYSTEM_PROMPT, COMPARISON_AUDITOR_USER_PROMPT


class ComparisonVerdict(Enum):
    """Verdict on whether a comparison isolates a specific element."""
    ISOLATED_ELEMENT = "isolated_element"
    FULL_AD_ONLY = "full_ad_only"
    NOT_ATTRIBUTABLE = "not_attributable"


class ComparisonFlaw(BaseModel):
    """A potential flaw identified in a comparison."""
    flaw_type: str
    description: str
    quote: str = ""


class AuditedComparison(BaseModel):
    """Result of auditing an A/B test comparison."""
    comparison_id: str
    verdict: ComparisonVerdict
    reason: str
    quote: str = ""
    flaws: List[ComparisonFlaw] = Field(default_factory=list)
    isolated_element: Optional[str] = None
    arms: List[str] = Field(default_factory=list)
    varied: List[str] = Field(default_factory=list)
    held_fixed: List[str] = Field(default_factory=list)
    arm_summaries: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    finding: str = ""


class ComparisonAuditor:
    """Audits A/B test comparisons using deterministic checks + optional LLM."""

    def __init__(self, model_provider: str = None, model_name: str = None, require_api_key: bool = False):
        self.llm = LLMClient(provider=model_provider, model=model_name, require_api_key=require_api_key)

    def _detect_deterministic_flaws(self, text: str, arm_summaries: Dict[str, Dict[str, Any]]) -> List[ComparisonFlaw]:
        """Detect explicit causal flaws stated in assignment/comparison text or pending arms."""
        flaws: List[ComparisonFlaw] = []
        lower = text.lower()

        patterns = [
            ("audience_expansion", r"(?:audience expansion|expanded audience|different audience|switched audience|ineligible audience)"),
            ("household_overlap", r"(?:household overlap|shopper overlap|same household|appeared in both arms|shared roster|overlapping)"),
            ("unlinked_rosters", r"(?:unlinked roster|not linked|session key|cannot link|unmatched roster|keys completion rows to browser sessions)"),
            ("post_assignment_pacing", r"(?:post-assignment pacing|pacing changed|budget shifted after assignment|uneven pacing)"),
            ("removed_records", r"(?:removed records|dropped records|excluded after assignment|trimmed after)"),
        ]
        for flaw_type, pat in patterns:
            m = re.search(pat, lower)
            if m:
                flaws.append(ComparisonFlaw(
                    flaw_type=flaw_type,
                    description=f"Detected {flaw_type.replace('_', ' ')} in assignment/test notes",
                    quote=m.group(0),
                ))

        # Check if any arm has pending primary outcomes
        for arm_id, summary in arm_summaries.items():
            if summary.get("outcome_status") == "pending":
                flaws.append(ComparisonFlaw(
                    flaw_type="pending_settlement",
                    description=f"{arm_id} primary outcomes are pending settlement at cutoff",
                    quote=f"{arm_id} pending",
                ))
        return flaws

    def _summarize_arms(
        self,
        ab_rows: List[Dict],
        view: Any,
        success_event: str,
        secondary_metric: str,
        secondary_operator: str,
        secondary_limit_pct: float,
    ) -> Dict[str, Dict[str, Any]]:
        """Aggregate deliveries per arm_id."""
        arms: Dict[str, List[Dict]] = {}
        for row in ab_rows:
            arms.setdefault(row["arm_id"], []).append(row)

        summaries: Dict[str, Dict[str, Any]] = {}
        for arm_id, rows in sorted(arms.items()):
            delivery_ids = [r["delivery_id"] for r in rows]
            ad_ids = []
            total_spend = 0.0
            total_outcomes = 0
            any_outcome_pending = False
            any_outcome_unavailable = False
            sec_num = 0
            sec_den = 0
            any_sec_pending = False
            any_sec_unavailable = False

            for did in delivery_ids:
                deliv = view.get_delivery(did)
                if not deliv:
                    any_outcome_unavailable = True
                    continue
                ad_ids.append(deliv["ad_id"])
                total_spend += float(deliv["spend_usd"])

                out_rep = view.get_outcome_report(did, success_event)
                out_status = view.get_outcome_status(out_rep)
                if out_status == "confirmed":
                    total_outcomes += int(out_rep["count"])
                elif out_status == "pending":
                    any_outcome_pending = True
                else:
                    any_outcome_unavailable = True

                sec_rep = view.get_secondary_report(did, secondary_metric)
                sec_status = view.get_secondary_status(sec_rep)
                if sec_status == "confirmed":
                    sec_num += int(sec_rep["numerator"])
                    sec_den += int(sec_rep["denominator"])
                elif sec_status == "pending":
                    any_sec_pending = True
                else:
                    any_sec_unavailable = True

            outcome_status = "pending" if any_outcome_pending else ("unavailable" if any_outcome_unavailable else "confirmed")
            sec_status = "pending" if any_sec_pending else ("unavailable" if any_sec_unavailable or sec_den == 0 else "confirmed")

            cpo = round(total_spend / total_outcomes, 2) if outcome_status == "confirmed" and total_outcomes > 0 else None
            sec_rate = round((sec_num / sec_den) * 100, 2) if sec_status == "confirmed" and sec_den > 0 else None

            meets_limit: Optional[bool] = None
            if sec_rate is not None:
                if secondary_operator == "<=":
                    meets_limit = sec_rate <= secondary_limit_pct
                elif secondary_operator == ">=":
                    meets_limit = sec_rate >= secondary_limit_pct
                elif secondary_operator == "<":
                    meets_limit = sec_rate < secondary_limit_pct
                elif secondary_operator == ">":
                    meets_limit = sec_rate > secondary_limit_pct
                elif secondary_operator == "=":
                    meets_limit = sec_rate == secondary_limit_pct

            summaries[arm_id] = {
                "arm_id": arm_id,
                "delivery_ids": delivery_ids,
                "ad_ids": sorted(set(ad_ids)),
                "spend_usd": round(total_spend, 2),
                "outcomes": total_outcomes if outcome_status == "confirmed" else None,
                "outcome_status": outcome_status,
                "cost_per_outcome": cpo,
                "secondary_numerator": sec_num if sec_status == "confirmed" else None,
                "secondary_denominator": sec_den if sec_status == "confirmed" else None,
                "secondary_rate_pct": sec_rate,
                "secondary_status": sec_status,
                "meets_limit": meets_limit,
                "assignment_method": " | ".join(r.get("assignment_method", "") for r in rows),
                "changed_element": rows[0].get("changed_element", "") if rows else "",
                "held_fixed": rows[0].get("held_fixed", "") if rows else "",
            }
        return summaries

    def _build_finding(
        self,
        arm_summaries: Dict[str, Dict[str, Any]],
        secondary_limit_pct: float,
        verdict: ComparisonVerdict,
        flaws: List[ComparisonFlaw],
    ) -> str:
        parts = []
        for arm_id, s in sorted(arm_summaries.items()):
            deliv_note = f" ({', '.join(s['delivery_ids'])})" if len(s["delivery_ids"]) > 1 else ""
            if s["outcome_status"] == "confirmed":
                cpo_txt = f"${s['cost_per_outcome']:.2f}" if s["cost_per_outcome"] is not None else "N/A"
                prim_txt = f"${s['spend_usd']:.0f} spend, {s['outcomes']} outcomes ({cpo_txt}/outcome)"
            else:
                prim_txt = f"${s['spend_usd']:.0f} spend, outcomes {s['outcome_status']}"

            if s["secondary_status"] == "confirmed":
                limit_txt = "passed" if s["meets_limit"] else "missed"
                sec_txt = (
                    f"{s['secondary_rate_pct']:.2f}% ({s['secondary_numerator']}/{s['secondary_denominator']}) "
                    f"[{limit_txt} {secondary_limit_pct}% limit]"
                )
            else:
                sec_txt = f"secondary {s['secondary_status']}"
            parts.append(f"{arm_id}{deliv_note}: {prim_txt}; {sec_txt}")

        summary_str = ". ".join(parts) + "."
        if verdict == ComparisonVerdict.NOT_ATTRIBUTABLE and flaws:
            summary_str += " Not attributable due to: " + "; ".join(f.description for f in flaws) + "."
        elif verdict == ComparisonVerdict.FULL_AD_ONLY:
            summary_str += " Compares full ads (multiple elements varied); cannot credit a single element alone."
        return summary_str

    def audit_comparison(
        self,
        comparison_id: str,
        comparison_text: str,
        arms: List[Dict[str, Any]],
        view: Any = None,
        as_of: str = "",
        success_event: str = "",
        secondary_metric: str = "",
        secondary_operator: str = "<=",
        secondary_limit_pct: float = 100.0,
    ) -> AuditedComparison:
        """Audit an A/B test comparison (supports both raw unit-test signature and full DB-backed view)."""
        arm_summaries: Dict[str, Dict[str, Any]] = {}
        if view is not None and arms:
            arm_summaries = self._summarize_arms(
                arms, view, success_event, secondary_metric, secondary_operator, secondary_limit_pct
            )
            combined_text = "\n".join(
                f"{r.get('arm_id')}: assignment={r.get('assignment_method', '')} | "
                f"changed={r.get('changed_element', '')} | held_fixed={r.get('held_fixed', '')}"
                for r in arms
            )
        else:
            combined_text = comparison_text

        flaws = self._detect_deterministic_flaws(combined_text, arm_summaries)
        arm_ids = sorted(arm_summaries.keys()) if arm_summaries else [a.get("arm_id", "unknown") for a in arms]

        # Extract varied / held_fixed strings heuristically
        varied: List[str] = []
        held_fixed: List[str] = []
        if arms and arms[0].get("changed_element"):
            varied = [arms[0]["changed_element"]]
        if arms and arms[0].get("held_fixed"):
            held_fixed = [arms[0]["held_fixed"]]

        if flaws:
            verdict = ComparisonVerdict.NOT_ATTRIBUTABLE
            reason = "; ".join(f.description for f in flaws)
        elif any(kw in combined_text.lower() for kw in ("differ in several ways", "multiple elements", "both the flavor and", "both changed")):
            verdict = ComparisonVerdict.FULL_AD_ONLY
            reason = "Multiple elements varied across arms; supports full-ad comparison only."
        else:
            verdict = ComparisonVerdict.ISOLATED_ELEMENT
            reason = "Single change isolated with core controls held fixed."

        # Refine with LLM when available
        if not self.llm.dry_run:
            try:
                arms_info = "\n".join(
                    f"- {aid}: {s}" for aid, s in arm_summaries.items()
                ) if arm_summaries else "\n".join(
                    f"- {a.get('arm_id', 'unknown')}: {a.get('delivery_id', 'unknown')}" for a in arms
                )
                prompt = COMPARISON_AUDITOR_USER_PROMPT.format(
                    as_of=as_of or "N/A",
                    comparison_id=comparison_id,
                    comparison_text=combined_text,
                    arms_info=arms_info,
                )
                response = self.llm.call(
                    messages=[
                        {"role": "system", "content": COMPARISON_AUDITOR_SYSTEM_PROMPT},
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0.1,
                    max_tokens=1024,
                )
                result = extract_json_object(response.content)
                verdict = ComparisonVerdict(result["verdict"])
                reason = result.get("reason", reason)
                llm_flaws = [ComparisonFlaw(**f) for f in result.get("flaws", []) if isinstance(f, dict)]
                if llm_flaws:
                    flaws = llm_flaws
                if result.get("varied"):
                    varied = [str(x) for x in result["varied"]]
                if result.get("held_fixed"):
                    held_fixed = [str(x) for x in result["held_fixed"]]
                isolated_el = result.get("isolated_element")
                finding = self._build_finding(arm_summaries, secondary_limit_pct, verdict, flaws) if arm_summaries else reason
                return AuditedComparison(
                    comparison_id=comparison_id,
                    verdict=verdict,
                    reason=reason,
                    quote=result.get("quote", ""),
                    flaws=flaws,
                    isolated_element=isolated_el,
                    arms=arm_ids,
                    varied=varied,
                    held_fixed=held_fixed,
                    arm_summaries=arm_summaries,
                    finding=finding,
                )
            except QuotaExceeded:
                self.llm.dry_run = True
                print("Info: text LLM quota exhausted; comparison auditing continues deterministically.")
            except Exception as e:
                print(f"Warning: LLM auditing failed for {comparison_id}: {e}")

        finding = self._build_finding(arm_summaries, secondary_limit_pct, verdict, flaws) if arm_summaries else reason
        return AuditedComparison(
            comparison_id=comparison_id,
            verdict=verdict,
            reason=reason,
            quote=flaws[0].quote if flaws else "",
            flaws=flaws,
            isolated_element=None,
            arms=arm_ids,
            varied=varied,
            held_fixed=held_fixed,
            arm_summaries=arm_summaries,
            finding=finding,
        )

    def batch_audit(self, comparisons: List[Dict[str, str]]) -> List[AuditedComparison]:
        results = []
        for comp in comparisons:
            results.append(self.audit_comparison(
                comparison_id=comp.get('comparison_id', ''),
                comparison_text=comp.get('description', ''),
                arms=comp.get('arms', []),
            ))
        return results
