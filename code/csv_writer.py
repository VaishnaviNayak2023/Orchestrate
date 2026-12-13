"""
CSV writer for campaign budget agent output.
Writes output.csv in UTF-8 with LF line endings and exact column order.
"""

import csv
from pathlib import Path
from typing import List
from models import CampaignPlan


FIELDNAMES = [
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
]


class CSVWriter:
    """Writes campaign plans to output.csv."""

    def __init__(self, output_path: Path):
        self.output_path = output_path

    def write(self, plans: List[CampaignPlan]) -> None:
        """Write plans to CSV file using UTF-8 and LF line endings."""
        with open(self.output_path, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=FIELDNAMES, lineterminator='\n')
            writer.writeheader()

            for plan in plans:
                row = plan.to_csv_row()
                writer.writerow(row)

    def write_empty_template(self) -> None:
        """Write empty template with header only."""
        with open(self.output_path, 'w', newline='', encoding='utf-8') as f:
            writer = csv.DictWriter(f, fieldnames=FIELDNAMES, lineterminator='\n')
            writer.writeheader()
