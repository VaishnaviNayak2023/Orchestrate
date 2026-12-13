# Campaign Budget Agent (`code/`)

This directory implements the campaign budget allocation agent and full-run evaluator for the HackerRank Orchestrate December 2026 challenge.

## Setup

1. Install dependencies (local OCR media inspection is included; everything degrades gracefully if a package is missing):
```bash
pip install -r requirements.txt
```

2. Optionally configure a cloud vision API key. Media is inspected either way: a cloud model is used first when a key and quota are available, then local OCR/palette analysis. Without a key, all numeric decisions are unchanged and only the creative descriptions come from local inspection:
```bash
# Gemini (supports text and native image/video inspection)
set GEMINI_API_KEY=your_api_key_here

# Or Groq / Anthropic / OpenAI:
# set GROQ_API_KEY=your_api_key_here
# set ANTHROPIC_API_KEY=your_api_key_here
# set OPENAI_API_KEY=your_api_key_here
```

Optional overrides:
```bash
set MODEL_PROVIDER=gemini
set MODEL_NAME=gemini-3.5-flash
set VISION_MODEL_PROVIDER=gemini
set VISION_MODEL_NAME=gemini-3.5-flash
set ENABLE_TEXT_LLM=0        # 1 = also let the LLM polish rationale/creative text
set VISION_MAX_CALLS=18      # cloud vision calls per run; after this, local OCR takes over
```

## Architecture

1. **Loader (`loader.py`)**: Reads SQLite databases, CSVs, and campaign briefs. Builds an `AsOfView` enforcing `reported_on <= as_of`, `delivery_date <= as_of`, `effective_on <= as_of`, `settles_on` settlement checks, and latest-revision tie-breaking.
2. **Request Reader (`request_reader.py`)**: Extracts deterministic constraints (minimum confirmed outcomes, shared caps, indivisible blocks, signed contribution terms, reference deliveries, test pricing/deadlines) and merges optional LLM extraction.
3. **Creative Reader (`creative_reader.py`)**: Inspects ad copy, CTAs, `video_segment_metrics` CTA click rates, and the actual image/video files under `dataset/media/`. When a cloud key and quota are available it uses Gemini's native multimodal endpoint; otherwise it falls back to local inspection (`local_vision.py`: OCR of exact on-image copy, palette/layout facts, and sampled video frames at measured segment timestamps). Results are cached on disk per `ad_id` (cloud) and per media digest (local).
4. **Comparison Auditor (`comparison_auditor.py`)**: Aggregates multi-delivery A/B arms, checks causal validity (audience expansion, household overlap, unlinked rosters, post-assignment pacing, removed records, pending settlement), and computes arm metrics.
5. **Evidence Ledger (`evidence_ledger.py`)**: Grounded fact store linking every claim to verified `source_id`s.
6. **Solver (`solver.py`)**: High-precision `Decimal` allocator supporting `cost_per_outcome`, `max_confirmed_outcomes`, and `net_value` (including per-order incentives, projected reservation blocks, scope caps, ad limits, and shared caps).
7. **Plan Writer (`plan_writer.py`)**: Produces grounded deterministic `rationale`, `creative_recommendations_json`, and `comparisons_json`, citing exact on-image text, visual details, and video timestamps; optional LLM polishing is gated by `ENABLE_TEXT_LLM=1`.
8. **Gates (`gates.py`)**: Validates schema, budget reconciliation, scope eligibility, caps/limits, and secondary limits, with deterministic repair and conservative fallback.
9. **Evaluator (`evaluator.py`)**: Runs per-case checks across **Evidence**, **Reasoning**, and **Decision**, executes golden sample comparison and real perturbation tests, and emits one verdict per scored `case_id` in `evaluation/evaluation.md`.

## Reproduce `output.csv` and Reports

Run the full pipeline (agent + evaluator) from `code/`:
```bash
py main.py
```

This generates:
- `../output.csv`: Campaign plans for all 500 scored requests (UTF-8, LF line endings, compact JSON).
- `evaluation/evaluation.md`: Per-case verdicts, golden sample comparison, and perturbation checks.
- `evaluation/usage_report.md`: Model breakdown, call counts, cache hits, tokens, and estimated cost.

## Running Tests & Sample Evaluation

```bash
py test_loader.py
py test_solver.py
py test_invariants.py
py test_request_reader.py
py test_agent.py
py run_sample.py
py evaluator.py --sample
```

## Notes on Reproducibility & Nondeterminism

- All numeric allocations, cap checks, and `decision_metrics_json` calculations use deterministic `Decimal` arithmetic.
- Cloud vision calls (when an API key is set) use temperature 0.1, disable hidden thinking on Flash models, and cache responses per `ad_id` under `.cache/`. A daily-quota 429 switches the run to local inspection instead of retrying for hours.
- Local inspection (`local_vision.py`) reads exact on-image copy with OCR and derives palette/layout facts with OpenCV; it samples video frames at the measured engagement-segment timestamps. Results are cached per media digest, so repeated ad variants that share a file are inspected once.
- Text planning stays deterministic by default (`ENABLE_TEXT_LLM=0`), so allocations, metrics, comparisons, and sample-golden behavior are reproducible. Setting `ENABLE_TEXT_LLM=1` opts into LLM-written rationale and requires re-running the evaluator.
- Without an API key, the agent still inspects every resolvable image/video locally; all numeric allocations, metrics, A/B summaries, and test feasibility checks are unchanged.
