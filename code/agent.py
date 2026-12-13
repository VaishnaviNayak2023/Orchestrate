"""
Main agent for campaign budget agent.
Integrates deterministic parsing/math, creative inspection, causal comparison auditing,
evidence ledger grounding, validation gates, and optional LLM reasoning.
"""

import csv
import json
import math
import re
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from comparison_auditor import ComparisonAuditor
from config import Config
from creative_reader import CreativeReader
from csv_writer import CSVWriter
from evidence_ledger import EvidenceLedger
from gates import Gates
from llm_client import GLOBAL_USAGE_TRACKER, LLMClient, extract_json_object
from loader import AsOfView, DataLoader
from models import (
    Allocation,
    CampaignPlan,
    Comparison,
    CreativeRecommendation,
    DecisionMetric,
    EvidenceRef,
    PrimaryMetric,
    ScopeRef,
    SecondaryMetric,
)
from plan_writer import PlanWriter
from prompts import CREATIVE_COMPLIANCE_SYSTEM_PROMPT, CREATIVE_COMPLIANCE_USER_PROMPT
from request_reader import ParsedRequest, RequestReader
from solver import AdCandidate, ObjectiveType, Solver


def _parse_ad_limit_details(reason: str) -> Dict[str, Any]:
    """Extract structured constraints (contribution, indivisible block, test pricing/timing) from ad_limit.reason."""
    info: Dict[str, Any] = {
        "contribution_usd": None,
        "indivisible_amount_usd": None,
        "test_arm_cost_usd": None,
        "test_setup_fee_usd": 0.0,
        "recipients_per_arm": None,
        "daily_per_arm": None,
        "review_days": None,
        "test_start_date": None,
        "has_creative_spec": False,
    }
    if not reason:
        return info

    m_contrib = re.search(r"Contribution is \$(\d+(?:\.\d+)?)\s+per qualifying", reason, re.IGNORECASE)
    if m_contrib:
        info["contribution_usd"] = float(m_contrib.group(1))

    m_block = re.search(
        r"Signed indivisible booking for the next flight:\s*\$(\d+(?:\.\d+)?)\s+total",
        reason,
        re.IGNORECASE,
    )
    if m_block:
        info["indivisible_amount_usd"] = float(m_block.group(1))
    else:
        m_full = re.search(
            r"Signed account finance terms for this full \$(\d+(?:\.\d+)?)\s+booking",
            reason,
            re.IGNORECASE,
        )
        if m_full:
            info["indivisible_amount_usd"] = float(m_full.group(1))

    m_arm = re.search(r"(?:agreed media floor|reserve) is \$(\d+(?:\.\d+)?)\s+for each arm", reason, re.IGNORECASE)
    if m_arm:
        info["test_arm_cost_usd"] = float(m_arm.group(1))
    m_fee = re.search(r"setup is \$(\d+(?:\.\d+)?)\s+once", reason, re.IGNORECASE)
    if m_fee:
        info["test_setup_fee_usd"] = float(m_fee.group(1))
    m_rec = re.search(r"Each arm must book (\d+) distinct eligible recipients", reason, re.IGNORECASE)
    if m_rec:
        info["recipients_per_arm"] = int(m_rec.group(1))
    m_daily = re.search(r"(\d+) assigned per arm per day", reason, re.IGNORECASE)
    if m_daily:
        info["daily_per_arm"] = int(m_daily.group(1))
    m_rev = re.search(r"Allow (\w+|\d+) days? after delivery", reason, re.IGNORECASE)
    if m_rev:
        word_map = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}
        raw = m_rev.group(1).lower()
        info["review_days"] = int(raw) if raw.isdigit() else word_map.get(raw)
    m_slot = re.search(r"test slot is ([A-Za-z]+ \d+|\d{4}-\d{2}-\d{2})", reason, re.IGNORECASE)
    if m_slot:
        info["test_start_date"] = m_slot.group(1)

    creative_markers = (
        "placement sign-off",
        "signed handoff",
        "trafficking handoff",
        "not the accepted",
        "outside the placement",
        "outside this booking",
        "excluded from this placement",
        "caption-only placement",
        "requires",
        "must show",
        "must display",
        "do not ship",
    )
    if any(m in reason.lower() for m in creative_markers):
        info["has_creative_spec"] = True

    return info


def _parse_month_day(date_str: str, ref_year: int) -> Optional[datetime]:
    """Parse 'YYYY-MM-DD' or 'January 31' into a datetime."""
    if not date_str:
        return None
    for fmt in ("%Y-%m-%d", "%B %d", "%b %d"):
        try:
            dt = datetime.strptime(date_str.strip(), fmt)
            if fmt != "%Y-%m-%d":
                dt = dt.replace(year=ref_year)
            return dt
        except ValueError:
            continue
    return None


def _clip_observation(text: Any, limit: int) -> str:
    """Collapse whitespace and clip a vision observation for evidence citations."""
    t = re.sub(r"\s+", " ", str(text or "")).strip().strip('"')
    if len(t) <= limit:
        return t
    return t[:limit].rsplit(" ", 1)[0].rstrip(",.;:") + "..."


