"""
Main entry point for campaign budget agent and evaluator.
"""

from pathlib import Path
from agent import CampaignAgent
from config import Config
from evaluator import Evaluator


def main():
    """Run the campaign budget agent on marketing_requests.csv and evaluate output.csv."""
    agent = CampaignAgent()
    agent.run()

    dataset_path = Config.DATASET_PATH
    evaluator = Evaluator(
        dataset_path=dataset_path,
        sample_output_path=dataset_path / "sample_output.csv",
        agent_output_path=Config.OUTPUT_PATH,
        requests_path=dataset_path / "marketing_requests.csv",
    )
    eval_path = Path(__file__).parent / "evaluation" / "evaluation.md"
    evaluator.save_report(eval_path)
    print(f"Evaluation report saved to {eval_path}")


if __name__ == "__main__":
    main()
