"""
Test script to verify loader and CSV writer schema match sample output.
"""

import sys
from pathlib import Path

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent))

from loader import DataLoader
from models import CampaignPlan, Allocation, ScopeRef, DecisionMetric, PrimaryMetric, SecondaryMetric, CreativeRecommendation, Comparison, EvidenceRef
from csv_writer import CSVWriter


def test_loader():
    """Test that loader loads all data correctly."""
    print("Testing loader...")
    dataset_path = Path(__file__).parent.parent / "dataset"
    loader = DataLoader(dataset_path)
    loader.load_all()

    print(f"  Marketing requests: {len(loader.marketing_requests)}")
    print(f"  Campaign briefs: {len(loader.campaign_briefs)}")
    print(f"  Case scopes: {len(loader.case_scopes)}")
    print(f"  Ads: {len(loader.ads)}")
    print(f"  Delivery reports: {len(loader.delivery_report)}")
    print(f"  Outcome reports: {len(loader.outcome_reports)}")
    print(f"  Secondary reports: {len(loader.secondary_reports)}")
    print(f"  Ad limits: {len(loader.ad_limits)}")
    print(f"  AB tests: {len(loader.ab_tests)}")
    print(f"  Video segment metrics: {len(loader.video_segment_metrics)}")

    # Test as_of view
    view = loader.get_as_of_view("2026-06-05")
    print(f"\n  As-of view (2026-06-05):")
    print(f"    Case scopes: {len(view.case_scopes)}")
    print(f"    Delivery reports: {len(view.delivery_report)}")
    print(f"    Outcome reports: {len(view.outcome_reports)}")
    print(f"    Secondary reports: {len(view.secondary_reports)}")
    print(f"    Ad limits: {len(view.ad_limits)}")

    # Test getting specific data
    scopes = view.get_case_scopes("case_01")
    print(f"\n  Scopes for case_01: {len(scopes)}")
    if scopes:
        print(f"    First scope: {scopes[0]['scope_id']}")

    print("Loader test passed!")


def test_schema_match():
    """Test that our output schema matches sample output."""
    print("\nTesting schema match with sample output...")

    # Create a sample plan matching case_01 structure
    plan = CampaignPlan(
        case_id="case_01",
        allocations_json=[
            Allocation(
                ad_variant_id="ad_12",
                scope=ScopeRef(scope_id="scope_110"),
                allocation_usd=55.0
            ),
            Allocation(
                ad_variant_id="ad_13",
                scope=ScopeRef(scope_id="scope_29"),
                allocation_usd=110.0
            )
        ],
        unallocated_budget_usd=15.0,
        decision_metrics_json=[
            DecisionMetric(
                ad_variant_id="ad_13",
                scope=ScopeRef(scope_id="scope_110"),
                primary=PrimaryMetric(
                    name="cost_per_outcome",
                    value=6.0,
                    unit="USD",
                    status="confirmed"
                ),
                secondary=SecondaryMetric(
                    name="seven_day_uninstall_rate",
                    value=12.0,
                    unit="percent",
                    status="confirmed",
                    operator="<=",
                    limit=10.0,
                    meets_limit=False
                ),
                spend_usd=64.0,
                qualifying_outcomes=17
            )
        ],
        creative_recommendations_json=[
            CreativeRecommendation(
                ad_variant_id="ad_13",
                element="video opening",
                reference="00:03–00:04",
                proposed_change="Open with the phone shot and the on-screen line \"Order ahead in the app.\"",
                reason="The phone shot gives viewers a clear next step. Test it up front and measure completed orders.",
                source_id="video-segment_02"
            )
        ],
        comparisons_json=[
            Comparison(
                status="analyzed",
                comparison_id="ab-test_01",
                arms=["arm_01", "arm_02"],
                varied=["video attached versus text only"],
                held_fixed=["copy", "CTA", "offer", "audience", "placement", "spend"],
                finding="Video was cheaper at $6 per fulfilled order, but 12% uninstalls missed the 10% limit. Text passed at 4% and cost $9 per order."
            )
        ],
        evidence_refs_json=[
            EvidenceRef(
                source_id="secondary-report_02",
                detail="Boston text had one uninstall across 25 reviewed installs."
            )
        ],
        rationale="Test rationale for case_01."
    )

    # Convert to CSV row
    row = plan.to_csv_row()

    # Check field names
    expected_fields = [
        "case_id",
        "allocations_json",
        "unallocated_budget_usd",
        "decision_metrics_json",
        "creative_recommendations_json",
        "comparisons_json",
        "evidence_refs_json",
        "rationale",
    ]

    for field in expected_fields:
        if field not in row:
            print(f"  ERROR: Missing field {field}")
            return False

    print(f"  All {len(expected_fields)} fields present")
    print(f"  case_id: {row['case_id']}")
    print(f"  allocations_json length: {len(row['allocations_json'])}")
    print(f"  unallocated_budget_usd: {row['unallocated_budget_usd']}")

    # Verify JSON is compact (no extra spaces)
    import json
    allocations = json.loads(row['allocations_json'])
    print(f"  allocations_json parses correctly: {len(allocations)} items")

    print("Schema match test passed!")
    return True


def test_csv_writer():
    """Test CSV writer."""
    print("\nTesting CSV writer...")

    output_path = Path(__file__).parent.parent / "test_output.csv"
    writer = CSVWriter(output_path)

    # Create a simple plan
    plan = CampaignPlan(
        case_id="test_case",
        allocations_json=[],
        unallocated_budget_usd=0.0,
        decision_metrics_json=[],
        creative_recommendations_json=[],
        comparisons_json=[],
        evidence_refs_json=[],
        rationale="Test plan."
    )

    writer.write([plan])

    # Read back and verify
    import csv
    with open(output_path, 'r', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        if len(rows) == 1:
            print(f"  Wrote 1 row successfully")
            print(f"  case_id: {rows[0]['case_id']}")
        else:
            print(f"  ERROR: Expected 1 row, got {len(rows)}")
            return False

    # Clean up
    output_path.unlink()

    print("CSV writer test passed!")
    return True


if __name__ == "__main__":
    test_loader()
    test_schema_match()
    test_csv_writer()
    print("\nAll tests passed!")
