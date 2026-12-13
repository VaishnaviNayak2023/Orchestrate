# Are the Campaigns Working? — HackerRank Orchestrate (December 2026)

A deterministic campaign-budget agent that decides, for each of **500 scored marketing
requests** across **30 client campaigns**, which ads to fund, where to run them, and how
much to spend — while respecting each client's primary objective, secondary-metric
guardrail, budget, eligibility scopes, and spend caps, using only evidence available by
the request's `as_of` cutoff date.

The agent also inspects the actual creative (copy, image, video), audits completed A/B
comparisons for causal validity, proposes future tests when more evidence would change
the decision, and cites the exact source records behind every claim. An evaluator
re-checks every case end-to-end (Evidence → Reasoning → Decision).

> Start here for setup and approach. The authoritative challenge contract is
> [`problem_statement.md`](./problem_statement.md); packaging/submission rules are in
> [`SUBMISSION.md`](./SUBMISSION.md); the JSON schema for every output cell is in
> [`dataset/output_json.md`](./dataset/output_json.md).

---

## Table of Contents

- [Quick Start](#quick-start)
- [What the Agent Produces](#what-the-agent-produces)
- [Approach Overview](#approach-overview)
- [Architecture](#architecture)
- [How Decisions Are Made](#how-decisions-are-made)
- [Creative Inspection & A/B Comparisons](#creative-inspection--ab-comparisons)
- [Evaluator](#evaluator)
- [Dataset](#dataset)
- [Project Structure](#project-structure)
- [Configuration](#configuration)
- [Optional Web Dashboard (`webapp/`)](#optional-web-dashboard-webapp)
- [Reproducibility & Nondeterminism](#reproducibility--nondeterminism)
- [Testing](#testing)
- [Submission Artifacts](#submission-artifacts)
- [Troubleshooting](#troubleshooting)

---

## Quick Start

### Prerequisites

| Tool | Version | Needed for |
| --- | --- | --- |
| Python | 3.11+ (3.14 verified) | Agent + evaluator (required) |
| Node.js + npm | 18+ | Optional `webapp/` dashboard only |
| Git | any recent | Cloning / version control |

No API key is required. With no key set, the agent runs fully deterministically and
inspects media locally (OCR + palette/layout). Cloud vision is an optional enhancement
(see [Configuration](#configuration)).

### 1. Clone and enter the project

```bash
git clone https://github.com/VaishnaviNayak2023/Orchestrate.git
cd hackerrank-orchestrate-december26   # folder containing dataset/ and code/; skip this cd if your clone root already contains them
```

> All commands below run from the project root (the folder containing `dataset/` and
> `code/`) unless stated otherwise. Keep `dataset/` intact — the agent only reads it.

### 2. Create a virtual environment and install dependencies

**Windows (PowerShell)**

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r code/requirements.txt
```

**macOS / Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r code/requirements.txt
```

Core dependencies are `pydantic`, `httpx`, `pillow`, and `python-dotenv`. Local media
inspection additionally uses `rapidocr-onnxruntime`, `opencv-python`, and `wordninja`;
if any optional package is missing the agent still runs and simply skips that analysis.

### 3. Run the agent + evaluator (one command)

```bash
cd code
py main.py        # Windows (python3 main.py on macOS/Linux)
```

This single command:

1. Processes all 500 rows of `dataset/marketing_requests.csv`.
2. Writes the submission file to **`../output.csv`** (repo root, 500 data rows).
3. Writes per-case traces to `code/evaluation/agent_traces.jsonl`.
4. Writes the token/cost report to `code/evaluation/usage_report.md`.
5. Runs the evaluator and writes **`code/evaluation/evaluation.md`**
   (one verdict per scored `case_id`).

The checked-in artifacts from the last full run report **500/500 PASS** across
Evidence, Reasoning, and Decision, with 0 live LLM calls (deterministic mode).

### 4. (Optional) Verify the output

```bash
python -c "import csv; rows=list(csv.reader(open('../output.csv', encoding='utf-8'))); print(len(rows)-1, 'data rows'); print(rows[0])"
# Expected: 500 data rows, header listed in 'What the Agent Produces' below
```

---

## What the Agent Produces

`output.csv` at the repo root, UTF-8, LF line endings, compact single-line JSON in
every `_json` cell, exactly one row per scored `case_id` (500):

```text
case_id,allocations_json,unallocated_budget_usd,decision_metrics_json,creative_recommendations_json,comparisons_json,evidence_refs_json,rationale
```

| Column | Meaning |
| --- | --- |
| `allocations_json` | Funded placements: `ad_variant_id`, `scope_id`, `allocation_usd` each |
| `unallocated_budget_usd` | Budget left after allocations — unsupported spend stays unallocated, never forced |
| `decision_metrics_json` | Primary + secondary metric per candidate, with `status` (`confirmed`/`pending`/`unavailable`/`projected`) and the secondary `meets_limit` check |
| `creative_recommendations_json` | Keep / edit / make recommendations, citing the exact timestamp, image detail, or copy line |
| `comparisons_json` | Completed-test findings (`analyzed`) or proposed A/B designs (`proposed`) with `varied`, `held_fixed`, and a `decision_rule` |
| `evidence_refs_json` | `source_id` → `detail` links grounding every claim in a retrieved record |
| `rationale` | Short client-facing explanation tying the plan to goal, budget, and guardrail |

Conventions (per `dataset/output_json.md`): `[]` = no entries, `null` = pending/unknown,
`0` = a measured zero. The blank template is `dataset/output.csv`; worked examples are
in `dataset/sample_output.csv` (37 samples).

---

## Approach Overview

Each request is an independent decision, but they share one loaded dataset. The core
idea: **retrieve only evidence that existed at `as_of`, prove a candidate qualifies,
then spend greedily by the client's stated objective — and leave money unallocated
rather than fund anything unsupported.**

```mermaid
flowchart TD
    A[marketing_requests.csv<br/>500 cases] --> B[Loader + AsOfView<br/>cutoff-filtered evidence]
    B --> C[RequestReader<br/>constraints from question + brief]
    C --> D[EvidenceLedger<br/>every fact linked to a source_id]
    D --> E[CreativeReader<br/>copy · image/video inspection]
    D --> F[ComparisonAuditor<br/>completed A/B validity]
    E --> G[Candidate scoring<br/>primary metric + secondary guardrail]
    F --> G
    G --> H[Decimal Solver<br/>greedy allocation under caps/limits]
    H --> I[PlanWriter<br/>rationale · creative recs · comparisons]
    I --> J[Gates<br/>validate → repair → conservative fallback]
    J --> K[output.csv<br/>500 rows]
    K --> L[Evaluator<br/>Evidence / Reasoning / Decision per case]
```

**Design principles**

1. **Cutoff first.** `AsOfView` filters every table (`delivery_date ≤ as_of`,
   `reported_on ≤ as_of`, `effective_on ≤ as_of`, settlement dates), so no future
   information can leak into a decision.
2. **Confirmed ≠ pending ≠ zero.** Only settled outcomes count toward metrics;
   pending reports are reported as `pending`/`null`, never silently treated as 0.
3. **Guardrail before spend.** A candidate must pass eligibility, the secondary
   limit, min-outcome and creative-clearance rules *before* it can receive budget.
4. **Cite or don't claim.** Every metric, creative claim, and comparison finding is
   backed by a verified `source_id` in the evidence ledger.
5. **Deterministic by default.** Money maths uses `Decimal`; text is template-written
   unless LLM polishing is explicitly enabled. Same inputs ⇒ same `output.csv`.

---

## Architecture

All agent code lives in `code/` (plain Python modules, no framework):

| Module | Responsibility |
| --- | --- |
| `main.py` | Entry point: run agent, then evaluator |
| `agent.py` | Orchestrates one case end-to-end; assembles the final `CampaignPlan` |
| `loader.py` | Loads all SQLite DBs/CSVs/briefs; builds `AsOfView` cutoff views |
| `request_reader.py` | Parses each request into deterministic constraints (min outcomes, shared caps, indivisible blocks, test pricing/deadlines, reference/excluded deliveries) |
| `creative_reader.py` | Inspects copy/CTA, video-segment engagement, and the actual media files; cloud vision first, local fallback |
| `local_vision.py` | Offline OCR of exact on-image copy, OpenCV palette/layout facts, sampled video frames at measured segment timestamps |
| `comparison_auditor.py` | Aggregates multi-delivery A/B arms; checks causal validity before pooling or citing a result |
| `evidence_ledger.py` | Grounded fact store linking every claim to a verified `source_id` |
| `solver.py` | `Decimal` allocator for the three objectives, under scope caps, ad limits, shared caps, indivisible blocks |
| `plan_writer.py` | Deterministic rationale, creative recommendations, and comparison entries citing exact timestamps/copy |
| `gates.py` | Schema/budget/eligibility/cap/guardrail validation with deterministic repair and conservative fallback |
| `evaluator.py` | Per-case Evidence/Reasoning/Decision verdicts + golden-sample and perturbation tests |
| `llm_client.py` | Provider-agnostic LLM client (Gemini/Groq/Anthropic/OpenAI), token/cost tracking, disk caching |
| `models.py` / `prompts.py` / `csv_writer.py` / `config.py` | Pydantic output schemas, prompts, LF/compact-JSON CSV writing, env-based configuration |

### Data flow per case

```text
request row (case_id, campaign_id, as_of, budget, objective, secondary rule)
  → campaign brief + eligible scopes for this case
  → deliveries grouped by (ad_id, scope_id), joined to outcome/secondary reports
  → creative analysis (once per ad) + A/B audit for comparisons touching the case
  → candidate qualification (confirmed outcomes? secondary limit? caps? clearance?)
  → greedy Decimal allocation by objective → unallocated remainder
  → grounded plan text → gate validation/repair → output row + trace record
```

---

## How Decisions Are Made

**Candidate aggregation.** Deliveries for an `(ad, scope)` pair are pooled: spend and
confirmed outcomes are summed; the secondary rate is computed from pooled
numerator/denominator counts (not averaged percentages). A candidate qualifies only
if **all** hold: outcome status is `confirmed`, the secondary rate satisfies the
client's operator+limit (`<=`, `>=`, `<`, `>`, `=`), any minimum-outcome rule is met,
scope/ad caps are positive, and placement creative-clearance rules pass.

**Allocation (greedy, `Decimal`, deterministic tie-break by `ad_id`/`scope_id`)**

| Objective | Ranking | Notes |
| --- | --- | --- |
| `cost_per_outcome` | Lowest spend ÷ confirmed outcomes first | Zero-outcome candidates never qualify |
| `max_confirmed_outcomes` | Most confirmed outcomes first | Projected from reservation blocks when the request says so |
| `net_value` | Highest net value per dollar first (total projected value for reservation blocks) | `(contribution − per-order incentive) × outcomes − spend`; non-positive net value is never funded |

Every allocation is then clipped by remaining budget, scope cap, ad limit, shared
group caps, and indivisible-block amounts. Whatever cannot be spent compliantly
remains in `unallocated_budget_usd` — the plan explains what evidence would unlock it
(e.g. a pending report's settlement date).

**Safety gates.** After solving, `gates.py` re-validates schema, budget reconciliation
(allocations + unallocated = request budget), eligibility, caps, and guardrails. On
failure it attempts a deterministic repair, and only then falls back to a conservative
(no-spend) plan — a row is never emitted in an invalid state.

---

## Creative Inspection & A/B Comparisons

**Creative inspection** decides *what to keep or test next* (delivery dimensions decide
*where* to invest):

- **Cloud path (optional):** Gemini native multimodal inspection of images/video when
  an API key + quota are available (temperature 0.1, cached per `ad_id`,
  `VISION_MAX_CALLS` budget per run).
- **Local path (always available):** `local_vision.py` runs OCR for exact on-image
  copy, OpenCV palette/layout analysis, and samples video frames at the timestamps in
  `video_segment_metrics` where CTA engagement was measured. Cached per media digest,
  so shared files are inspected once.
- Recommendations cite the exact evidence: a video timestamp window, an on-image line,
  or a copy/CTA detail — and only credit a specific element when a comparison actually
  isolates it. Peer/competitor ads are used for ideas/benchmarks only when goal,
  audience, and measurement window are comparable.

**Completed A/B comparisons** are audited before use: arm deliveries are aggregated
across multiple delivery records, and causal-validity checks look for audience
expansion, household overlap, unlinked rosters, post-assignment pacing differences,
removed records, and pending settlement. Arms are pooled only when the evidence
supports it; the finding states how both primary and secondary metrics moved per arm.

**Proposed tests** specify `arms`, what `varied`, what `held_fixed`, and a
`decision_rule` ("switch if …"). When the request supplies pricing/deadlines, the
proposal includes `estimated_cost_usd` (both arms + fees), `available_for_test_usd`
(budget left after the recommended rollout), `fits_budget`, and `fits_deadline`
(delivery days + review window vs. the result date). Test cost never reduces
`unallocated_budget_usd`, which reflects rollout allocations alone.

---

## Evaluator

`code/evaluator.py` re-derives every case independently and emits one verdict per
scored `case_id` in `code/evaluation/evaluation.md`, across three pillars:

- **Evidence** — correct brief/scope/records retrieved, all visible by `as_of`
  (each cited `source_id` is checked against the cutoff).
- **Reasoning** — metrics recomputed from the right records; creative claims grounded;
  proposed tests answer the client's question with cost/timing when specified.
- **Decision** — objective followed; eligibility, budget reconciliation, caps, and
  secondary limit all respected.

It also runs golden-sample comparison against `dataset/sample_output.csv` and real
perturbation tests (post-`as_of` report injection must not change the plan, delivery-row
shuffle invariance, smaller-budget/cap invariance). Token usage and estimated cost for
the exact run that produced `output.csv` are reported in
`code/evaluation/usage_report.md`.

---

## Dataset

Synthetic data supplied with the challenge; the agent reads it but never modifies it.
Full field descriptions: [`problem_statement.md`](./problem_statement.md#files-provided).

| File | Contents |
| --- | --- |
| `dataset/marketing_requests.csv` | **500 scored requests** — `case_id`, `campaign_id`, `question`, `as_of`, deadline, budget, objective, success event, values/incentives, secondary metric + operator + limit |
| `dataset/sample_marketing_requests.csv` / `sample_output.csv` | 37 sample requests with worked plans (golden checks) |
| `dataset/campaign_briefs/` | 30 briefs: goal, audience, qualifying outcome, budget, deadline |
| `dataset/case_scopes.sqlite` | Markets/audiences/placements per case, eligibility, scope caps |
| `dataset/ads.sqlite` + `dataset/media/` | Client & competitor ads (copy, CTA, media paths); 88 media files |
| `dataset/delivery_report.sqlite` | Impressions, engagement, spend by delivery segment |
| `dataset/outcome_reports.sqlite` | Funnel + qualifying-outcome counts, report/settlement dates, measurement definitions |
| `dataset/secondary_reports.sqlite` | Guardrail metric counts, denominators, review windows |
| `dataset/ad_limits.sqlite` | Per-ad spend/fulfilment limits and placement terms (parsed for blocks, test pricing, creative specs) |
| `dataset/ab_tests.sqlite` | Completed comparison designs + delivery→arm assignments |
| `dataset/video_segment_metrics.sqlite` | Playback/CTA engagement by timestamp range |

Join key: `case_id` → scopes, `scope_id` → deliveries, `delivery_id` → outcome/
secondary/video-segment reports, `ad_id` → catalog + media, `campaign_id` → brief.

---

## Project Structure

```text
hackerrank-orchestrate-december26/
├── README.md                  # This file — setup + approach
├── problem_statement.md       # Challenge contract (authoritative)
├── SUBMISSION.md              # Packaging/upload rules
├── AGENTS.md                  # Dev-transcript + working rules
├── log.txt                    # Append-only development transcript
├── output.csv                 # Generated: 500 campaign plans (submission)
├── code.zip / chat_transcript.zip   # Submission archives (see SUBMISSION.md)
├── dataset/                   # Supplied inputs (read-only): 8 SQLite DBs, CSVs, briefs, media/
└── code/                      # Runnable agent + evaluator
    ├── main.py  agent.py  loader.py  solver.py  evaluator.py  ...
    ├── requirements.txt
    ├── .env.example
    ├── README.md              # Solution README shipped inside code.zip
    ├── test_*.py  run_sample.py
    └── evaluation/            # evaluation.md · usage_report.md · agent_traces.jsonl
└── webapp/                    # Optional React/Express dashboard (not in code.zip)
```

---

## Configuration

Copy `code/.env.example` to `code/.env` and uncomment what you need. **Never commit
real keys.** Defaults are deterministic and key-free:

| Variable | Default | Effect |
| --- | --- | --- |
| `ENABLE_TEXT_LLM` | `0` | `1` lets an LLM polish rationale/creative text (decisions stay solver-driven; re-run evaluator after) |
| `GEMINI_API_KEY` / `GROQ_API_KEY` / `ANTHROPIC_API_KEY` / `OPENAI_API_KEY` | — | Enables live cloud vision (and text LLM if enabled); auto-detected in that priority order for vision |
| `MODEL_PROVIDER` / `MODEL_NAME` | auto | Text model override |
| `VISION_MODEL_PROVIDER` / `VISION_MODEL_NAME` | auto (Gemini preferred) | Vision model override |
| `VISION_MAX_CALLS` | budget-capped | Max cloud vision calls per run; then local inspection takes over (also on quota 429) |
| `LOCAL_CAPTION` | `0` | Optional local captioning (large download, off by default) |

Paths are resolved relative to `code/` (`Config.DATASET_PATH`, `Config.OUTPUT_PATH`),
so `py main.py` works from `code/` regardless of where the repo is cloned.

---

## Optional Web Dashboard (`webapp/`)

A separate React (Vite) + Express app for browsing requests, plans, creatives, traces,
and evaluation results, and for triggering real Python runs. It is **not** part of the
submission (`code.zip` excludes `node_modules/`); see `webapp/README.md`.

```bash
cd webapp
npm install
cp .env.example .env        # PORT=4000, CLIENT_ORIGIN, JWT_SECRET
npm run dev                 # frontend http://localhost:5173 · API http://localhost:4000
npm run build && npm start  # production
```

On Windows PowerShell, if `npm` is blocked by the execution policy, use `npm.cmd`.

---

## Reproducibility & Nondeterminism

- **Deterministic core:** all allocations, metrics, cap/guardrail checks, and (by
  default) all written text use `Decimal` arithmetic and fixed tie-breaking — the
  submitted `output.csv` is byte-reproducible from the same inputs with no API key.
- **Optional cloud vision** can change only creative *descriptions/recommendations*,
  never numeric allocations. Calls use temperature 0.1 and are cached per `ad_id`
  (cloud) / per media digest (local) under `code/.cache/`; a quota error switches the
  remainder of the run to local inspection.
- **`ENABLE_TEXT_LLM=1`** makes rationale wording model-dependent — if you enable it,
  re-run the evaluator and regenerate `usage_report.md` from that same run.
- Token counts/costs in `usage_report.md` always describe the final full-dataset run
  that produced the submitted `output.csv` (0 calls / $0 in deterministic mode).

---

## Testing

Plain-script tests (no pytest required), run from `code/`:

```bash
py test_loader.py            # DB loading, AsOfView cutoff, CSV writer
py test_solver.py            # allocation ranking, caps, secondary-limit operators
py test_request_reader.py    # constraint parsing
py test_agent.py             # single-request end-to-end
py test_invariants.py        # schema, budget reconciliation, null-vs-zero, perturbation invariance
py run_sample.py             # agent over the 37 samples → sample_agent_output.csv
py evaluator.py --sample     # evaluator against the golden samples
```

Run `py main.py` for the full 500-case pipeline + evaluator report.

---

## Submission Artifacts

Prepared at the repo root per [`SUBMISSION.md`](./SUBMISSION.md) — never hand-edit
`output.csv`; fix the code and rerun instead:

| Artifact | Contents |
| --- | --- |
| `code.zip` | Contents of `code/` (agent, evaluator, tests, `requirements.txt`, this solution's README, `evaluation/evaluation.md` + `usage_report.md`, scored traces) — excluding venvs, caches, `.env` |
| `output.csv` | Generated plans for the 500 scored requests |
| `chat_transcript.zip` | `log.txt` (development transcript, `AGENTS.md` format) + `agent-trace.zip` at archive root |

```bash
# macOS/Linux — fresh archive from the repo root
mv code.zip code.zip.bak 2>/dev/null; (cd code && zip -r ../code.zip . -x '__pycache__/*' '*/__pycache__/*' '.venv/*' '*/.venv/*' 'node_modules/*' '*/node_modules/*' '.env' '.cache/*')
python3 -m zipfile -c chat_transcript.zip log.txt agent-trace.zip
```

**Windows:** `Compress-Archive -Path .\code\* -DestinationPath .\code.zip` (after
removing/moving any prior `code.zip`), then verify with
`python -m zipfile -l code.zip`. Upload manually on the HackerRank challenge page or
via Orchestrate MCP — see `SUBMISSION.md` for both paths and deadlines.

---

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `ModuleNotFoundError` | Activate the venv and reinstall: `pip install -r code/requirements.txt` (run `main.py` from `code/`) |
| `npm` blocked in PowerShell | Use `npm.cmd`, or `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| Cloud vision quota errors (429) | Expected on free tiers — the agent switches to local OCR automatically; lower `VISION_MAX_CALLS` |
| Output rows ≠ 500 | Rerun `py main.py` from `code/`; confirm `dataset/marketing_requests.csv` is unmodified (500 rows) |
| Changed text after enabling LLM features | Set `ENABLE_TEXT_LLM=0` for byte-identical reproduction, then rerun the evaluator |
