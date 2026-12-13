# AI Interview Preparation - HackerRank Orchestrate December 2026

## Interview Overview
- **Duration**: 30 minutes
- **Camera**: Mandatory (keep it on)
- **Format**: The AI Interviewer has access to your full submission (`code.zip`, `output.csv`, `chat_transcript.zip`) and will ask about your approach, decisions, and how you used AI while building the solution.

---

## Project Summary: "Are the Campaigns Working?"

### Problem Statement
Build an agent that recommends which ads to fund, where to run them, and how to split the budget across **30 client campaigns** (500 scored marketing requests). Each client has:
- Fixed budget
- Primary metric to optimize (e.g., cost_per_outcome, net_value, max_confirmed_outcomes)
- Secondary metric with a limit to protect (e.g., uninstall_rate ≤ 10%, return_rate ≤ 8%)

### Key Requirements
1. **Agent**: Retrieve client briefs, query performance data, inspect creatives (text/image/video), use A/B comparisons, produce campaign plans
2. **Evaluator**: Verify evidence retrieval, reasoning quality, and decision validity for all 500 cases
3. **Output**: `output.csv` with 500 rows, each containing allocations, metrics, creative recommendations, comparisons, evidence refs, and rationale

---

## Architecture & Implementation

### Core Modules (`code/`)

| Module | Purpose |
|--------|---------|
| `loader.py` | Reads all SQLite DBs, CSVs, campaign briefs. Builds `AsOfView` enforcing cutoff dates (`reported_on ≤ as_of`, `delivery_date ≤ as_of`, etc.) |
| `request_reader.py` | Extracts deterministic constraints from requests (min outcomes, caps, indivisible blocks, test pricing/deadlines) |
| `creative_reader.py` | Inspects ad copy, CTAs, video segment metrics, and actual media files. Uses cloud vision (Gemini) when API key available, falls back to local OCR/palette analysis |
| `comparison_auditor.py` | Aggregates multi-delivery A/B arms, checks causal validity (audience expansion, household overlap, etc.), computes arm metrics |
| `evidence_ledger.py` | Grounded fact store linking every claim to verified `source_id`s |
| `solver.py` | High-precision `Decimal` allocator supporting `cost_per_outcome`, `max_confirmed_outcomes`, `net_value` objectives with scope caps, ad limits, shared caps |
| `plan_writer.py` | Produces deterministic `rationale`, `creative_recommendations_json`, `comparisons_json` citing exact timestamps, on-image text, visual details |
| `gates.py` | Validates schema, budget reconciliation, scope eligibility, caps/limits, secondary limits with deterministic repair |
| `evaluator.py` | Per-case checks: Evidence, Reasoning, Decision. Golden sample comparison + perturbation tests. Emits `evaluation/evaluation.md` |
| `agent.py` | Orchestrates the full pipeline |

### Data Flow
```
marketing_requests.csv (500 rows)
    ↓
For each case_id: load campaign brief, case scopes, ad catalog, delivery reports, outcome reports, secondary reports, ad limits, A/B tests, video segments
    ↓
Filter by as_of cutoff
    ↓
Extract constraints from request (request_reader)
    ↓
Score ad candidates by primary objective
    ↓
Filter by secondary limit, scope eligibility, ad limits, budget
    ↓
Allocate greedily (solver)
    ↓
Generate creative recommendations (creative_reader + plan_writer)
    ↓
Generate comparisons (completed + proposed)
    ↓
Write output.csv row
```

---

## Key Technical Decisions

### 1. Deterministic by Default
- All numeric allocations use `Decimal` arithmetic (no floating-point drift)
- `ENABLE_TEXT_LLM=0` by default → rationale/creative text is template-based, fully reproducible
- Cloud vision calls use temperature 0.1, cached per `ad_id`; quota exhaustion gracefully falls back to local inspection
- Local vision caches per media digest → shared media files inspected once

### 2. As-Of Cutoff Enforcement
`AsOfView` in `loader.py` filters ALL evidence by the request's `as_of` date:
- `delivery_date ≤ as_of`
- `reported_on ≤ as_of` (outcome/secondary reports)
- `effective_on ≤ as_of` (ad limits)
- Latest revision tie-breaking

### 3. Creative Inspection Strategy
- **Cloud path** (Gemini native multimodal): Exact on-image copy, visual scene descriptions, video frame analysis at segment timestamps
- **Local path** (OpenCV + Tesseract): OCR for on-image text, palette/layout facts, sampled video frames at measured engagement timestamps
- Both paths produce structured creative tags used in recommendations

