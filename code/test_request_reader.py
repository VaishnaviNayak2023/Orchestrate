"""
Test script to verify request reader structure.
"""

import sys
from pathlib import Path
import csv

sys.path.insert(0, str(Path(__file__).parent))

from request_reader import RequestReader, ParsedRequest


def test_request_reader_structure():
    """Test that request reader structure is correct."""
    print("Testing request reader structure...")

    reader = RequestReader()

    # Load a sample request
    dataset_path = Path(__file__).parent.parent / "dataset"
    with open(dataset_path / "sample_marketing_requests.csv", 'r', encoding='utf-8') as f:
        sample_requests = list(csv.DictReader(f))

    sample_request = sample_requests[0]
    print(f"  Testing with case_id: {sample_request['case_id']}")

    # Parse request (without LLM for now)
    parsed = reader.parse_request(sample_request, "")

    # Verify basic fields
    assert parsed.case_id == sample_request['case_id']
    assert parsed.campaign_id == sample_request['campaign_id']
    assert parsed.question == sample_request['question']
    assert parsed.as_of == sample_request['as_of']
    assert parsed.budget_usd == float(sample_request['budget_usd'])
    assert parsed.objective == sample_request['objective']
    assert parsed.secondary_metric == sample_request['secondary_metric']
    assert parsed.secondary_operator == sample_request['secondary_operator']
    assert parsed.secondary_limit_pct == float(sample_request['secondary_limit_pct'])

    print(f"  PASS: Basic fields parsed correctly")
    print(f"    case_id: {parsed.case_id}")
    print(f"    budget_usd: ${parsed.budget_usd}")
    print(f"    objective: {parsed.objective}")
    print(f"    secondary: {parsed.secondary_metric} {parsed.secondary_operator} {parsed.secondary_limit_pct}%")

    # Verify model can be serialized
    import json
    parsed_dict = parsed.model_dump()
    json_str = json.dumps(parsed_dict)
    print(f"  PASS: ParsedRequest is serializable to JSON ({len(json_str)} chars)")

    return True


def test_comparison_auditor_structure():
    """Test that comparison auditor structure is correct."""
    print("\nTesting comparison auditor structure...")

    from comparison_auditor import ComparisonAuditor, AuditedComparison, ComparisonVerdict

    auditor = ComparisonAuditor()

    # Audit a comparison (without LLM for now)
    result = auditor.audit_comparison(
        comparison_id="ab-test_01",
        comparison_text="Test comparing video vs text ads",
        arms=[{"arm_id": "arm_01", "delivery_id": "del_01"}],
    )

    # Verify structure
    assert result.comparison_id == "ab-test_01"
    # verdict is an enum, check if it's a valid ComparisonVerdict
    assert isinstance(result.verdict, ComparisonVerdict)

    print(f"  PASS: ComparisonAuditor returns valid structure")
    print(f"    comparison_id: {result.comparison_id}")
    print(f"    verdict: {result.verdict}")

    # Verify model can be serialized
    import json
    result_dict = result.model_dump(mode='json')
    json_str = json.dumps(result_dict)
    print(f"  PASS: AuditedComparison is serializable to JSON ({len(json_str)} chars)")

    return True


if __name__ == "__main__":
    test_request_reader_structure()
    test_comparison_auditor_structure()
    print("\nAll structure tests passed!")
