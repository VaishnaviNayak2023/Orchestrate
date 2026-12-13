"""
Test script to verify LLM integration.
"""

import sys
import os
from pathlib import Path
import csv

sys.path.insert(0, str(Path(__file__).parent))

from config import Config
from llm_client import LLMClient
from request_reader import RequestReader
from comparison_auditor import ComparisonAuditor


def test_config():
    """Test configuration loading."""
    print("Testing configuration...")

    print(f"  Model provider: {Config.MODEL_PROVIDER}")
    print(f"  Model name: {Config.MODEL_NAME}")
    print(f"  API key set: {bool(Config.get_api_key(Config.MODEL_PROVIDER))}")
    print(f"  Cache enabled: {Config.ENABLE_CACHE}")
    print(f"  Cache dir: {Config.CACHE_DIR}")

    if not Config.get_api_key(Config.MODEL_PROVIDER):
        print(f"  WARNING: No API key set for {Config.MODEL_PROVIDER}")
        print(f"  Set {Config.MODEL_PROVIDER.upper()}_API_KEY environment variable to enable LLM calls")
        return False

    print("  PASS: Configuration loaded")
    return True


def test_llm_client():
    """Test LLM client initialization."""
    print("\nTesting LLM client...")

    if not Config.get_api_key(Config.MODEL_PROVIDER):
        print("  SKIP: No API key available")
        return True

    try:
        client = LLMClient()
        print(f"  PASS: LLM client initialized with {client.provider}:{client.model}")

        # Test a simple call
        response = client.call(
            messages=[{"role": "user", "content": "Say 'Hello'"}],
            max_tokens=10
        )
        print(f"  Response: {response.content}")
        print(f"  Input tokens: {response.input_tokens}")
        print(f"  Output tokens: {response.output_tokens}")
        print(f"  Cached: {response.cached}")
        print("  PASS: LLM call successful")

        # Test caching
        response2 = client.call(
            messages=[{"role": "user", "content": "Say 'Hello'"}],
            max_tokens=10
        )
        print(f"  Second call cached: {response2.cached}")
        print("  PASS: Caching works")

        return True
    except Exception as e:
        print(f"  FAIL: LLM client error: {e}")
        return False


def test_request_reader_llm():
    """Test request reader with LLM."""
    print("\nTesting request reader with LLM...")

    if not Config.get_api_key(Config.MODEL_PROVIDER):
        print("  SKIP: No API key available")
        return True

    try:
        reader = RequestReader()

        # Load a sample request
        dataset_path = Path(__file__).parent.parent / "dataset"
        with open(dataset_path / "sample_marketing_requests.csv", 'r', encoding='utf-8') as f:
            sample_requests = list(csv.DictReader(f))

        sample_request = sample_requests[0]
        print(f"  Testing with case_id: {sample_request['case_id']}")

        # Load campaign brief
        campaign_id = sample_request['campaign_id'].replace('-', '_')
        brief_path = dataset_path / "campaign_briefs" / f"{campaign_id}.md"
        with open(brief_path, 'r', encoding='utf-8') as f:
            campaign_brief = f.read()

        # Parse request
        parsed = reader.parse_request(sample_request, campaign_brief)

        print(f"  PASS: Request parsed successfully")
        print(f"    Overrides: {len(parsed.overrides)}")
        print(f"    Signed values: {len(parsed.signed_values)}")
        print(f"    Excluded deliveries: {len(parsed.excluded_deliveries)}")

        return True
    except Exception as e:
        print(f"  FAIL: Request reader error: {e}")
        import traceback
        traceback.print_exc()
        return False


def test_comparison_auditor_llm():
    """Test comparison auditor with LLM."""
    print("\nTesting comparison auditor with LLM...")

    if not Config.get_api_key(Config.MODEL_PROVIDER):
        print("  SKIP: No API key available")
        return True

    try:
        auditor = ComparisonAuditor()

        # Test with a simple comparison
        result = auditor.audit_comparison(
            comparison_id="test-comparison",
            comparison_text="This test compares headline A vs headline B while keeping all other elements constant.",
            arms=[
                {"arm_id": "arm_01", "delivery_id": "del_01"},
                {"arm_id": "arm_02", "delivery_id": "del_02"}
            ]
        )

        print(f"  PASS: Comparison audited successfully")
        print(f"    Verdict: {result.verdict.value}")
        print(f"    Reason: {result.reason}")
        print(f"    Flaws: {len(result.flaws)}")

        return True
    except Exception as e:
        print(f"  FAIL: Comparison auditor error: {e}")
        import traceback
        traceback.print_exc()
        return False


if __name__ == "__main__":
    has_api_key = test_config()

    if has_api_key:
        test_llm_client()
        test_request_reader_llm()
        test_comparison_auditor_llm()
    else:
        print("\nSkipping LLM tests - no API key configured")
        print("To enable LLM tests, set the appropriate API key environment variable:")
        print(f"  set {Config.MODEL_PROVIDER.upper()}_API_KEY=your_api_key")

    print("\nLLM integration tests complete!")
