"""Entry point for running the campaign budget evaluator."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from evaluator import evaluate_output


if __name__ == "__main__":
    evaluate_output(use_sample=("--sample" in sys.argv))
