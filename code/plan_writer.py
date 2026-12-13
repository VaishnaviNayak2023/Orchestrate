"""
Plan writer module for campaign budget agent.
Combines grounded deterministic synthesis with optional LLM polishing
to produce rationale, creative_recommendations, and comparisons.
"""

import json
import re
from typing import Any, Dict, List, Optional

from evidence_ledger import EvidenceLedger
from llm_client import LLMClient, extract_json_object
from prompts import PLAN_WRITER_SYSTEM_PROMPT, PLAN_WRITER_USER_PROMPT


def _clip(text: Any, limit: int = 140) -> str:
    """Collapse whitespace and clip a free-text observation to a stable length."""
    t = re.sub(r"\s+", " ", str(text or "")).strip().strip('"').strip("'")
    if len(t) <= limit:
        return t
    cut = t[:limit].rsplit(" ", 1)[0].rstrip(",.;:")
    return cut + "..."


def _is_weak_visual(text: Any) -> bool:
    """True when a local fallback produced only palette/layout text, not a real description."""
    value = str(text or "").strip().lower()
    return not value or value.startswith("frame dominated by") or value.startswith("dominant colors")


def _parse_ts(value: str) -> Optional[float]:
    """Parse the start of an MM:SS(.s) or MM:SS-MM:SS label into seconds."""
    if not value:
        return None
    match = re.search(r"(\d+):(\d+(?:\.\d+)?)", str(value))
    if not match:
        return None
    return int(match.group(1)) * 60 + float(match.group(2))


def _scene_for_segment(scenes: List[Dict[str, Any]], timestamp: str) -> Optional[Dict[str, Any]]:
    """Find the observed scene whose timestamp best matches a segment label."""
    if not scenes:
        return None
    target = _parse_ts(timestamp)
    exact = next((s for s in scenes if str(s.get("timestamp", "")).strip() == str(timestamp).strip()), None)
    if exact:
        return exact
    if target is None:
        return scenes[0]
    best = None
    best_delta = None
    for scene in scenes:
        start = _parse_ts(str(scene.get("timestamp", "")))
        if start is None:
            continue
        delta = abs(start - target)
        if best_delta is None or delta < best_delta:
            best, best_delta = scene, delta
    return best if best_delta is not None and best_delta <= 2.0 else None