### 4. A/B Comparison Handling
- **Completed tests**: Audit causal validity (check for audience expansion, household overlap, unlinked rosters, post-assignment pacing, removed records, pending settlement). Pool arms when evidence supports it.
- **Proposed tests**: Design with specific `varied` elements, `held_fixed` conditions, `decision_rule`, and when request provides pricing/deadline → include `estimated_cost_usd`, `available_for_test_usd`, `fits_budget`, `fits_deadline`

### 5. Evaluation Rigor
- **Evidence checks**: Did agent retrieve correct brief/records from right scope at cutoff?
- **Reasoning checks**: Metrics from right records? Creative claims follow evidence? Test designs answer client question?
- **Decision checks**: Plan follows objective, respects eligibility/budget/secondary limit?
- **Perturbation tests**: Post-as_of injection unchanged, delivery shuffle invariance, budget/cap invariance

---

## AI Usage During Development

### How AI Was Used
| Phase | AI Role |
|-------|---------|
| **Exploration** | Read problem statement, explored DB schemas, understood data relationships |
| **Architecture Design** | Planned module breakdown, data flow, interface contracts |
| **Implementation** | Wrote loader, solver, creative reader, comparison auditor, plan writer, gates, evaluator |
| **Testing** | Created unit tests for each module, integration tests, sample evaluation |
| **Debugging** | Fixed schema mismatches, date filtering bugs, allocation edge cases |
| **Documentation** | Wrote README, code comments, output_json examples |

### AI-Assisted vs. Human-Decided
| Area | Decision Authority |
|------|-------------------|
| Overall architecture | Human (guided by requirements) |
| Module interfaces | Human |
| Allocation algorithm (greedy by objective) | Human |
| Decimal precision for money | Human |
| As-of filtering logic | Human |
| Creative inspection fallback strategy | Human |
| Evaluation criteria | Human (per problem statement) |
| Code implementation details | AI-assisted (syntax, patterns, boilerplate) |
| Test case generation | AI-assisted |

### Reproducibility
- Run `py main.py` from `code/` → regenerates `output.csv`, `evaluation/evaluation.md`, `evaluation/usage_report.md`
- No API keys required (local vision works fully)
- Set `ENABLE_TEXT_LLM=1` only if you want LLM-polished rationale (requires re-running evaluator)

---

## Expected Interview Questions & Talking Points

### 1. "Walk me through your approach"
**Answer structure**:
- Problem decomposition: 500 independent decisions, each needs evidence retrieval → scoring → allocation → explanation
- Data model: 8 SQLite tables + 30 campaign briefs + media files
- Pipeline: Loader → Request Reader → Creative Reader → Comparison Auditor → Solver → Plan Writer → Gates → Output
- Key insight: Treat each case independently but share loaded data for efficiency

### 2. "How did you handle the as_of cutoff?"
**Answer**: `AsOfView` class filters every table by the request's `as_of` date. Delivery dates, report dates, limit effective dates all must be ≤ `as_of`. This ensures no future leakage.

### 3. "How does the allocator work?"
**Answer**: Greedy allocation sorted by primary objective:
- `cost_per_outcome`: lowest first
- `max_confirmed_outcomes`: highest first
- `net_value`: highest net value per dollar first
Each candidate checked against: scope eligibility, scope cap, ad limit, remaining budget, secondary limit (with operator ≤, ≥, =, <, >).

### 4. "How did you inspect creatives without an API key?"
**Answer**: Local vision pipeline in `local_vision.py`:
- Images: Tesseract OCR for exact on-image copy, OpenCV for palette/layout analysis
- Videos: Sample frames at `video_segment_metrics` timestamps (segment_start_ms to segment_end_ms), run OCR on each frame
- Results cached by media digest → shared files processed once

### 5. "How did you validate A/B comparisons?"
**Answer**: `comparison_auditor.py` checks:
- Assignment method validity
- Audience expansion between arms
- Household overlap
- Unlinked rosters
- Post-assignment pacing differences
- Removed/missing records
- Pending settlement
Only pools arms when causal validity holds.

### 6. "What does the evaluator check?"
**Answer**: Three pillars per case:
- **Evidence**: Right brief, right scope, right records, at cutoff
- **Reasoning**: Metrics calculated correctly, creative claims grounded, test designs answer client question with cost/timing
- **Decision**: Objective followed, eligibility respected, budget reconciled, secondary limit met
Plus golden sample comparison and perturbation tests for robustness.

