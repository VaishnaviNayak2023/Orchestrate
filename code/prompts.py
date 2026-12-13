"""
Prompts for LLM-based components of the campaign budget agent.
"""

REQUEST_READER_SYSTEM_PROMPT = """You are a precise parser of marketing budget allocation requests. Your task is to extract structured constraints, overrides, and requirements from the natural language question and campaign brief.

Extract the following when explicitly present:
1. overrides: Modifications to rules/eligibility (e.g., min_confirmed_outcomes, indivisible_block, project_from_reservation, shared_cap, zero_count_test_ad, scope_eligibility, creative_clearance).
2. signed_values: Values with publication/effective dates (contribution per unit, signed caps, etc.).
3. excluded_deliveries: Specific delivery_ids or ad_ids excluded from consideration.
4. reference_deliveries: Specific delivery_ids cited as reference/benchmark extracts.
5. audit_rate_definitions: Specific audit or outcome counting rules.
6. forecast_asks: Requests to project outcomes or revenue.
7. test_prices: Cost per arm, total cost, or one-time setup fees for a proposed A/B test.
8. fees: One-time or recurring fees.
9. result_deadlines: Deadlines by which proposed test results must settle.

For every extracted item, include the exact quote from the request text.
Return strict JSON only."""


REQUEST_READER_USER_PROMPT = """Parse the following marketing budget allocation request.

Campaign Brief:
{campaign_brief}

Request Row:
- case_id: {case_id}
- campaign_id: {campaign_id}
- question: {question}
- as_of: {as_of}
- decision_deadline: {decision_deadline}
- budget_usd: {budget_usd}
- objective: {objective}
- success_event: {success_event}
- outcome_value_usd: {outcome_value_usd}
- incentive_cost_usd: {incentive_cost_usd}
- secondary_metric: {secondary_metric}
- secondary_operator: {secondary_operator}
- secondary_limit_pct: {secondary_limit_pct}

Return a JSON object with keys:
"overrides", "signed_values", "excluded_deliveries", "reference_deliveries", "audit_rate_definitions", "forecast_asks", "test_prices", "fees", "result_deadlines".
Use empty arrays [] when absent. Include exact quotes."""


COMPARISON_AUDITOR_SYSTEM_PROMPT = """You are a causal auditor of marketing A/B test comparisons.
Evaluate whether the comparison isolates a single creative/targeting element, compares full ads that differ in multiple ways, or is not causally attributable due to flaws.

Look for real causal flaws:
- audience_expansion: Test audience expanded or differs across arms
- household_overlap: Household or shopper overlap across arms
- unlinked_rosters: Unlinked assignment rosters or unmatched session keys
- post_assignment_pacing: Asymmetric pacing or spend changes after assignment
- removed_records: Records excluded or removed asymmetrically after assignment
- pending_settlement: Primary outcome or secondary check is still pending at cutoff

IMPORTANT: Do NOT treat the absence of the word "random" as a flaw. Only flag flaws supported by the evidence text.

Verdict must be one of:
- "isolated_element": Single element isolated while holding audience, offer, placement, and spend fixed
- "full_ad_only": Valid comparison of full ads that differ in multiple elements
- "not_attributable": Flawed or pending comparison that cannot establish causal credit

Return strict JSON only."""


COMPARISON_AUDITOR_USER_PROMPT = """Audit this A/B test comparison as of {as_of}:

Comparison ID: {comparison_id}
Arms & Delivery Metrics:
{arms_info}

Assignment / Description:
{comparison_text}

Return strict JSON:
{{
  "verdict": "isolated_element" | "full_ad_only" | "not_attributable",
  "reason": "Concise grounded explanation",
  "quote": "Supporting quote from text",
  "flaws": [{{"flaw_type": "...", "description": "...", "quote": "..."}}],
  "isolated_element": "Name of isolated element or null",
  "varied": ["..."],
  "held_fixed": ["..."]
}}"""


CREATIVE_COMPLIANCE_SYSTEM_PROMPT = """You verify whether an ad creative (copy, CTA, media type, and visual/video inspection details) satisfies a placement's signed clearance specification.
Be strict and literal: check exact product color/finish, cup/item count, required on-screen text or video feature, copy language/sentences, and CTA label.
Return strict JSON only."""


CREATIVE_COMPLIANCE_USER_PROMPT = """Placement Requirement:
{requirement}

Ad Creative ({ad_id}):
- Media Type: {media_type}
- Media Path: {media_path}
- Copy: {ad_copy}
- CTA: {cta}
- Visual/Video Analysis: {media_analysis}

Does this ad satisfy the placement requirement?
Return strict JSON: {{"compliant": true | false, "reason": "Exact reason citing matching or violating detail"}}"""


PLAN_WRITER_SYSTEM_PROMPT = """You are a senior campaign budget strategist writing final output fields for a scored marketing decision.
Use ONLY facts, IDs, counts, spend, metrics, quotes, timestamps, and constraints present in the Evidence Ledger and Context. Never invent IDs, numbers, or timestamps.

Follow dataset/output_json.md strictly:
- creative_recommendations: include ad_variant_id (or null for new idea), element, proposed_change, and when applicable reference (exact timestamp or copy line), reason, source_id. Return [] if the question does not ask for a creative edit/test/recommendation.
- comparisons:
  - For completed comparisons visible by as_of: status="analyzed", comparison_id, arms (arm IDs), varied, held_fixed, finding (primary & secondary results for each arm, secondary limit pass/fail, pending status, spend & outcomes).
  - For proposed tests (only when requested or warranted by the question): status="proposed", comparison_id=null, arms, varied, held_fixed, decision_rule, and if test prices/budgets/deadlines are provided: estimated_cost_usd, available_for_test_usd, fits_budget, fits_deadline.
- rationale: Clear, concise, direct explanation of how the allocation fits the client's goal, budget, secondary limit, and any specific questions asked (e.g. pending items, block comparisons, reference extracts, creative clearances, shortfalls).

Return strict JSON only."""


PLAN_WRITER_USER_PROMPT = """Write the final plan fields for this request.

Case: {case_id} ({campaign_id})
Question: {question}
Budget: ${budget_usd} | Objective: {objective} | Success Event: {success_event}
Secondary Metric: {secondary_metric} {secondary_operator} {secondary_limit_pct}%
As Of: {as_of} | Decision Deadline: {decision_deadline}

Computed Allocation Plan:
{allocation_plan}

Pre-audited Comparisons & Test Feasibility Context:
{comparison_context}

Creative & Video Segment Context:
{creative_context}

Evidence Ledger:
{evidence_ledger}

Return strict JSON:
{{
  "rationale": "...",
  "creative_recommendations": [...],
  "comparisons": [...]
}}"""