class PlanWriter:
    """Writes campaign plans from evidence (LLM + strong deterministic synthesis)."""

    def __init__(self, model_provider: str = None, model_name: str = None, require_api_key: bool = False):
        self.llm = LLMClient(provider=model_provider, model=model_name, require_api_key=require_api_key)

    def write_plan(
        self,
        case_id: str,
        campaign_id: str,
        budget_usd: float,
        objective: str,
        success_event: str,
        secondary_metric: str,
        secondary_operator: str,
        secondary_limit_pct: float,
        as_of: str,
        ledger: EvidenceLedger,
        allocation_plan: Dict[str, Any],
        question: str = "",
        decision_deadline: str = "",
        audited_comparisons: Optional[List[Dict[str, Any]]] = None,
        proposed_test_info: Optional[Dict[str, Any]] = None,
        creative_insights: Optional[Dict[str, Any]] = None,
        parsed_flags: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Write rationale, creative_recommendations, and comparisons."""
        audited_comparisons = audited_comparisons or []
        creative_insights = creative_insights or {}
        parsed_flags = parsed_flags or {}

        # Build deterministic baseline first (also used as fallback and verification anchor)
        det = self._deterministic_plan(
            case_id=case_id,
            budget_usd=budget_usd,
            objective=objective,
            secondary_metric=secondary_metric,
            secondary_operator=secondary_operator,
            secondary_limit_pct=secondary_limit_pct,
            as_of=as_of,
            decision_deadline=decision_deadline,
            allocation_plan=allocation_plan,
            audited_comparisons=audited_comparisons,
            proposed_test_info=proposed_test_info,
            creative_insights=creative_insights,
            parsed_flags=parsed_flags,
        )

        if self.llm.dry_run:
            return det

        try:
            prompt = PLAN_WRITER_USER_PROMPT.format(
                case_id=case_id,
                campaign_id=campaign_id,
                question=question,
                budget_usd=budget_usd,
                objective=objective,
                success_event=success_event,
                secondary_metric=secondary_metric,
                secondary_operator=secondary_operator,
                secondary_limit_pct=secondary_limit_pct,
                as_of=as_of,
                decision_deadline=decision_deadline,
                evidence_ledger=ledger.get_evidence_summary(),
                allocation_plan=json.dumps(allocation_plan, indent=2),
                comparison_context=json.dumps({
                    "analyzed": audited_comparisons,
                    "proposed_test_feasibility": proposed_test_info,
                }, indent=2),
                creative_context=json.dumps(creative_insights, indent=2),
            )
            response = self.llm.call(
                messages=[
                    {"role": "system", "content": PLAN_WRITER_SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.2,
                max_tokens=2048,
            )
            result = extract_json_object(response.content)
            rationale = result.get("rationale") or det["rationale"]
            crs = result.get("creative_recommendations")
            comps = result.get("comparisons")
            return {
                "rationale": rationale,
                "creative_recommendations": crs if isinstance(crs, list) and (crs or not det["creative_recommendations"]) else det["creative_recommendations"],
                "comparisons": comps if isinstance(comps, list) and (comps or not det["comparisons"]) else det["comparisons"],
            }
        except Exception as e:
            print(f"Warning: Plan writing failed for {case_id}: {e}")
            return det

    @staticmethod
    def _vision_creative_edit(ad_id: str, ads: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Turn a multimodal observation into a specific, single-variable creative edit."""
        analysis = ads.get(ad_id) or {}
        media = analysis.get("media_analysis") or {}
        media_type = analysis.get("media_type")

        if media_type == "image":
            text = _clip(media.get("text_on_image"), 90)
            visual = _clip(media.get("visual_details"), 140)
            weak_visual = _is_weak_visual(visual)
            dims = media.get("dimensions")
            dim_txt = f" ({dims})" if dims else ""
            if text:
                return {
                    "ad_variant_id": ad_id,
                    "element": "on-image copy",
                    "proposed_change": (
                        f'Replace the on-image line "{text}" with one benefit-led line that states the offer, '
                        "holding the product shot, layout, logo, CTA, audience, and placement fixed."
                    ),
                    "reference": f'on-image text: "{text}"',
                    "reason": (
                        f'Vision inspection of {ad_id}{dim_txt} read on-image copy "{text}"'
                        + (f"; layout: {visual}" if visual and weak_visual else (f"; the visual shows {visual}" if visual else ""))
                        + ". Changing only this line isolates the copy effect for a clean read."
                    ),
                    "source_id": ad_id,
                }
            if visual:
                if weak_visual:
                    return {
                        "ad_variant_id": ad_id,
                        "element": "product shot",
                        "proposed_change": (
                            "Rebuild the current layout into a single product-in-use hero shot with the offer "
                            "called out in the same text position, holding copy, CTA, audience, and placement fixed."
                        ),
                        "reference": visual,
                        "reason": f"Vision inspection of {ad_id}{dim_txt} measured the creative as: {visual}.",
                        "source_id": ad_id,
                    }
                return {
                    "ad_variant_id": ad_id,
                    "element": "product shot",
                    "proposed_change": (
                        f"Reframe the current visual ({visual}) into a single product-in-use hero shot with the "
                        "offer called out in the same position, holding copy, CTA, audience, and placement fixed."
                    ),
                    "reference": visual,
                    "reason": f"Vision inspection of {ad_id}{dim_txt} described the creative as: {visual}.",
                    "source_id": ad_id,
                }

        if media_type == "video":
            scenes = media.get("scenes") or []
            scene = _scene_for_segment(scenes, "00:00")
            if scene:
                visual = _clip(scene.get("visual"), 120)
                if _is_weak_visual(visual):
                    visual = ""
                onscreen = _clip(scene.get("on_screen_text"), 80)
                ts = str(scene.get("timestamp") or "opening").strip()
                detail = visual or onscreen
                if detail:
                    reason = f'Vision inspection of {ad_id} at {ts} shows {detail}'
                    if onscreen and onscreen not in detail:
                        reason += f'; on-screen text: "{onscreen}"'
                    reason += "."
                    return {
                        "ad_variant_id": ad_id,
                        "element": "opening shot",
                        "proposed_change": (
                            f"Reshoot the opening at {ts} ({detail}) with the offer stated in the first two seconds, "
                            "holding the audio track, media buy, audience, and CTA fixed."
                        ),
                        "reference": ts,
                        "reason": reason,
                        "source_id": ad_id,
                    }
        return None

    def _deterministic_plan(
        self,
        case_id: str,
        budget_usd: float,
        objective: str,
        secondary_metric: str,
        secondary_operator: str,
        secondary_limit_pct: float,
        as_of: str,
        decision_deadline: str,
        allocation_plan: Dict[str, Any],
        audited_comparisons: List[Dict[str, Any]],
        proposed_test_info: Optional[Dict[str, Any]],
        creative_insights: Dict[str, Any],
        parsed_flags: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Build accurate structured creative_recommendations, comparisons, and rationale."""
        allocs = allocation_plan.get("allocations", [])
        unallocated = allocation_plan.get("unallocated", budget_usd)
        comparisons_out: List[Dict[str, Any]] = []
        creative_recs_out: List[Dict[str, Any]] = []

        # 1. Include analyzed comparisons
        for ac in audited_comparisons:
            comparisons_out.append({
                "status": "analyzed",
                "comparison_id": ac["comparison_id"],
                "arms": ac.get("arms", []),
                "varied": ac.get("varied", []),
                "held_fixed": ac.get("held_fixed", []),
                "finding": ac.get("finding", ac.get("reason", "")),
            })

        # 2. Creative recommendation from video segments or copy when requested
        needs_cr = parsed_flags.get("needs_creative_recommendation", False)
        zero_trigger_ad = parsed_flags.get("zero_count_test_ad")
        zero_trigger_hit = parsed_flags.get("zero_count_trigger_hit", False)
        if zero_trigger_ad and not zero_trigger_hit:
            needs_cr = False

        if needs_cr:
            best_video = creative_insights.get("best_video_opportunity")
            if best_video:
                scene = _scene_for_segment(best_video.get("scenes") or [], best_video.get("best_timestamp", ""))
                visual = _clip(scene.get("visual"), 120) if scene else ""
                if _is_weak_visual(visual):
                    visual = ""
                onscreen = _clip(scene.get("on_screen_text"), 80) if scene else ""
                shot = f" ({visual})" if visual else ""
                reason = (
                    f"Segment {best_video['best_timestamp']} achieved {best_video['best_rate']:.2f} CTA clicks per 100 starts "
                    f"versus {best_video['open_rate']:.2f} in the opening segment ({best_video['open_timestamp']})."
                )
                if onscreen:
                    reason += f' On-screen text at that timestamp: "{onscreen}".'
                creative_recs_out.append({
                    "ad_variant_id": best_video["ad_id"],
                    "element": "opening shot",
                    "proposed_change": (
                        f"Open with the {best_video['best_timestamp']} shot{shot} that earned "
                        f"{best_video['best_cta_clicks']} CTA clicks from {best_video['best_starts']} starts, "
                        "keeping the offer, audience, and CTA fixed."
                    ),
                    "reference": best_video["best_timestamp"],
                    "reason": reason,
                    "source_id": best_video["segment_report_id"],
                })
            elif allocs:
                lead_ad = allocs[0]["ad_id"]
                grounded = self._vision_creative_edit(lead_ad, creative_insights.get("ads", {}))
                creative_recs_out.append(grounded or {
                    "ad_variant_id": lead_ad,
                    "element": "primary copy",
                    "proposed_change": "Test one isolated clarification in the opening copy line while holding media, CTA, audience, and placement fixed.",
                    "source_id": lead_ad,
                })

        # 3. Proposed test entry when warranted
        needs_test = parsed_flags.get("needs_proposed_test", False)
        if zero_trigger_ad and not zero_trigger_hit:
            needs_test = False

        if needs_test:
            target_ad = (
                creative_recs_out[0]["ad_variant_id"]
                if creative_recs_out and creative_recs_out[0].get("ad_variant_id")
                else (allocs[0]["ad_id"] if allocs else "current variant")
            )
            prop: Dict[str, Any] = {
                "status": "proposed",
                "comparison_id": None,
                "arms": [f"Current {target_ad}", f"{target_ad} with single isolated edit"],
                "varied": ["single creative element"],
                "held_fixed": ["audience", "placement", "offer", "CTA"],
                "decision_rule": (
                    f"Switch if the edit improves {objective} and {secondary_metric} stays "
                    f"{secondary_operator} {secondary_limit_pct:g}% after both arms settle."
                ),
            }
            if proposed_test_info:
                if proposed_test_info.get("estimated_cost_usd") is not None:
                    prop["estimated_cost_usd"] = proposed_test_info["estimated_cost_usd"]
                if proposed_test_info.get("available_for_test_usd") is not None:
                    prop["available_for_test_usd"] = proposed_test_info["available_for_test_usd"]
                if proposed_test_info.get("fits_budget") is not None:
                    prop["fits_budget"] = proposed_test_info["fits_budget"]
                if proposed_test_info.get("fits_deadline") is not None:
                    prop["fits_deadline"] = proposed_test_info["fits_deadline"]
            comparisons_out.append(prop)

        # 4. Grounded rationale
        rat_parts: List[str] = []
        if allocs:
            alloc_desc = ", ".join(
                f"{a['ad_id']} in {a['scope_id']} (${a['amount']:g})"
                for a in allocs
            )
            rat_parts.append(
                f"Allocate ${sum(a['amount'] for a in allocs):g} of ${budget_usd:g} ({alloc_desc}), "
                f"leaving ${unallocated:g} unallocated."
            )
        else:
            rat_parts.append(f"Hold spend (${unallocated:g} unallocated of ${budget_usd:g}).")

        rat_parts.append(
            f"All funded placements are eligible as of {as_of}, optimize {objective}, "
            f"and satisfy {secondary_metric} {secondary_operator} {secondary_limit_pct:g}%."
        )

        pending_notes = allocation_plan.get("pending_notes", [])
        if pending_notes:
            rat_parts.append("Pending at cutoff: " + "; ".join(pending_notes[:3]) + ".")

        if audited_comparisons:
            rat_parts.append(audited_comparisons[0].get("finding", ""))

        if proposed_test_info and proposed_test_info.get("summary"):
            rat_parts.append(proposed_test_info["summary"])

        return {
            "rationale": " ".join(p for p in rat_parts if p).strip(),
            "creative_recommendations": creative_recs_out,
            "comparisons": comparisons_out,
        }
