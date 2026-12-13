"""
Loader module for campaign budget agent.
Reads SQLite databases, CSV files, and campaign briefs.
Provides an as_of view for all data with indexed lookups.
"""

import sqlite3
import csv
import re
from pathlib import Path
from typing import Dict, List, Optional, Any
from datetime import datetime
from collections import defaultdict


def _id_num(id_str: Optional[str]) -> int:
    """Extract trailing integer from an ID string for deterministic tie-breaking."""
    if not id_str:
        return 0
    m = re.search(r"(\d+)$", id_str)
    return int(m.group(1)) if m else 0


class DataLoader:
    """Loads all data sources and provides as_of filtered views."""

    def __init__(self, dataset_path: Path):
        self.dataset_path = dataset_path
        self.marketing_requests: List[Dict] = []
        self.sample_marketing_requests: List[Dict] = []
        self.campaign_briefs: Dict[str, str] = {}
        self.campaign_briefs_by_id: Dict[str, str] = {}
        self.case_scopes: List[Dict] = []
        self.ads: List[Dict] = []
        self.delivery_report: List[Dict] = []
        self.outcome_reports: List[Dict] = []
        self.secondary_reports: List[Dict] = []
        self.ad_limits: List[Dict] = []
        self.ab_tests: List[Dict] = []
        self.video_segment_metrics: List[Dict] = []

    def load_all(self) -> None:
        """Load all data sources."""
        self._load_marketing_requests()
        self._load_campaign_briefs()
        self._load_sqlite_data()

    def _load_marketing_requests(self) -> None:
        """Load marketing requests CSVs."""
        path = self.dataset_path / "marketing_requests.csv"
        if path.exists():
            with open(path, 'r', encoding='utf-8') as f:
                self.marketing_requests = [dict(row) for row in csv.DictReader(f)]

        sample_path = self.dataset_path / "sample_marketing_requests.csv"
        if sample_path.exists():
            with open(sample_path, 'r', encoding='utf-8') as f:
                self.sample_marketing_requests = [dict(row) for row in csv.DictReader(f)]

    def _load_campaign_briefs(self) -> None:
        """Load all campaign brief markdown files and index by both stem and Campaign ID."""
        briefs_path = self.dataset_path / "campaign_briefs"
        for brief_file in briefs_path.glob("*.md"):
            stem_key = brief_file.stem.replace("-", "_")
            with open(brief_file, 'r', encoding='utf-8') as f:
                text = f.read()
            self.campaign_briefs[stem_key] = text

            # Also extract explicit Campaign ID (`campaign_XX`) from markdown body
            m = re.search(r"Campaign ID\*\*?\s*`?(campaign_\d+)`?", text, re.IGNORECASE)
            if m:
                cid = m.group(1)
                self.campaign_briefs_by_id[cid] = text
                self.campaign_briefs[cid] = text

    def _load_sqlite_data(self) -> None:
        """Load all SQLite databases."""
        self.case_scopes = self._load_sqlite_table("case_scopes.sqlite", "case_scopes")
        self.ads = self._load_sqlite_table("ads.sqlite", "ads")
        self.delivery_report = self._load_sqlite_table("delivery_report.sqlite", "delivery_report")
        self.outcome_reports = self._load_sqlite_table("outcome_reports.sqlite", "outcome_reports")
        self.secondary_reports = self._load_sqlite_table("secondary_reports.sqlite", "secondary_reports")
        self.ad_limits = self._load_sqlite_table("ad_limits.sqlite", "ad_limits")
        self.ab_tests = self._load_sqlite_table("ab_tests.sqlite", "ab_tests")
        self.video_segment_metrics = self._load_sqlite_table("video_segment_metrics.sqlite", "video_segment_metrics")

    def _load_sqlite_table(self, db_name: str, table_name: str) -> List[Dict]:
        """Load a table from SQLite database."""
        db_path = self.dataset_path / db_name
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute(f"SELECT * FROM {table_name}")
        rows = [dict(row) for row in cursor.fetchall()]
        conn.close()
        return rows

    def get_campaign_brief(self, campaign_id: str) -> str:
        """Get campaign brief text by campaign_id."""
        return self.campaign_briefs_by_id.get(campaign_id) or self.campaign_briefs.get(campaign_id, "")

    def get_as_of_view(self, as_of: str) -> "AsOfView":
        """Get a view of data filtered by as_of date."""
        return AsOfView(
            as_of=as_of,
            case_scopes=self.case_scopes,
            ads=self.ads,
            delivery_report=self.delivery_report,
            outcome_reports=self.outcome_reports,
            secondary_reports=self.secondary_reports,
            ad_limits=self.ad_limits,
            ab_tests=self.ab_tests,
            video_segment_metrics=self.video_segment_metrics,
        )


