"""
Test script to verify agent end-to-end integration.
"""

import sys
from pathlib import Path
import csv

sys.path.insert(0, str(Path(__file__).parent))

from agent import CampaignAgent
from config import Config


def test_single_request():
    """Test processing a single request."""
    print("Testing single request processing...")

    agent = CampaignAgent()

    # Load a sample request
    dataset_path = Path(__file__).parent.parent / "dataset"
    with open(dataset_path / "sample_marketing_requests.csv", 'r', encoding='utf-8') as f:
        sample_requests = list(csv.DictReader(f))

    sample_request = sample_requests[0]
    print(f"  Testing with case_id: {sample_request['case_id']}")

    try:
        plan = agent.process_request(sample_request)

        print(f"  PASS: Request processed successfully")
        print(f"    case_id: {plan.case_id}")
        print(f"    allocations: {len(plan.allocations_json)}")
        print(f"    unallocated: ${plan.unallocated_budget_usd}")
        print(f"    decision_metrics: {len(plan.decision_metrics_json)}")
        print(f"    rationale length: {len(plan.rationale)}")

        # Verify plan can be serialized
        row = plan.to_csv_row()
        print(f"  PASS: Plan serializable to CSV")

        return True
    except Exception as e:
        print(f"  FAIL: {e}")
        import traceback
        traceback.print_exc()
        return False


if __name__ == "__main__":
    test_single_request()