def _vision_observation(media_analysis: Dict[str, Any], timestamp: Optional[str] = None) -> str:
    """Summarize real image/video inspection results into a citable evidence fact."""
    ma = media_analysis or {}
    parts: List[str] = []
    if ma.get("dimensions"):
        parts.append(str(ma["dimensions"]))
    if ma.get("text_on_image"):
        parts.append(f'on-image text "{_clip_observation(ma["text_on_image"], 90)}"')
    if ma.get("visual_details"):
        parts.append(f"visual: {_clip_observation(ma['visual_details'], 140)}")
    scenes = ma.get("scenes") or []
    if scenes:
        scene = scenes[0] or {}
        if timestamp:
            target = re.search(r"(\d+):(\d+(?:\.\d+)?)", str(timestamp))
            if target:
                target_sec = int(target.group(1)) * 60 + float(target.group(2))

                def _start_sec(item: Dict[str, Any]) -> Any:
                    match = re.search(r"(\d+):(\d+(?:\.\d+)?)", str(item.get("timestamp", "")))
                    return int(match.group(1)) * 60 + float(match.group(2)) if match else None

                candidates = [(abs(_start_sec(s) - target_sec), s) for s in scenes if _start_sec(s) is not None]
                if candidates:
                    scene = min(candidates, key=lambda pair: pair[0])[1]
        ts = scene.get("timestamp") or "opening"
        scene_visual = str(scene.get("visual") or "").strip()
        if scene_visual and not scene_visual.lower().startswith(("frame dominated by", "dominant colors")):
            parts.append(f"scene {ts}: {_clip_observation(scene_visual, 120)}")
        if scene.get("on_screen_text"):
            parts.append(f'on-screen text at {ts}: "{_clip_observation(scene["on_screen_text"], 80)}"')
    if not parts and ma.get("summary"):
        parts.append(_clip_observation(ma["summary"], 160))
    return "; ".join(parts)