### 7. "How did you ensure reproducibility?"
**Answer**:
- `Decimal` for all money/metrics
- Deterministic sorting (tie-break by ad_id)
- `ENABLE_TEXT_LLM=0` by default
- Vision caching (cloud per ad_id, local per media digest)
- No random seeds needed

### 8. "What was the hardest part?"
**Potential answers**:
- Reconciling multiple data sources with different timestamps
- Handling partial/pending data at cutoff
- Creative inspection without guaranteed cloud access
- Designing evaluator checks that mirror the scoring rubric
- Budget reconciliation with scope caps + ad limits + shared caps simultaneously

### 9. "How did you use AI during development?"
**Answer**: See "AI Usage During Development" table above. Emphasize: architecture & key decisions were human; implementation details, tests, boilerplate were AI-assisted.

### 10. "If you had more time, what would you improve?"
**Potential answers**:
- More sophisticated allocation (LP/MIP instead of greedy)
- Better handling of correlated arms in A/B tests
- Learned creative embeddings for similarity-based recommendations
- Online learning from test results
- More granular perturbation tests

---

## Submission Files Checklist

| File | Status | Description |
|------|--------|-------------|
| `output.csv` | ✅ Ready | 500 rows + header, UTF-8, LF, compact JSON |
| `code.zip` | ✅ Ready | Source code, evaluator, tests, evaluation reports, requirements.txt, README |
| `chat_transcript.zip` | ✅ Ready | `log.txt` (development transcript) + `agent-trace.zip` (coding agent sessions) |

### Verification Commands
```bash
# Verify output.csv
python -c "import csv; rows = list(csv.reader(open('output.csv'))); print(f'Rows: {len(rows)}'); print(f'Header: {rows[0]}')"

# Verify code.zip contents
python -m zipfile -l code.zip

# Verify chat_transcript.zip
python -m zipfile -l chat_transcript.zip

# Reproduce output
cd code && py main.py
```

---

## Quick Reference: Key Files

```
hackerrank-orchestrate-december26/
├── output.csv                    # 500 campaign plans (submission)
├── code.zip                      # Runnable solution + evaluator + reports
├── chat_transcript.zip           # log.txt + agent-trace.zip
├── log.txt                       # Development transcript (AGENTS.md format)
├── agent-trace.zip               # Exported coding agent sessions
├── problem_statement.md          # Challenge contract
├── SUBMISSION.md                 # Submission guide
├── AGENTS.md                     # Development rules
├── dataset/
│   ├── marketing_requests.csv    # 500 scored requests
│   ├── sample_*.csv              # 37 samples with worked plans
│   ├── campaign_briefs/          # 30 client briefs
│   └── *.sqlite                  # 8 databases
└── code/
    ├── main.py                   # Entry point
    ├── agent.py                  # CampaignAgent orchestrator
    ├── loader.py                 # Data loading + AsOfView
    ├── request_reader.py         # Constraint extraction
    ├── creative_reader.py        # Creative inspection
    ├── comparison_auditor.py     # A/B test validation
    ├── solver.py                 # Allocation engine
    ├── plan_writer.py            # Output generation
    ├── gates.py                  # Validation & repair
    ├── evaluator.py              # Evaluation pipeline
    ├── models.py                 # Pydantic schemas
    ├── config.py                 # Configuration
    ├── requirements.txt          # Dependencies
    ├── README.md                 # Solution docs
    └── evaluation/
        ├── evaluation.md         # 500 per-case verdicts (all PASS)
        └── usage_report.md       # Token usage (deterministic mode)
```

---

## Final Tips for Interview

1. **Be honest about AI usage** — The interviewer knows you used AI; explain *how* and *where* human judgment was critical
2. **Know your data flow** — Be able to trace a single case from request → output
3. **Understand the evaluator** — It's not just a test suite; it encodes the scoring rubric
4. **Highlight deterministic design** — This was a conscious choice for reproducibility
5. **Mention graceful degradation** — Cloud vision → local vision fallback ensures the agent works everywhere
6. **Reference specific cases** — e.g., "In case_41, the Cadbury A/B test showed..."
7. **Camera on, engaged, concise** — 30 minutes goes fast

---

*Generated for HackerRank Orchestrate December 2026 AI Interview preparation.*