"""
Run agent on sample requests for testing.
"""

import sys
from pathlib import Path
import csv
import shutil

sys.path.insert(0, str(Path(__file__).parent))

from agent import CampaignAgent
from config import Config


def run_sample():
    """Run agent on sample requests."""
    print("Running agent on sample requests...")

    # Initialize agent
    agent = CampaignAgent()

    # Load sample requests
    sample_requests_path = agent.dataset_path / "sample_marketing_requests.csv"
    with open(sample_requests_path, 'r', encoding='utf-8') as f:
        sample_requests = list(csv.DictReader(f))

    print(f"Processing {len(sample_requests)} sample requests...")

    plans = []
    for i, request in enumerate(sample_requests):
        print(f"[{i+1}/{len(sample_requests)}] Processing {request['case_id']}...")
        try:
            plan = agent.process_request(request)
            plans.append(plan)
        except Exception as e:
            print(f"  ERROR: {e}")
            import traceback
            traceback.print_exc()

    print(f"\nProcessed {len(plans)} plans successfully")

    # Write to sample_output.csv (not to overwrite the actual output.csv)
    sample_output_path = Path(__file__).parent.parent / "sample_agent_output.csv"
    agent.csv_writer.output_path = sample_output_path
    agent.csv_writer.write(plans)

    print(f"Sample output written to {sample_output_path}")

    # Save usage report for the sample run without clobbering the full-run report
    from llm_client import GLOBAL_USAGE_TRACKER
    from config import Config
    sample_report_path = Config.ensure_evaluation_dir() / "sample_usage_report.md"
    GLOBAL_USAGE_TRACKER.save_report(path=sample_report_path, num_requests=len(plans))

    print(f"Sample usage report saved to {sample_report_path}")

    return sample_output_path


if __name__ == "__main__":
    run_sample()