class CampaignAgent:
    """Main agent that processes marketing requests and generates campaign plans."""

    def __init__(self, dataset_path: Path = None, use_vision: bool = True):
        self.dataset_path = dataset_path or Config.DATASET_PATH

        self.loader = DataLoader(self.dataset_path)
        self.loader.load_all()

        self.solver = Solver()
        self.request_reader = RequestReader()
        self.comparison_auditor = ComparisonAuditor()
        self.creative_reader = CreativeReader(self.dataset_path, use_vision=use_vision)
        if Config.USE_TEXT_LLM:
            self.plan_writer = PlanWriter()
            self.compliance_llm = LLMClient(require_api_key=False)
        else:
            # Keep decisions deterministic while still allowing live vision inspection.
            self.plan_writer = PlanWriter(model_provider="disabled", model_name="deterministic", require_api_key=False)
            self.compliance_llm = LLMClient(provider="disabled", model="deterministic", require_api_key=False)
        self.gates = Gates()
        self.csv_writer = CSVWriter(Config.OUTPUT_PATH)
        self.traces: List[Dict[str, Any]] = []

    def _check_creative_clearance(
        self,
        ad: Optional[Dict],
        reason: str,
        creative_analysis: Dict[str, Any],
    ) -> Tuple[bool, Optional[str]]:
        """Check deterministic & optional LLM creative clearance against ad_limits.reason."""
        if not ad or not reason:
            return True, None

        lower = reason.lower()
        media_path = (ad.get("media_path") or "").lower()
        ad_copy = ad.get("ad_copy") or ""
        cta = (ad.get("cta") or "").strip()

        # Deterministic checks for clear structural/CTA/media-type constraints
        if "no attached image or video" in lower or "caption-only placement" in lower:
            if media_path:
                return False, f"Placement requires caption-only (no media), but {ad['ad_id']} attaches {media_path}."

        if "in the video itself" in lower or "live postal booth" in lower or "silent graphic cut" in lower:
            if not media_path.endswith((".mp4", ".mov", ".avi")):
                return False, f"Placement requires video asset, but {ad['ad_id']} has {media_path or 'no media'}."

        for req_cta in ("Install Now", "Learn More", "Book Now", "Request a demo", "Shop Now"):
            if f"requires {req_cta.lower()}" in lower or f"uses {req_cta.lower()}" in lower or f"with {req_cta.lower()}" in lower:
                if cta.lower() != req_cta.lower():
                    return False, f"Placement requires CTA '{req_cta}', but {ad['ad_id']} uses '{cta}'."

        # If LLM is available and detailed visual/copy clearance exists, verify via LLM
        if not self.compliance_llm.dry_run and _parse_ad_limit_details(reason)["has_creative_spec"]:
            try:
                prompt = CREATIVE_COMPLIANCE_USER_PROMPT.format(
                    requirement=reason,
                    ad_id=ad["ad_id"],
                    media_type=creative_analysis.get("media_type", "unknown"),
                    media_path=ad.get("media_path") or "none",
                    ad_copy=ad_copy,
                    cta=cta,
                    media_analysis=creative_analysis.get("media_analysis") or {},
                )
                resp = self.compliance_llm.call(
                    messages=[
                        {"role": "system", "content": CREATIVE_COMPLIANCE_SYSTEM_PROMPT},
                        {"role": "user", "content": prompt},
                    ],
                    temperature=0.0,
                    max_tokens=256,
                )
                res = extract_json_object(resp.content)
                if res.get("compliant") is False:
                    return False, res.get("reason", "Failed placement creative clearance.")
            except Exception as e:
                print(f"Warning: Creative compliance check failed for {ad['ad_id']}: {e}")

        return True, None

    def process_request(self, request_row: Dict[str, str]) -> CampaignPlan:
        """Process a single marketing request end-to-end."""
        case_id = request_row["case_id"]
        campaign_id = request_row["campaign_id"]

        campaign_brief = self.loader.get_campaign_brief(campaign_id)
        parsed = self.request_reader.parse_request(request_row, campaign_brief)
        view = self.loader.get_as_of_view(parsed.as_of)

        all_scopes = view.get_all_case_scopes(case_id)
        eligible_scopes = [s for s in all_scopes if s.get("eligible") == 1]
        eligible_scope_ids = [s["scope_id"] for s in eligible_scopes]

        ledger = EvidenceLedger()
        ledger.add_case_evidence(
            case_id,
            f"{parsed.objective} for {parsed.success_event}. Budget ${parsed.budget_usd:g}, cutoff {parsed.as_of}, secondary {parsed.secondary_metric} {parsed.secondary_operator} {parsed.secondary_limit_pct:g}%.",
        )

        # Record scope evidence (including ineligible scopes for explainability)
        for s in all_scopes:
            ledger.add_scope_evidence(s["scope_id"], s.get("region", ""), s.get("eligible", 0), s.get("max_spend_usd"))

        # Check reference deliveries mentioned in the request
        for ref_deliv in parsed.reference_deliveries:
            if ref_deliv.delivery_id:
                d = view.get_delivery(ref_deliv.delivery_id)
                if d:
                    ref_scope = view.get_scope(d["scope_id"])
                    ref_ad = view.get_ad(d["ad_id"])
                    ref_out = view.get_outcome_report(d["delivery_id"], parsed.success_event)
                    ref_sec = view.get_secondary_report(d["delivery_id"], parsed.secondary_metric)
                    all_outs = view.get_all_outcomes_for_delivery(d["delivery_id"])
                    ledger.add_delivery_evidence(
                        d["delivery_id"], d["scope_id"], d["ad_id"],
                        d["spend_usd"], d["impressions"], d["clicks"], d["delivery_date"],
                    )
                    if ref_ad and ref_ad.get("ad_source") != "campaign":
                        ledger.add_creative_evidence(
                            ref_ad["ad_id"], "peer_copy",
                            f"Peer ({ref_ad.get('brand')}): copy={ref_ad.get('ad_copy')!r}, cta={ref_ad.get('cta')!r}",
                        )
                    if ref_scope:
                        ledger.add_evidence(
                            item=__import__("evidence_ledger").EvidenceItem(
                                source_id=d["delivery_id"],
                                source_type="reference_delivery",
                                fact=(
                                    f"Reference {d['delivery_id']} ({ref_ad.get('ad_source') if ref_ad else 'unknown'}): "
                                    f"scope {ref_scope.get('region')} / {ref_scope.get('audience')}, "
                                    f"outcomes_for_client_event={'present' if ref_out else 'missing'}, "
                                    f"all_events={[o['event'] for o in all_outs]}, "
                                    f"secondary_for_client={'present' if ref_sec else 'missing'}."
                                ),
                                value=d["delivery_id"],
                            )
                        )

        candidates: List[AdCandidate] = []
        decision_metrics: List[DecisionMetric] = []
        ad_limits_map: Dict[Tuple[str, str], Optional[float]] = {}
        disqualified_pairs: set = set()
        pending_notes: List[str] = []
        creative_analyses: Dict[str, Any] = {}
        best_video_opportunity: Optional[Dict[str, Any]] = None
        zero_count_trigger_hit = False
        collected_test_specs: List[Dict[str, Any]] = []

        excluded_deliv_ids = {ed.delivery_id for ed in parsed.excluded_deliveries if ed.delivery_id}

        for scope in eligible_scopes:
            scope_id = scope["scope_id"]
            deliveries = [
                d for d in view.get_deliveries_for_scope(scope_id)
                if d["delivery_id"] not in excluded_deliv_ids
            ]

            # Group deliveries by ad_id within this scope (handles multi-delivery arms cleanly)
            by_ad: Dict[str, List[Dict]] = {}
            for d in deliveries:
                by_ad.setdefault(d["ad_id"], []).append(d)

            for ad_id, ad_delivs in by_ad.items():
                ad = view.get_ad(ad_id)
                ad_limit_row = view.get_ad_limit(scope_id, ad_id)
                limit_details = _parse_ad_limit_details(ad_limit_row.get("reason", "")) if ad_limit_row else {}

                if ad_limit_row:
                    ad_limits_map[(scope_id, ad_id)] = ad_limit_row.get("max_spend_usd")
                    ledger.add_ad_limit_evidence(
                        ad_limit_row["limit_id"],
                        scope_id,
                        ad_id,
                        ad_limit_row.get("max_spend_usd"),
                        ad_limit_row["effective_on"],
                        ad_limit_row["reason"],
                    )
                    if limit_details.get("test_arm_cost_usd") is not None:
                        collected_test_specs.append(limit_details)

                # Analyze creative + video segments once per ad
                all_vid_segs = []
                for d in ad_delivs:
                    segs = view.get_video_segments(d["delivery_id"])
                    for s in segs:
                        starts = s.get("playbacks_at_start") or 0
                        clicks = s.get("cta_clicks") or 0
                        rate_100 = round((clicks / starts) * 100, 2) if starts > 0 else None
                        ts = f"{s['segment_start_ms']/1000:.1f}s-{s['segment_end_ms']/1000:.1f}s"
                        ledger.add_video_segment_evidence(
                            s["segment_report_id"], d["delivery_id"], ts, starts, clicks, rate_100
                        )
                    all_vid_segs.extend(segs)

                if ad and ad_id not in creative_analyses:
                    ca = self.creative_reader.analyze_ad(ad, all_vid_segs)
                    creative_analyses[ad_id] = ca
                    if ca.get("media_type") == "video" and ca.get("media_analysis"):
                        ma = ca["media_analysis"]
                        op = ma.get("opening_segment")
                        best = ma.get("best_cta_segment")
                        if op and best and best.get("segment_report_id") != op.get("segment_report_id"):
                            if (best.get("cta_clicks_per_100_starts") or 0) > (op.get("cta_clicks_per_100_starts") or 0):
                                best_video_opportunity = {
                                    "ad_id": ad_id,
                                    "segment_report_id": best["segment_report_id"],
                                    "best_timestamp": best["timestamp_label"],
                                    "best_cta_clicks": best["cta_clicks"],
                                    "best_starts": best["playbacks_at_start"],
                                    "best_rate": best["cta_clicks_per_100_starts"],
                                    "open_timestamp": op["timestamp_label"],
                                    "open_rate": op["cta_clicks_per_100_starts"] or 0.0,
                                    "scenes": ma.get("scenes") or [],
                                    "summary": ma.get("summary"),
                                }

                # Aggregate delivery metrics for (ad_id, scope_id)
                total_spend = sum(float(d["spend_usd"]) for d in ad_delivs)
                total_outcomes = 0
                out_statuses = []
                sec_num = 0
                sec_den = 0
                sec_statuses = []
                sec_pending_dates = []

                for d in ad_delivs:
                    ledger.add_delivery_evidence(
                        d["delivery_id"], scope_id, ad_id,
                        d["spend_usd"], d["impressions"], d["clicks"], d["delivery_date"],
                    )
                    out_rep = view.get_outcome_report(d["delivery_id"], parsed.success_event)
                    ost = view.get_outcome_status(out_rep)
                    out_statuses.append(ost)
                    if out_rep:
                        ledger.add_outcome_evidence(
                            out_rep["report_id"], d["delivery_id"], out_rep["event"],
                            out_rep.get("count"), ost, out_rep["reported_on"],
                            out_rep.get("settles_on"), out_rep.get("measurement_definition"),
                        )
                    if ost == "confirmed":
                        total_outcomes += int(out_rep["count"])
                    elif ost == "pending" and out_rep and out_rep.get("settles_on"):
                        pending_notes.append(f"{ad_id} ({scope.get('region', scope_id)}) outcome settles {out_rep['settles_on']}")

                    sec_rep = view.get_secondary_report(d["delivery_id"], parsed.secondary_metric)
                    sst = view.get_secondary_status(sec_rep)
                    sec_statuses.append(sst)
                    if sec_rep:
                        r_val = None
                        if sst == "confirmed" and sec_rep["denominator"] > 0:
                            r_val = round((sec_rep["numerator"] / sec_rep["denominator"]) * 100, 2)
                        m_lim = self.solver.check_secondary_limit(r_val, parsed.secondary_operator, parsed.secondary_limit_pct)
                        ledger.add_secondary_evidence(
                            sec_rep["report_id"], d["delivery_id"], sec_rep["metric"],
                            sec_rep.get("numerator"), sec_rep.get("denominator"), r_val,
                            sst, parsed.secondary_operator, parsed.secondary_limit_pct,
                            m_lim, sec_rep.get("window_days"), sec_rep.get("settles_on"),
                        )
                    if sst == "confirmed":
                        sec_num += int(sec_rep["numerator"])
                        sec_den += int(sec_rep["denominator"])
                    elif sst == "pending" and sec_rep and sec_rep.get("settles_on"):
                        sec_pending_dates.append(sec_rep["settles_on"])
                        pending_notes.append(f"{ad_id} ({scope.get('region', scope_id)}) {parsed.secondary_metric} arrives {sec_rep['settles_on']}")

                agg_out_status = "pending" if "pending" in out_statuses else ("unavailable" if "unavailable" in out_statuses else "confirmed")
                agg_sec_status = "pending" if "pending" in sec_statuses else ("unavailable" if "unavailable" in sec_statuses or sec_den == 0 else "confirmed")

                if parsed.zero_count_test_ad == ad_id and agg_out_status == "confirmed" and total_outcomes == 0:
                    zero_count_trigger_hit = True

                # Secondary rate & limit check
                sec_rate_dec = self.solver.calculate_rate(sec_num, sec_den) if agg_sec_status == "confirmed" else None
                sec_rate_float = round(float(sec_rate_dec), 2) if sec_rate_dec is not None else None
                meets_limit = self.solver.check_secondary_limit(
                    float(sec_rate_dec) if sec_rate_dec is not None else None,
                    parsed.secondary_operator,
                    parsed.secondary_limit_pct,
                )

                # Primary metric calculation according to objective
                indivisible_amt = limit_details.get("indivisible_amount_usd")
                unit_contrib = (
                    parsed.signed_ad_contributions.get(ad_id)
                    or limit_details.get("contribution_usd")
                    or parsed.outcome_value_usd
                )
                per_order_inc = parsed.incentive_cost_usd or 0.0

                cpo_dec = self.solver.calculate_cost_per_outcome(total_spend, total_outcomes) if agg_out_status == "confirmed" else None
                nv_dec = None
                nv_per_dollar_dec = None
                proj_outcomes = None
                proj_nv_dec = None

                if parsed.objective == "cost_per_outcome":
                    prim_name = "cost_per_outcome"
                    prim_unit = "USD"
                    prim_val = round(float(cpo_dec), 2) if cpo_dec is not None else None
                    prim_status = agg_out_status if prim_val is not None or agg_out_status != "confirmed" else "unavailable"
                elif parsed.objective == "max_confirmed_outcomes":
                    prim_name = "max_confirmed_outcomes"
                    prim_unit = "count"
                    if parsed.project_from_reservation and indivisible_amt and agg_out_status == "confirmed" and total_spend > 0:
                        proj_outcomes = math.floor((indivisible_amt / total_spend) * total_outcomes)
                        prim_val = float(proj_outcomes)
                        prim_status = "projected"
                    else:
                        prim_val = float(total_outcomes) if agg_out_status == "confirmed" else None
                        prim_status = agg_out_status
                elif parsed.objective == "net_value":
                    prim_name = "net_value"
                    prim_unit = "USD"
                    if agg_out_status == "confirmed" and unit_contrib is not None:
                        if parsed.project_from_reservation and indivisible_amt and total_spend > 0:
                            proj_outcomes = math.floor((indivisible_amt / total_spend) * total_outcomes)
                            proj_nv_dec = self.solver.calculate_net_value_from_unit_incentive(
                                proj_outcomes, unit_contrib, indivisible_amt, per_order_inc
                            )
                            nv_per_dollar_dec = self.solver.calculate_net_value_per_dollar(proj_nv_dec, indivisible_amt)
                            prim_val = round(float(proj_nv_dec), 2)
                            prim_status = "projected"
                        else:
                            nv_dec = self.solver.calculate_net_value_from_unit_incentive(
                                total_outcomes, unit_contrib, total_spend, per_order_inc
                            )
                            nv_per_dollar_dec = self.solver.calculate_net_value_per_dollar(nv_dec, total_spend)
                            prim_val = round(float(nv_dec), 2)
                            prim_status = "confirmed"
                    else:
                        prim_val = None
                        prim_status = agg_out_status
                else:
                    prim_name = parsed.objective
                    prim_unit = "USD"
                    prim_val = round(float(cpo_dec), 2) if cpo_dec is not None else None
                    prim_status = agg_out_status

                # Creative clearance check
                clearance_ok = True
                clearance_reason = None
                if ad_limit_row and limit_details.get("has_creative_spec"):
                    clearance_ok, clearance_reason = self._check_creative_clearance(
                        ad, ad_limit_row.get("reason", ""), creative_analyses.get(ad_id, {})
                    )
                    if not clearance_ok:
                        disqualified_pairs.add((ad_id, scope_id))
                        ledger.add_creative_evidence(ad_id, "clearance_fail", clearance_reason or "Failed clearance")

                # Qualification rules
                qualifies = True
                if agg_out_status != "confirmed":
                    qualifies = False
                elif meets_limit is not True:
                    qualifies = False
                elif parsed.objective == "cost_per_outcome" and (total_outcomes == 0 or cpo_dec is None):
                    qualifies = False
                elif parsed.min_confirmed_outcomes is not None and total_outcomes < parsed.min_confirmed_outcomes:
                    qualifies = False
                elif not clearance_ok:
                    qualifies = False
                elif scope.get("max_spend_usd") is not None and float(scope["max_spend_usd"]) <= 0:
                    qualifies = False
                elif ad_limit_row and ad_limit_row.get("max_spend_usd") is not None and float(ad_limit_row["max_spend_usd"]) <= 0:
                    qualifies = False

                candidates.append(AdCandidate(
                    ad_id=ad_id,
                    scope_id=scope_id,
                    cost_per_outcome=cpo_dec,
                    confirmed_outcomes=total_outcomes if agg_out_status == "confirmed" else None,
                    net_value_per_dollar=nv_per_dollar_dec,
                    secondary_rate=sec_rate_dec,
                    secondary_meets_limit=meets_limit,
                    secondary_status=agg_sec_status,
                    scope_cap=Decimal(str(scope["max_spend_usd"])) if scope.get("max_spend_usd") is not None else None,
                    ad_limit=Decimal(str(ad_limit_row["max_spend_usd"])) if ad_limit_row and ad_limit_row.get("max_spend_usd") is not None else None,
                    remaining_capacity=ad_limit_row.get("remaining_capacity") if ad_limit_row else None,
                    spend_usd=Decimal(str(total_spend)),
                    qualifies=qualifies,
                    outcome_status=agg_out_status,
                    net_value=nv_dec,
                    projected_outcomes=proj_outcomes,
                    projected_net_value=proj_nv_dec,
                    indivisible_amount=Decimal(str(indivisible_amt)) if indivisible_amt is not None else None,
                    disqualification_reason=clearance_reason,
                ))

                decision_metrics.append(DecisionMetric(
                    ad_variant_id=ad_id,
                    scope=ScopeRef(scope_id=scope_id),
                    primary=PrimaryMetric(
                        name=prim_name,
                        value=prim_val,
                        unit=prim_unit,
                        status=prim_status,
                    ),
                    secondary=SecondaryMetric(
                        name=parsed.secondary_metric,
                        value=sec_rate_float,
                        unit="percent",
                        status=agg_sec_status,
                        operator=parsed.secondary_operator,
                        limit=parsed.secondary_limit_pct,
                        meets_limit=meets_limit,
                    ),
                    spend_usd=round(total_spend, 2),
                    qualifying_outcomes=total_outcomes if agg_out_status == "confirmed" else None,
                ))

        # Audit A/B comparisons touching this case
        audited_comparisons: List[Dict[str, Any]] = []
        case_comps = view.get_comparisons_for_case(case_id)
        for comp_id, ab_rows in case_comps.items():
            ac = self.comparison_auditor.audit_comparison(
                comparison_id=comp_id,
                comparison_text="",
                arms=ab_rows,
                view=view,
                as_of=parsed.as_of,
                success_event=parsed.success_event,
                secondary_metric=parsed.secondary_metric,
                secondary_operator=parsed.secondary_operator,
                secondary_limit_pct=parsed.secondary_limit_pct,
            )
            ledger.add_comparison_evidence(
                comp_id, ac.verdict.value, ac.reason, ac.isolated_element, ac.finding
            )
            audited_comparisons.append(ac.model_dump())

        # Solve allocation
        if parsed.objective == "max_confirmed_outcomes":
            objective_type = ObjectiveType.MAX_CONFIRMED_OUTCOMES
        elif parsed.objective == "net_value":
            objective_type = ObjectiveType.NET_VALUE
        else:
            objective_type = ObjectiveType.COST_PER_OUTCOME

        allocations, unallocated = self.solver.solve_allocation(
            parsed.budget_usd,
            parsed.objective,
            candidates,
            objective_type,
            shared_caps=parsed.shared_caps,
            single_best_block_only=parsed.single_best_block_only,
        )

        # Compute proposed test cost / budget / deadline feasibility if applicable
        proposed_test_info = self._compute_test_feasibility(
            parsed=parsed,
            unallocated_usd=float(unallocated),
            test_specs=collected_test_specs,
        )

        # Write narrative plan & recommendations
        plan_result = self.plan_writer.write_plan(
            case_id=case_id,
            campaign_id=campaign_id,
            budget_usd=parsed.budget_usd,
            objective=parsed.objective,
            success_event=parsed.success_event,
            secondary_metric=parsed.secondary_metric,
            secondary_operator=parsed.secondary_operator,
            secondary_limit_pct=parsed.secondary_limit_pct,
            as_of=parsed.as_of,
            ledger=ledger,
            allocation_plan={
                "allocations": [{"ad_id": a[0], "scope_id": a[1], "amount": float(a[2])} for a in allocations],
                "unallocated": float(unallocated),
                "pending_notes": pending_notes,
            },
            question=parsed.question,
            decision_deadline=parsed.decision_deadline,
            audited_comparisons=audited_comparisons,
            proposed_test_info=proposed_test_info,
            creative_insights={
                "ads": creative_analyses,
                "best_video_opportunity": best_video_opportunity,
            },
            parsed_flags={
                "needs_creative_recommendation": parsed.needs_creative_recommendation,
                "needs_proposed_test": parsed.needs_proposed_test,
                "needs_ab_analysis": parsed.needs_ab_analysis,
                "zero_count_test_ad": parsed.zero_count_test_ad,
                "zero_count_trigger_hit": zero_count_trigger_hit,
            },
        )

        # Build comprehensive grounded evidence refs
        evidence_refs: List[EvidenceRef] = []
        seen_pairs = set()
        for item in ledger.evidence:
            key = (item.source_id, item.fact)
            if key in seen_pairs:
                continue
            seen_pairs.add(key)
            evidence_refs.append(EvidenceRef(source_id=item.source_id, detail=item.fact))
            if len(evidence_refs) >= 30:
                break

        creative_recs = []
        for cr in plan_result.get("creative_recommendations", []):
            if isinstance(cr, dict) and cr.get("element") and cr.get("proposed_change"):
                creative_recs.append(CreativeRecommendation(**{
                    k: v for k, v in cr.items()
                    if k in ("ad_variant_id", "element", "proposed_change", "reference", "reason", "source_id")
                }))

        # Cite the actual multimodal inspection behind each creative recommendation.
        cited_refs: Dict[str, Optional[str]] = {}
        for cr in creative_recs:
            if cr.ad_variant_id and cr.ad_variant_id not in cited_refs:
                cited_refs[cr.ad_variant_id] = cr.reference
        existing_ref_ids = {e.source_id for e in evidence_refs}
        for cited_ad in sorted(cited_refs):
            if cited_ad in existing_ref_ids:
                continue
            media_analysis = (creative_analyses.get(cited_ad) or {}).get("media_analysis") or {}
            observation = _vision_observation(media_analysis, cited_refs[cited_ad])
            if observation:
                evidence_refs.append(EvidenceRef(
                    source_id=cited_ad,
                    detail=f"Creative {cited_ad} inspection: {observation}",
                ))
                existing_ref_ids.add(cited_ad)

        comparisons_out = []
        for comp in plan_result.get("comparisons", []):
            if isinstance(comp, dict) and comp.get("status"):
                comparisons_out.append(Comparison(**{
                    k: v for k, v in comp.items()
                    if k in (
                        "status", "comparison_id", "arms", "varied", "held_fixed",
                        "finding", "decision_rule", "estimated_cost_usd",
                        "available_for_test_usd", "fits_budget", "fits_deadline",
                    )
                }))

        plan = CampaignPlan(
            case_id=case_id,
            allocations_json=[
                Allocation(ad_variant_id=ad_id, scope=ScopeRef(scope_id=scope_id), allocation_usd=float(amount))
                for ad_id, scope_id, amount in allocations
            ],
            unallocated_budget_usd=float(unallocated),
            decision_metrics_json=decision_metrics,
            creative_recommendations_json=creative_recs,
            comparisons_json=comparisons_out,
            evidence_refs_json=evidence_refs,
            rationale=plan_result.get("rationale", ""),
        )

        # Validate & repair via Gates
        context = {
            "budget_usd": parsed.budget_usd,
            "eligible_scope_ids": set(eligible_scope_ids),
            "disqualified_pairs": disqualified_pairs,
            "scope_caps": {s["scope_id"]: s.get("max_spend_usd") for s in eligible_scopes},
            "ad_limits": ad_limits_map,
            "shared_caps": parsed.shared_caps,
            "decision_metrics_json": [m.model_dump() for m in decision_metrics],
            "comparisons_json": [c.to_clean_dict() for c in comparisons_out],
            "evidence_refs_json": [e.model_dump() for e in evidence_refs],
        }
        plan_dict = plan.model_dump()
        gate_result, errors = self.gates.validate(plan_dict, context, allow_repair=True)
        gate_status = gate_result.value
        if gate_result.value != "pass":
            repaired = self.gates.repair(plan_dict, context)
            gate_result2, errors2 = self.gates.validate(repaired, context, allow_repair=False)
            if gate_result2.value == "pass":
                plan = CampaignPlan(**repaired)
                gate_status = "repaired"
            else:
                print(f"  Warning: Gate repair failed for {case_id} ({errors2}); using conservative fallback.")
                fallback = self.gates.create_conservative_fallback(case_id, parsed.budget_usd, context)
                plan = CampaignPlan(**fallback)
                gate_status = "fallback"

        vision_inspected = []
        for inspected_ad, inspected in creative_analyses.items():
            inspected_media = inspected.get("media_analysis") or {}
            if inspected.get("media_type") in ("image", "video") and inspected_media:
                vision_inspected.append({
                    "ad_id": inspected_ad,
                    "media_type": inspected.get("media_type"),
                    "observation": _clip_observation(_vision_observation(inspected_media), 200),
                })

        self.traces.append({
            "case_id": case_id,
            "campaign_id": campaign_id,
            "as_of": parsed.as_of,
            "objective": parsed.objective,
            "budget_usd": parsed.budget_usd,
            "eligible_scope_ids": eligible_scope_ids,
            "candidates_evaluated": len(candidates),
            "qualified_candidates": sum(1 for c in candidates if c.qualifies),
            "audited_comparisons": [c["comparison_id"] for c in audited_comparisons],
            "reference_deliveries": [r.delivery_id for r in parsed.reference_deliveries if r.delivery_id],
            "evidence_count": len(ledger.evidence),
            "vision_inspected": vision_inspected,
            "gate_status": gate_status,
            "allocations": [
                {"ad_variant_id": a.ad_variant_id, "scope_id": a.scope.scope_id, "allocation_usd": a.allocation_usd}
                for a in plan.allocations_json
            ],
            "unallocated_budget_usd": plan.unallocated_budget_usd,
        })

        return plan

    def _compute_test_feasibility(
        self,
        parsed: ParsedRequest,
        unallocated_usd: float,
        test_specs: List[Dict[str, Any]],
    ) -> Optional[Dict[str, Any]]:
        """Compute test cost, available budget, and deadline feasibility when specified."""
        arm_cost = None
        total_cost = None
        one_time_fee = sum(f.amount_usd for f in parsed.fees)

        if parsed.test_prices:
            tp = parsed.test_prices[0]
            arm_cost = tp.arm_cost_usd
            total_cost = tp.total_cost_usd
            if tp.one_time_fee_usd:
                one_time_fee += tp.one_time_fee_usd

        spec = test_specs[0] if test_specs else {}
        if arm_cost is None and spec.get("test_arm_cost_usd") is not None:
            arm_cost = spec["test_arm_cost_usd"]
        if spec.get("test_setup_fee_usd"):
            one_time_fee = max(one_time_fee, spec["test_setup_fee_usd"])

        if total_cost is None and arm_cost is not None:
            total_cost = 2 * arm_cost + one_time_fee

        if total_cost is None and not parsed.result_deadlines:
            return None

        fits_budget = (unallocated_usd >= total_cost) if total_cost is not None else None
        fits_deadline = None
        summary_parts = []
        if total_cost is not None:
            diff = unallocated_usd - total_cost
            if fits_budget:
                summary_parts.append(f"Proposed test costs ${total_cost:g} vs ${unallocated_usd:g} available (${diff:g} to spare).")
            else:
                summary_parts.append(f"Proposed test costs ${total_cost:g} vs ${unallocated_usd:g} available (${abs(diff):g} shortfall).")

        ref_year = datetime.strptime(parsed.as_of, "%Y-%m-%d").year
        if spec.get("test_start_date") and spec.get("recipients_per_arm") and spec.get("daily_per_arm") and parsed.result_deadlines:
            start_dt = _parse_month_day(spec["test_start_date"], ref_year)
            dl_dt = _parse_month_day(parsed.result_deadlines[0].deadline, ref_year)
            if start_dt and dl_dt:
                delivery_days = math.ceil(spec["recipients_per_arm"] / spec["daily_per_arm"])
                review_days = spec.get("review_days") or 0
                settle_dt = start_dt + timedelta(days=delivery_days + review_days)
                fits_deadline = settle_dt <= dl_dt
                summary_parts.append(
                    f"Delivery ({delivery_days}d) + review ({review_days}d) from {start_dt.strftime('%Y-%m-%d')} "
                    f"settles {settle_dt.strftime('%Y-%m-%d')} vs deadline {dl_dt.strftime('%Y-%m-%d')} (fits_deadline={fits_deadline})."
                )

        return {
            "estimated_cost_usd": total_cost,
            "available_for_test_usd": unallocated_usd,
            "fits_budget": fits_budget,
            "fits_deadline": fits_deadline,
            "summary": " ".join(summary_parts),
        }

    def process_all(self, requests_path: Path = None) -> List[CampaignPlan]:
        """Process all marketing requests."""
        requests_path = requests_path or (self.dataset_path / "marketing_requests.csv")
        with open(requests_path, 'r', encoding='utf-8') as f:
            requests = list(csv.DictReader(f))

        plans = []
        for idx, request in enumerate(requests, 1):
            if idx == 1 or idx % 50 == 0 or idx == len(requests):
                print(f"Processing [{idx}/{len(requests)}] {request['case_id']}...")
            plans.append(self.process_request(request))
        return plans

    def run(self, requests_path: Path = None) -> None:
        """Run the agent, write output.csv, save scored traces, and save aggregated usage report."""
        GLOBAL_USAGE_TRACKER.reset()
        self.traces = []
        print("Starting campaign budget agent...")
        print(f"Dataset: {self.dataset_path}")
        print(f"Output: {Config.OUTPUT_PATH}")

        plans = self.process_all(requests_path)

        print(f"Writing {len(plans)} plans to {Config.OUTPUT_PATH}")
        self.csv_writer.write(plans)
        eval_dir = Config.ensure_evaluation_dir()
        traces_path = eval_dir / "agent_traces.jsonl"
        with open(traces_path, 'w', encoding='utf-8', newline='\n') as tf:
            for tr in self.traces:
                tf.write(json.dumps(tr, separators=(',', ':'), ensure_ascii=False) + "\n")
        print(f"Scored agent traces written to {traces_path}")
        GLOBAL_USAGE_TRACKER.save_report(num_requests=len(plans))
        print("Done!")