class AsOfView:
    """Provides data filtered by as_of date with latest revisions and O(1) indexed lookups."""

    def __init__(
        self,
        as_of: str,
        case_scopes: List[Dict],
        ads: List[Dict],
        delivery_report: List[Dict],
        outcome_reports: List[Dict],
        secondary_reports: List[Dict],
        ad_limits: List[Dict],
        ab_tests: List[Dict],
        video_segment_metrics: List[Dict],
    ):
        self.as_of = as_of
        self.as_of_dt = self._parse_date(as_of)

        # Case scopes: keep eligible=1 for allocation, plus full index for reference/audit
        self.all_case_scopes = case_scopes
        self.case_scopes = [s for s in case_scopes if s.get('eligible') == 1]
        self._scopes_by_id: Dict[str, Dict] = {s['scope_id']: s for s in case_scopes}
        self._eligible_scopes_by_case: Dict[str, List[Dict]] = defaultdict(list)
        self._all_scopes_by_case: Dict[str, List[Dict]] = defaultdict(list)
        for s in case_scopes:
            cid = s.get('case_id')
            if cid:
                self._all_scopes_by_case[cid].append(s)
                if s.get('eligible') == 1:
                    self._eligible_scopes_by_case[cid].append(s)

        # Ads are static
        self.ads = ads
        self._ads_by_id: Dict[str, Dict] = {a['ad_id']: a for a in ads}
        self._ads_by_campaign: Dict[str, List[Dict]] = defaultdict(list)
        for a in ads:
            if a.get('campaign_id'):
                self._ads_by_campaign[a['campaign_id']].append(a)

        # Delivery report: filter by delivery_date <= as_of
        self.delivery_report = [
            d for d in delivery_report
            if self._parse_date(d['delivery_date']) <= self.as_of_dt
        ]
        self._deliveries_by_id: Dict[str, Dict] = {d['delivery_id']: d for d in self.delivery_report}
        self._deliveries_by_scope: Dict[str, List[Dict]] = defaultdict(list)
        self._deliveries_by_ad: Dict[str, List[Dict]] = defaultdict(list)
        for d in self.delivery_report:
            self._deliveries_by_scope[d['scope_id']].append(d)
            self._deliveries_by_ad[d['ad_id']].append(d)

        # Outcome reports: filter reported_on <= as_of, latest revision per (delivery_id, event)
        filtered_outcomes = [
            o for o in outcome_reports
            if self._parse_date(o['reported_on']) <= self.as_of_dt
        ]
        self.outcome_reports = self._get_latest_by_key(
            filtered_outcomes, ['delivery_id', 'event'], id_field='report_id'
        )
        self._outcomes_by_delivery_event: Dict[tuple, Dict] = {
            (o['delivery_id'], o['event']): o for o in self.outcome_reports
        }
        self._outcomes_by_delivery: Dict[str, List[Dict]] = defaultdict(list)
        for o in self.outcome_reports:
            self._outcomes_by_delivery[o['delivery_id']].append(o)

        # Secondary reports: filter reported_on <= as_of, latest revision per (delivery_id, metric)
        filtered_secondary = [
            s for s in secondary_reports
            if self._parse_date(s['reported_on']) <= self.as_of_dt
        ]
        self.secondary_reports = self._get_latest_by_key(
            filtered_secondary, ['delivery_id', 'metric'], id_field='report_id'
        )
        self._secondary_by_delivery_metric: Dict[tuple, Dict] = {
            (s['delivery_id'], s['metric']): s for s in self.secondary_reports
        }
        self._secondary_by_delivery: Dict[str, List[Dict]] = defaultdict(list)
        for s in self.secondary_reports:
            self._secondary_by_delivery[s['delivery_id']].append(s)

        # Ad limits:
        # Visible records have reported_on <= as_of.
        # Active limits also require effective_on <= as_of.
        visible_limits = [
            l for l in ad_limits
            if self._parse_date(l['reported_on']) <= self.as_of_dt
        ]
        self._visible_limits_by_scope_ad: Dict[tuple, List[Dict]] = defaultdict(list)
        self._visible_limits_by_scope: Dict[str, List[Dict]] = defaultdict(list)
        for l in visible_limits:
            self._visible_limits_by_scope_ad[(l['scope_id'], l['ad_id'])].append(l)
            self._visible_limits_by_scope[l['scope_id']].append(l)

        active_limits = [
            l for l in visible_limits
            if self._parse_date(l['effective_on']) <= self.as_of_dt
        ]
        self.ad_limits = self._get_latest_limit_by_key(active_limits)
        self._active_limit_by_scope_ad: Dict[tuple, Dict] = {
            (l['scope_id'], l['ad_id']): l for l in self.ad_limits
        }

        # AB tests: filter by reported_on <= as_of
        self.ab_tests = [
            t for t in ab_tests
            if self._parse_date(t['reported_on']) <= self.as_of_dt
        ]
        self._ab_by_comparison: Dict[str, List[Dict]] = defaultdict(list)
        self._ab_by_delivery: Dict[str, List[Dict]] = defaultdict(list)
        for t in self.ab_tests:
            self._ab_by_comparison[t['comparison_id']].append(t)
            self._ab_by_delivery[t['delivery_id']].append(t)

        # Video segment metrics: filter by reported_on <= as_of
        self.video_segment_metrics = [
            v for v in video_segment_metrics
            if self._parse_date(v['reported_on']) <= self.as_of_dt
        ]
        self._video_segments_by_delivery: Dict[str, List[Dict]] = defaultdict(list)
        for v in self.video_segment_metrics:
            self._video_segments_by_delivery[v['delivery_id']].append(v)

    def _parse_date(self, date_str: str) -> datetime:
        """Parse date string to datetime."""
        return datetime.strptime(date_str, "%Y-%m-%d")

    def _get_latest_by_key(
        self, records: List[Dict], keys: List[str], id_field: str = "report_id"
    ) -> List[Dict]:
        """Get latest record per key combination based on (reported_on, numeric ID)."""
        key_to_record: Dict[tuple, Dict] = {}
        for record in records:
            key = tuple(record[k] for k in keys)
            if key not in key_to_record:
                key_to_record[key] = record
            else:
                existing = key_to_record[key]
                rec_sort = (self._parse_date(record['reported_on']), _id_num(record.get(id_field)))
                ex_sort = (self._parse_date(existing['reported_on']), _id_num(existing.get(id_field)))
                if rec_sort > ex_sort:
                    key_to_record[key] = record
        return list(key_to_record.values())

    def _get_latest_limit_by_key(self, records: List[Dict]) -> List[Dict]:
        """Get latest active ad_limit per (scope_id, ad_id) by (effective_on, reported_on, limit_id)."""
        key_to_record: Dict[tuple, Dict] = {}
        for record in records:
            key = (record['scope_id'], record['ad_id'])
            rec_sort = (
                self._parse_date(record['effective_on']),
                self._parse_date(record['reported_on']),
                _id_num(record.get('limit_id')),
            )
            if key not in key_to_record:
                key_to_record[key] = record
            else:
                existing = key_to_record[key]
                ex_sort = (
                    self._parse_date(existing['effective_on']),
                    self._parse_date(existing['reported_on']),
                    _id_num(existing.get('limit_id')),
                )
                if rec_sort > ex_sort:
                    key_to_record[key] = record
        return list(key_to_record.values())

    def is_report_settled(self, report: Optional[Dict]) -> bool:
        """Return True if report is settled by as_of (settles_on is None or <= as_of)."""
        if not report:
            return False
        settles_on = report.get('settles_on')
        if not settles_on:
            return True
        return self._parse_date(settles_on) <= self.as_of_dt

    def get_outcome_status(self, report: Optional[Dict]) -> str:
        """Determine status ('confirmed', 'pending', 'unavailable') for an outcome report."""
        if not report:
            return "unavailable"
        if not self.is_report_settled(report):
            return "pending"
        if report.get('count') is None:
            return "pending" if report.get('settles_on') else "unavailable"
        return "confirmed"

    def get_secondary_status(self, report: Optional[Dict]) -> str:
        """Determine status ('confirmed', 'pending', 'unavailable') for a secondary report."""
        if not report:
            return "unavailable"
        if not self.is_report_settled(report):
            return "pending"
        num = report.get('numerator')
        den = report.get('denominator')
        if num is None or den is None:
            return "pending" if report.get('settles_on') else "unavailable"
        if den == 0:
            return "unavailable"
        return "confirmed"

    def get_case_scopes(self, case_id: str) -> List[Dict]:
        """Get eligible scopes for a case."""
        return list(self._eligible_scopes_by_case.get(case_id, []))

    def get_all_case_scopes(self, case_id: str) -> List[Dict]:
        """Get all scopes (eligible and ineligible) for a case."""
        return list(self._all_scopes_by_case.get(case_id, []))

    def get_scope(self, scope_id: str) -> Optional[Dict]:
        """Get scope by ID (including ineligible or peer scopes)."""
        return self._scopes_by_id.get(scope_id)

    def get_deliveries_for_scope(self, scope_id: str) -> List[Dict]:
        """Get deliveries for a scope."""
        return list(self._deliveries_by_scope.get(scope_id, []))

    def get_deliveries_for_ad(self, ad_id: str) -> List[Dict]:
        """Get deliveries for an ad."""
        return list(self._deliveries_by_ad.get(ad_id, []))

    def get_delivery(self, delivery_id: str) -> Optional[Dict]:
        """Get a delivery by ID."""
        return self._deliveries_by_id.get(delivery_id)

    def get_ad(self, ad_id: str) -> Optional[Dict]:
        """Get ad by ID."""
        return self._ads_by_id.get(ad_id)

    def get_ads_for_campaign(self, campaign_id: str) -> List[Dict]:
        """Get all ads associated with a campaign."""
        return list(self._ads_by_campaign.get(campaign_id, []))

    def get_outcome_report(self, delivery_id: str, event: str) -> Optional[Dict]:
        """Get outcome report for delivery and event."""
        return self._outcomes_by_delivery_event.get((delivery_id, event))

    def get_all_outcomes_for_delivery(self, delivery_id: str) -> List[Dict]:
        """Get all outcome/funnel reports for a delivery."""
        return list(self._outcomes_by_delivery.get(delivery_id, []))

    def get_secondary_report(self, delivery_id: str, metric: str) -> Optional[Dict]:
        """Get secondary report for delivery and metric."""
        return self._secondary_by_delivery_metric.get((delivery_id, metric))

    def get_all_secondary_for_delivery(self, delivery_id: str) -> List[Dict]:
        """Get all secondary reports for a delivery."""
        return list(self._secondary_by_delivery.get(delivery_id, []))

    def get_ad_limit(self, scope_id: str, ad_id: str) -> Optional[Dict]:
        """Get active ad limit for scope and ad."""
        return self._active_limit_by_scope_ad.get((scope_id, ad_id))

    def get_visible_ad_limits(self, scope_id: str, ad_id: str) -> List[Dict]:
        """Get all ad limit records visible by as_of (including future effective_on notes)."""
        return sorted(
            self._visible_limits_by_scope_ad.get((scope_id, ad_id), []),
            key=lambda x: (x['reported_on'], x['effective_on'], _id_num(x.get('limit_id'))),
        )

    def get_visible_limits_for_scope(self, scope_id: str) -> List[Dict]:
        """Get all ad limit records for a scope visible by as_of."""
        return list(self._visible_limits_by_scope.get(scope_id, []))

    def get_ab_test_arms(self, comparison_id: str) -> List[Dict]:
        """Get arms for an AB test comparison."""
        return list(self._ab_by_comparison.get(comparison_id, []))

    def get_ab_tests_for_delivery(self, delivery_id: str) -> List[Dict]:
        """Get AB test arm rows involving a delivery."""
        return list(self._ab_by_delivery.get(delivery_id, []))

    def get_comparisons_for_case(self, case_id: str) -> Dict[str, List[Dict]]:
        """Get all AB test comparisons (comparison_id -> arm rows) touching any scope of this case."""
        scope_ids = {s['scope_id'] for s in self.get_all_case_scopes(case_id)}
        comp_ids = set()
        for sid in scope_ids:
            for d in self.get_deliveries_for_scope(sid):
                for row in self.get_ab_tests_for_delivery(d['delivery_id']):
                    comp_ids.add(row['comparison_id'])
        return {cid: self.get_ab_test_arms(cid) for cid in sorted(comp_ids, key=_id_num)}

    def get_video_segments(self, delivery_id: str) -> List[Dict]:
        """Get video segment metrics for a delivery, sorted by segment_start_ms."""
        segs = list(self._video_segments_by_delivery.get(delivery_id, []))
        segs.sort(key=lambda v: (v.get('segment_start_ms', 0), v.get('segment_end_ms', 0)))
        return segs
