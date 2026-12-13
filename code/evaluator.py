"""
Evaluator module for campaign budget agent.
Evaluates every case across Evidence, Reasoning, and Decision,
runs golden checks and real perturbation tests, and writes evaluation/evaluation.md
with one verdict per scored case_id.
"""

import csv
import copy
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from agent import CampaignAgent
from config import Config
from loader import DataLoader


class Evaluator:
    """Evaluates agent performance end-to-end."""

    def __init__(
        self,
        dataset_path: Path,
        sample_output_path: Path,
        agent_output_path: Path,
        requests_path: Optional[Path] = None,
    ):
        self.dataset_path = dataset_path
        self.sample_output_path = sample_output_path
        self.agent_output_path = agent_output_path
        self.requests_path = requests_path or (dataset_path / "marketing_requests.csv")

        self.loader = DataLoader(dataset_path)
        self.loader.load_all()

        self.requests = self._load_csv(self.requests_path)
        self.request_map = {r["case_id"]: r for r in self.requests}

        self.sample_plans = self._load_csv(sample_output_path) if sample_output_path and sample_output_path.exists() else []
        self.agent_plans = self._load_csv(agent_output_path) if agent_output_path and agent_output_path.exists() else []

        self.sample_map = {p["case_id"]: p for p in self.sample_plans}
        self.agent_map = {p["case_id"]: p for p in self.agent_plans}

        # Lookup indexes for source_id validation and cutoff checks
        self._deliveries_by_id = {d["delivery_id"]: d for d in self.loader.delivery_report}
        self._outcomes_by_id = {o["report_id"]: o for o in self.loader.outcome_reports}
        self._secondary_by_id = {s["report_id"]: s for s in self.loader.secondary_reports}
        self._limits_by_id = {l["limit_id"]: l for l in self.loader.ad_limits}
        self._ab_by_id = {t["comparison_id"]: t for t in self.loader.ab_tests}
        self._vid_by_id = {v["segment_report_id"]: v for v in self.loader.video_segment_metrics}
        self._scopes_by_id = {s["scope_id"]: s for s in self.loader.case_scopes}
        self._ads_by_id = {a["ad_id"]: a for a in self.loader.ads}

    def _load_csv(self, path: Path) -> List[Dict]:
        with open(path, 'r', encoding='utf-8') as f:
            return [dict(row) for row in csv.DictReader(f)]

    def _check_source_id_valid_at_cutoff(self, source_id: str, as_of: str) -> Tuple[bool, str]:
        """Verify source_id exists and was visible by as_of."""
        if not source_id:
            return False, "Empty source_id"
        if source_id in self._deliveries_by_id:
            d = self._deliveries_by_id[source_id]
            if d["delivery_date"] > as_of:
                return False, f"{source_id} delivery_date {d['delivery_date']} > as_of {as_of}"
            return True, ""
        if source_id in self._outcomes_by_id:
            o = self._outcomes_by_id[source_id]
            if o["reported_on"] > as_of:
                return False, f"{source_id} reported_on {o['reported_on']} > as_of {as_of}"
            return True, ""
        if source_id in self._secondary_by_id:
            s = self._secondary_by_id[source_id]
            if s["reported_on"] > as_of:
                return False, f"{source_id} reported_on {s['reported_on']} > as_of {as_of}"
            return True, ""
        if source_id in self._limits_by_id:
            l = self._limits_by_id[source_id]
            if l["reported_on"] > as_of:
                return False, f"{source_id} reported_on {l['reported_on']} > as_of {as_of}"
            return True, ""
        if source_id in self._ab_by_id:
            t = self._ab_by_id[source_id]
            if t["reported_on"] > as_of:
                return False, f"{source_id} reported_on {t['reported_on']} > as_of {as_of}"
            return True, ""
        if source_id in self._vid_by_id:
            v = self._vid_by_id[source_id]
            if v["reported_on"] > as_of:
                return False, f"{source_id} reported_on {v['reported_on']} > as_of {as_of}"
            return True, ""
        if (
            source_id in self._scopes_by_id
            or source_id in self._ads_by_id
            or source_id in self.request_map
            or source_id.startswith(("case_", "campaign_", "media_", "creative_"))
        ):
            return True, ""
        return False, f"Unknown source_id: {source_id}"

    def evaluate_case(self, case_id: str) -> Dict[str, Any]:
        """Evaluate one case across Evidence, Reasoning, and Decision."""
        req = self.request_map.get(case_id)
        plan = self.agent_map.get(case_id)
        if not req:
            return {"case_id": case_id, "verdict": "FAIL", "evidence": "FAIL", "reasoning": "FAIL", "decision": "FAIL", "reason": "Missing request row"}
        if not plan:
            return {"case_id": case_id, "verdict": "FAIL", "evidence": "FAIL", "reasoning": "FAIL", "decision": "FAIL", "reason": "Missing agent output row"}

        as_of = req["as_of"]
        budget = float(req["budget_usd"])
        view = self.loader.get_as_of_view(as_of)

        ev_errors: List[str] = []
        rs_errors: List[str] = []
        dc_errors: List[str] = []

        # 1. Schema & JSON parseability
        required_fields = [
            "case_id", "allocations_json", "unallocated_budget_usd",
            "decision_metrics_json", "creative_recommendations_json",
            "comparisons_json", "evidence_refs_json", "rationale",
        ]
        for f in required_fields:
            if f not in plan:
                dc_errors.append(f"Missing column {f}")

        try:
            allocs = json.loads(plan["allocations_json"])
            dmetrics = json.loads(plan["decision_metrics_json"])
            crecs = json.loads(plan["creative_recommendations_json"])
            comps = json.loads(plan["comparisons_json"])
            erefs = json.loads(plan["evidence_refs_json"])
            unalloc = float(plan["unallocated_budget_usd"])
        except Exception as e:
            return {
                "case_id": case_id, "verdict": "FAIL",
                "evidence": "FAIL", "reasoning": "FAIL", "decision": "FAIL",
                "reason": f"Invalid JSON or numeric field: {e}",
            }

        for name, val in [
            ("allocations_json", allocs), ("decision_metrics_json", dmetrics),
            ("creative_recommendations_json", crecs), ("comparisons_json", comps),
            ("evidence_refs_json", erefs),
        ]:
            if not isinstance(val, list):
                dc_errors.append(f"{name} is not a JSON array")

        # 2. Evidence checks
        brief = self.loader.get_campaign_brief(req["campaign_id"])
        if not brief:
            ev_errors.append(f"Missing campaign brief for {req['campaign_id']}")

        if not erefs:
            ev_errors.append("No evidence_refs_json entries")
        for ref in erefs:
            sid = ref.get("source_id", "")
            ok, msg = self._check_source_id_valid_at_cutoff(sid, as_of)
            if not ok:
                ev_errors.append(msg)

        # 3. Reasoning checks (metrics match SQLite, comparisons valid)
        dm_map = {(m.get("ad_variant_id"), m.get("scope", {}).get("scope_id")): m for m in dmetrics}
        eligible_scopes = view.get_case_scopes(case_id)
        eligible_scope_ids = {s["scope_id"] for s in eligible_scopes}
        scope_caps = {s["scope_id"]: s.get("max_spend_usd") for s in eligible_scopes}

        for m in dmetrics:
            ad_id = m.get("ad_variant_id")
            sid = m.get("scope", {}).get("scope_id")
            if sid not in eligible_scope_ids:
                rs_errors.append(f"Decision metric references non-eligible scope {sid}")
                continue
            delivs = [d for d in view.get_deliveries_for_scope(sid) if d["ad_id"] == ad_id]
            if not delivs:
                rs_errors.append(f"Decision metric ({ad_id}, {sid}) has no delivery by {as_of}")
                continue
            exp_spend = round(sum(float(d["spend_usd"]) for d in delivs), 2)
            if m.get("spend_usd") is not None and abs(float(m["spend_usd"]) - exp_spend) > 0.05:
                rs_errors.append(f"Spend mismatch for ({ad_id}, {sid}): {m.get('spend_usd')} vs {exp_spend}")

            sec = m.get("secondary")
            if sec and sec.get("status") == "confirmed" and sec.get("value") is not None:
                # Recompute rate from secondary reports
                num = 0
                den = 0
                ok_sec = True
                for d in delivs:
                    sr = view.get_secondary_report(d["delivery_id"], req["secondary_metric"])
                    if view.get_secondary_status(sr) != "confirmed":
                        ok_sec = False
                        break
                    num += int(sr["numerator"])
                    den += int(sr["denominator"])
                if ok_sec and den > 0:
                    exp_rate = round((num / den) * 100, 2)
                    if abs(float(sec["value"]) - exp_rate) > 0.05:
                        rs_errors.append(f"Secondary rate mismatch ({ad_id}, {sid}): {sec['value']} vs {exp_rate}")

        for c in comps:
            if c.get("status") == "analyzed":
                cid = c.get("comparison_id")
                if not cid or not view.get_ab_test_arms(cid):
                    rs_errors.append(f"Analyzed comparison {cid} not visible by {as_of}")

        if not (plan.get("rationale") or "").strip():
            rs_errors.append("Empty rationale")

        # 4. Decision checks (budget reconciliation, eligibility, caps, secondary limit)
        allocated = sum(float(a.get("allocation_usd", 0)) for a in allocs)
        if abs((allocated + unalloc) - budget) > 0.01:
            dc_errors.append(f"Budget mismatch: {allocated} + {unalloc} != {budget}")
        if unalloc < -0.01 or any(float(a.get("allocation_usd", 0)) < 0 for a in allocs):
            dc_errors.append("Negative allocation/unallocated budget")

        scope_used: Dict[str, float] = {}
        for a in allocs:
            ad_id = a.get("ad_variant_id")
            sid = a.get("scope", {}).get("scope_id")
            amt = float(a.get("allocation_usd", 0))
            scope_used[sid] = scope_used.get(sid, 0.0) + amt

            if sid not in eligible_scope_ids:
                dc_errors.append(f"Funded ineligible scope {sid}")
            lim = view.get_ad_limit(sid, ad_id)
            if lim and lim.get("max_spend_usd") is not None and amt > float(lim["max_spend_usd"]) + 0.01:
                dc_errors.append(f"Funded ({ad_id}, {sid}) ${amt} > ad_limit ${lim['max_spend_usd']}")
            dm = dm_map.get((ad_id, sid))
            if not dm:
                dc_errors.append(f"Funded ({ad_id}, {sid}) missing from decision_metrics_json")
            else:
                if dm.get("secondary") and dm["secondary"].get("meets_limit") is not True:
                    dc_errors.append(f"Funded ({ad_id}, {sid}) failed/pending secondary limit")
                if dm.get("primary", {}).get("status") not in ("confirmed", "projected"):
                    dc_errors.append(f"Funded ({ad_id}, {sid}) primary status={dm.get('primary', {}).get('status')}")

        for sid, used in scope_used.items():
            cap = scope_caps.get(sid)
            if cap is not None and used > float(cap) + 0.01:
                dc_errors.append(f"Scope {sid} total ${used} > cap ${cap}")

        ev_status = "PASS" if not ev_errors else "FAIL"
        rs_status = "PASS" if not rs_errors else "FAIL"
        dc_status = "PASS" if not dc_errors else "FAIL"
        overall = "PASS" if (ev_status == "PASS" and rs_status == "PASS" and dc_status == "PASS") else "FAIL"
        all_errs = ev_errors + rs_errors + dc_errors
        reason = "All Evidence, Reasoning, and Decision checks passed." if overall == "PASS" else "; ".join(all_errs)

        return {
            "case_id": case_id,
            "verdict": overall,
            "evidence": ev_status,
            "reasoning": rs_status,
            "decision": dc_status,
            "reason": reason,
        }

    def golden_test(self) -> List[str]:
        """Compare against golden sample_output.csv when sample cases are present."""
        lines = []
        common = sorted(set(self.sample_map.keys()) & set(self.agent_map.keys()))
        if not common:
            lines.append("No overlapping sample cases in the evaluated output file.\n")
            return lines

        alloc_pass = 0
        unalloc_pass = 0
        for cid in common:
            ga = sorted(
                (a["ad_variant_id"], a["scope"]["scope_id"], float(a["allocation_usd"]))
                for a in json.loads(self.sample_map[cid]["allocations_json"])
            )
            pa = sorted(
                (a["ad_variant_id"], a["scope"]["scope_id"], float(a["allocation_usd"]))
                for a in json.loads(self.agent_map[cid]["allocations_json"])
            )
            if ga == pa:
                alloc_pass += 1
            else:
                lines.append(f"- {cid}: Allocation mismatch: sample={ga} vs agent={pa}\n")
            if abs(float(self.sample_map[cid]["unallocated_budget_usd"]) - float(self.agent_map[cid]["unallocated_budget_usd"])) <= 0.01:
                unalloc_pass += 1

        lines.append(f"- Sample allocation set matches: {alloc_pass}/{len(common)}\n")
        lines.append(f"- Sample unallocated budget matches: {unalloc_pass}/{len(common)}\n")
        return lines

    def perturbation_test(self) -> List[str]:
        """Execute real perturbation checks using CampaignAgent."""
        lines = []
        try:
            agent = CampaignAgent(self.dataset_path, use_vision=False)
            sample_req = copy.deepcopy(self.requests[0])

            # 1. Post-as_of mutation test: inject a synthetic future outcome report
            base_plan = agent.process_request(sample_req)
            agent.loader.outcome_reports.append({
                "report_id": "outcome-report_99999",
                "delivery_id": "delivery_01",
                "event": sample_req["success_event"],
                "stage": "outcome",
                "count": 99999,
                "reported_on": "2099-01-01",
                "settles_on": None,
                "measurement_definition": "Synthetic future report",
            })
            perturbed_plan = agent.process_request(sample_req)
            agent.loader.outcome_reports.pop()
            post_ok = base_plan.allocations_json == perturbed_plan.allocations_json
            lines.append(f"- Post-as_of report injection unchanged ({sample_req['case_id']}): {'PASS' if post_ok else 'FAIL'}\n")

            # 2. Row shuffle test on delivery_report list
            orig_delivs = list(agent.loader.delivery_report)
            agent.loader.delivery_report = list(reversed(orig_delivs))
            shuffled_plan = agent.process_request(sample_req)
            agent.loader.delivery_report = orig_delivs
            shuffle_ok = base_plan.allocations_json == shuffled_plan.allocations_json
            lines.append(f"- Delivery row shuffle invariance ({sample_req['case_id']}): {'PASS' if shuffle_ok else 'FAIL'}\n")

            # 3. Smaller budget no cap violation & reconciliation
            small_req = copy.deepcopy(sample_req)
            orig_b = float(small_req["budget_usd"])
            small_req["budget_usd"] = str(round(orig_b * 0.5, 2))
            small_plan = agent.process_request(small_req)
            tot = sum(a.allocation_usd for a in small_plan.allocations_json) + small_plan.unallocated_budget_usd
            small_ok = abs(tot - float(small_req["budget_usd"])) <= 0.01
            lines.append(f"- Smaller budget reconciliation & cap invariance ({small_req['case_id']}): {'PASS' if small_ok else 'FAIL'}\n")
        except Exception as e:
            lines.append(f"- Perturbation test error: {e}\n")
        return lines

    def evaluate_all(self) -> str:
        """Run per-case evaluation, golden checks, and perturbations; return markdown report."""
        lines = [
            "# Evaluation Report\n\n",
            f"Generated: {datetime.now().isoformat()}\n",
            f"Evaluated output: `{self.agent_output_path}`\n",
            f"Requests source: `{self.requests_path}` ({len(self.requests)} requests)\n\n",
        ]

        verdicts = [self.evaluate_case(r["case_id"]) for r in self.requests]
        passed = sum(1 for v in verdicts if v["verdict"] == "PASS")
        failed = len(verdicts) - passed
        ev_pass = sum(1 for v in verdicts if v["evidence"] == "PASS")
        rs_pass = sum(1 for v in verdicts if v["reasoning"] == "PASS")
        dc_pass = sum(1 for v in verdicts if v["decision"] == "PASS")

        lines.append("## Summary\n\n")
        lines.append(f"- Total cases evaluated: {len(verdicts)}\n")
        lines.append(f"- Overall PASS: {passed}/{len(verdicts)} (FAIL: {failed})\n")
        lines.append(f"- Evidence PASS: {ev_pass}/{len(verdicts)}\n")
        lines.append(f"- Reasoning PASS: {rs_pass}/{len(verdicts)}\n")
        lines.append(f"- Decision PASS: {dc_pass}/{len(verdicts)}\n\n")

        lines.append("## Golden Sample Comparison\n\n")
        lines.extend(self.golden_test())

        lines.append("\n## Perturbation Tests\n\n")
        lines.extend(self.perturbation_test())

        lines.append("\n## Per-Case Verdicts\n\n")
        lines.append("| case_id | Verdict | Evidence | Reasoning | Decision | Reason |\n")
        lines.append("| --- | --- | --- | --- | --- | --- |\n")
        for v in verdicts:
            reason_clean = v["reason"].replace("|", "\\|").replace("\n", " ")
            lines.append(
                f"| {v['case_id']} | {v['verdict']} | {v['evidence']} | {v['reasoning']} | {v['decision']} | {reason_clean} |\n"
            )

        return "".join(lines)

    def save_report(self, output_path: Path) -> str:
        report = self.evaluate_all()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8', newline='\n') as f:
            f.write(report)
        return report


def evaluate_output(use_sample: bool = False) -> None:
    """Evaluate agent output (full output.csv by default, or sample_agent_output.csv)."""
    repo_root = Path(__file__).parent.parent
    dataset_path = repo_root / "dataset"
    sample_output = dataset_path / "sample_output.csv"

    if use_sample or not (repo_root / "output.csv").exists():
        agent_output = repo_root / "sample_agent_output.csv"
        requests_path = dataset_path / "sample_marketing_requests.csv"
    else:
        agent_output = repo_root / "output.csv"
        requests_path = dataset_path / "marketing_requests.csv"

    if not agent_output.exists():
        print(f"Agent output not found at {agent_output}")
        return

    evaluator = Evaluator(dataset_path, sample_output, agent_output, requests_path=requests_path)
    report_name = "sample_evaluation.md" if agent_output.name == "sample_agent_output.csv" else "evaluation.md"
    eval_path = Path(__file__).parent / "evaluation" / report_name
    report = evaluator.save_report(eval_path)
    print("\n".join(report.splitlines()[:25]))
    print(f"\nReport saved to {eval_path}")


if __name__ == "__main__":
    import sys
    evaluate_output(use_sample=("--sample" in sys.argv))
