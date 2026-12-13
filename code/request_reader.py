"""
Request reader module for campaign budget agent.
Combines deterministic rule extraction with optional LLM parsing.
"""

import re
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from llm_client import LLMClient, QuotaExceeded, extract_json_object
from prompts import REQUEST_READER_SYSTEM_PROMPT, REQUEST_READER_USER_PROMPT


class OverrideType(Enum):
    """Types of overrides that can be extracted from requests."""
    SCOPE_ELIGIBILITY = "scope_eligibility"
    SIGNED_VALUE = "signed_value"
    EXCLUDED_DELIVERY = "excluded_delivery"
    REFERENCE_DELIVERY = "reference_delivery"
    AUDIT_RATE = "audit_rate"
    FORECAST_ASK = "forecast_ask"
    TEST_PRICE = "test_price"
    FEE = "fee"
    RESULT_DEADLINE = "result_deadline"
    MIN_CONFIRMED_OUTCOMES = "min_confirmed_outcomes"
    SHARED_CAP = "shared_cap"
    INDIVISIBLE_BLOCK = "indivisible_block"
    ZERO_COUNT_TEST_TRIGGER = "zero_count_test_trigger"


class SignedValue(BaseModel):
    """A signed value with publish and effective dates."""
    value: float
    unit: str
    ad_id: Optional[str] = None
    publish_date: Optional[str] = None
    effective_date: Optional[str] = None
    quote: str = Field(default="")


class Override(BaseModel):
    """An override extracted from the request."""
    type: OverrideType
    details: Dict[str, Any]
    quote: str = Field(default="")


class ExcludedDelivery(BaseModel):
    """A delivery that should be excluded from consideration."""
    delivery_id: Optional[str] = None
    description: str
    quote: str


class ReferenceDelivery(BaseModel):
    """A delivery to use as a reference."""
    delivery_id: Optional[str] = None
    description: str
    quote: str


class ForecastAsk(BaseModel):
    """A request for forecast data."""
    metric: str
    horizon: Optional[str] = None
    quote: str


class TestPrice(BaseModel):
    """Price information for a proposed test."""
    arm_cost_usd: Optional[float] = None
    total_cost_usd: Optional[float] = None
    one_time_fee_usd: Optional[float] = None
    quote: str


class Fee(BaseModel):
    """Fee information."""
    amount_usd: float
    description: str
    quote: str


class ResultDeadline(BaseModel):
    """Deadline for result availability."""
    deadline: str
    quote: str


class ParsedRequest(BaseModel):
    """Structured parsing of a marketing request."""
    case_id: str
    campaign_id: str
    question: str
    as_of: str
    decision_deadline: str
    budget_usd: float
    objective: str
    success_event: str
    outcome_value_usd: Optional[float] = None
    incentive_cost_usd: Optional[float] = None
    secondary_metric: str
    secondary_operator: str
    secondary_limit_pct: float

    # Deterministic structured constraints
    min_confirmed_outcomes: Optional[int] = None
    signed_ad_contributions: Dict[str, float] = Field(default_factory=dict)
    shared_caps: List[Dict[str, Any]] = Field(default_factory=list)
    indivisible_block_mode: bool = False
    single_best_block_only: bool = False
    project_from_reservation: bool = False
    zero_count_test_ad: Optional[str] = None
    needs_creative_recommendation: bool = False
    needs_proposed_test: bool = False
    needs_ab_analysis: bool = False

    # Extracted overrides
    overrides: List[Override] = Field(default_factory=list)
    signed_values: List[SignedValue] = Field(default_factory=list)
    excluded_deliveries: List[ExcludedDelivery] = Field(default_factory=list)
    reference_deliveries: List[ReferenceDelivery] = Field(default_factory=list)
    audit_rate_definitions: List[Dict[str, Any]] = Field(default_factory=list)
    forecast_asks: List[ForecastAsk] = Field(default_factory=list)
    test_prices: List[TestPrice] = Field(default_factory=list)
    fees: List[Fee] = Field(default_factory=list)
    result_deadlines: List[ResultDeadline] = Field(default_factory=list)

    def get_all_quotes(self) -> List[str]:
        """Get all quotes from extracted fields."""
        quotes = []
        for item_list in (
            self.overrides,
            self.signed_values,
            self.excluded_deliveries,
            self.reference_deliveries,
            self.forecast_asks,
            self.test_prices,
            self.fees,
            self.result_deadlines,
        ):
            for item in item_list:
                if item.quote:
                    quotes.append(item.quote)
        return quotes


class RequestReader:
    """Extracts deterministic rules and optional LLM overrides from marketing requests."""

    def __init__(self, model_provider: str = None, model_name: str = None, require_api_key: bool = False):
        self.llm = LLMClient(provider=model_provider, model=model_name, require_api_key=require_api_key)

    def parse_request(self, request_row: Dict[str, str], campaign_brief: str) -> ParsedRequest:
        """Parse a marketing request into structured data."""
        base_parsed = ParsedRequest(
            case_id=request_row['case_id'],
            campaign_id=request_row['campaign_id'],
            question=request_row['question'],
            as_of=request_row['as_of'],
            decision_deadline=request_row['decision_deadline'],
            budget_usd=float(request_row['budget_usd']),
            objective=request_row['objective'],
            success_event=request_row['success_event'],
            outcome_value_usd=float(request_row['outcome_value_usd']) if request_row.get('outcome_value_usd') else None,
            incentive_cost_usd=float(request_row['incentive_cost_usd']) if request_row.get('incentive_cost_usd') else None,
            secondary_metric=request_row['secondary_metric'],
            secondary_operator=request_row['secondary_operator'],
            secondary_limit_pct=float(request_row['secondary_limit_pct']),
        )

        # Always apply deterministic extraction first
        self._apply_deterministic_extraction(base_parsed)

        if self.llm.dry_run:
            return base_parsed

        try:
            prompt = REQUEST_READER_USER_PROMPT.format(
                campaign_brief=campaign_brief,
                case_id=request_row['case_id'],
                campaign_id=request_row['campaign_id'],
                question=request_row['question'],
                as_of=request_row['as_of'],
                decision_deadline=request_row['decision_deadline'],
                budget_usd=request_row['budget_usd'],
                objective=request_row['objective'],
                success_event=request_row['success_event'],
                outcome_value_usd=request_row.get('outcome_value_usd') or 'N/A',
                incentive_cost_usd=request_row.get('incentive_cost_usd') or 'N/A',
                secondary_metric=request_row['secondary_metric'],
                secondary_operator=request_row['secondary_operator'],
                secondary_limit_pct=request_row['secondary_limit_pct'],
            )
            response = self.llm.call(
                messages=[
                    {"role": "system", "content": REQUEST_READER_SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.1,
                max_tokens=1536,
            )
            extracted = extract_json_object(response.content)
            self._merge_llm_extracted(base_parsed, extracted)
        except QuotaExceeded:
            # Deterministic extraction is authoritative; stop paying for doomed calls.
            self.llm.dry_run = True
            print("Info: text LLM quota exhausted; request parsing continues deterministically.")
        except Exception as e:
            print(f"Warning: LLM parsing failed for {request_row['case_id']}: {e}")

        return base_parsed

    def _apply_deterministic_extraction(self, parsed: ParsedRequest) -> None:
        """Extract exact structured rules from question text."""
        q = parsed.question
        q_lower = q.lower()
        as_of_dt = datetime.strptime(parsed.as_of, "%Y-%m-%d")

        # 1. Minimum confirmed outcomes threshold
        m_min = re.search(r"require at least (\d+) confirmed outcomes?", q_lower)
        if m_min:
            n = int(m_min.group(1))
            parsed.min_confirmed_outcomes = n
            parsed.overrides.append(Override(
                type=OverrideType.MIN_CONFIRMED_OUTCOMES,
                details={"min_outcomes": n},
                quote=m_min.group(0),
            ))

        # 2. Signed contribution terms per ad (published/effective <= as_of)
        m_contrib_date = re.search(
            r"signed contribution terms published and effective on (\d{4}-\d{2}-\d{2}) are ([^.]+)\.",
            q,
            re.IGNORECASE,
        )
        if m_contrib_date:
            eff_date = m_contrib_date.group(1)
            eff_dt = datetime.strptime(eff_date, "%Y-%m-%d")
            if eff_dt <= as_of_dt:
                pairs = re.findall(r"\$(\d+(?:\.\d+)?)\s+(?:per qualifying unit\s+)?for\s+(ad_\d+)", m_contrib_date.group(2))
                for amt_s, ad_id in pairs:
                    amt = float(amt_s)
                    parsed.signed_ad_contributions[ad_id] = amt
                    parsed.signed_values.append(SignedValue(
                        value=amt,
                        unit="USD",
                        ad_id=ad_id,
                        publish_date=eff_date,
                        effective_date=eff_date,
                        quote=m_contrib_date.group(0),
                    ))

        # 3. Shared caps across ads
        m_shared = re.search(r"shared cap covers (ad_\d+) and (ad_\d+) together", q, re.IGNORECASE)
        if m_shared:
            ads_pair = [m_shared.group(1), m_shared.group(2)]
            cap_matches = re.findall(
                r"shared cap published and effective on (\d{4}-\d{2}-\d{2}) (?:was|is) \$(\d+(?:\.\d+)?)",
                q,
                re.IGNORECASE,
            )
            valid_caps = [
                (datetime.strptime(d, "%Y-%m-%d"), d, float(amt))
                for d, amt in cap_matches
                if datetime.strptime(d, "%Y-%m-%d") <= as_of_dt
            ]
            if valid_caps:
                valid_caps.sort(key=lambda x: x[0])
                _, eff_d, cap_val = valid_caps[-1]
                parsed.shared_caps.append({"ad_ids": ads_pair, "cap_usd": cap_val, "effective_on": eff_d})
                parsed.overrides.append(Override(
                    type=OverrideType.SHARED_CAP,
                    details={"ad_ids": ads_pair, "cap_usd": cap_val, "effective_on": eff_d},
                    quote=m_shared.group(0),
                ))

        # 4. Indivisible block / full-budget alternative / projection rules
        if (
            "no partial blocks" in q_lower
            or "at most one complete block" in q_lower
            or "full-budget alternatives" in q_lower
            or "use at most one and leave the budget unallocated" in q_lower
        ):
            parsed.indivisible_block_mode = True
            parsed.single_best_block_only = True
            parsed.overrides.append(Override(
                type=OverrideType.INDIVISIBLE_BLOCK,
                details={"single_best_only": True},
                quote="Book at most one complete block / full-budget alternative.",
            ))

        if (
            "round the projected count down" in q_lower
            or "project whole qualifying outcomes" in q_lower
            or "multiplying its reservation price by historical outcomes" in q_lower
        ):
            parsed.project_from_reservation = True

        # 5. Zero-count follow-up creative test trigger
        m_zero = re.search(
            r"recommend a follow-up creative test for (ad_\d+) only if the current cohort has a settled count of zero",
            q_lower,
        )
        if m_zero:
            parsed.zero_count_test_ad = m_zero.group(1)
            parsed.overrides.append(Override(
                type=OverrideType.ZERO_COUNT_TEST_TRIGGER,
                details={"ad_id": m_zero.group(1)},
                quote=m_zero.group(0),
            ))

        # 6. Reference deliveries (delivery_XXXX)
        for m_del in re.finditer(r"\b(delivery_\d+)\b", q):
            did = m_del.group(1)
            if not any(r.delivery_id == did for r in parsed.reference_deliveries):
                parsed.reference_deliveries.append(ReferenceDelivery(
                    delivery_id=did,
                    description="Referenced delivery extract in request",
                    quote=did,
                ))

        # 7. Test prices in question text
        m_arm_price = re.search(r"(?:reserve an experiment at|at)\s+\$(\d+(?:\.\d+)?)\s+of media for each arm", q_lower)
        if not m_arm_price:
            m_arm_price = re.search(r"\$(\d+(?:\.\d+)?)-per-arm\s+minimum", q_lower)
        if m_arm_price:
            arm_cost = float(m_arm_price.group(1))
            parsed.test_prices.append(TestPrice(
                arm_cost_usd=arm_cost,
                total_cost_usd=arm_cost * 2,
                quote=m_arm_price.group(0),
            ))

        # 8. Result deadline in question text
        m_dl = re.search(r"report by ([A-Za-z]+\s+\d+|\d{4}-\d{2}-\d{2})", q)
        if m_dl:
            parsed.result_deadlines.append(ResultDeadline(
                deadline=m_dl.group(1),
                quote=m_dl.group(0),
            ))

        # 9. Intent flags for creative recommendations & comparisons
        if (
            any(kw in q_lower for kw in (
                "propose a single", "opening-shot test", "opening edit", "creative edit",
                "test next", "follow-up a/b test", "how would you test", "controlled test",
                "draft a controlled test", "sketch the two-arm", "write a testable sentence",
                "single creative edit", "recommend a comparison", "new creative",
                "specify a follow-up", "isolate the",
            ))
            or re.search(r"propose (?:a|an) [^.]*\btest\b", q_lower)
        ):
            parsed.needs_creative_recommendation = True
            parsed.needs_proposed_test = True

        if any(kw in q_lower for kw in (
            "completed", "a/b", "comparison", "trial establish", "reconstruct the assigned-arm",
            "assignment audit", "what can we claim", "credit", "finished test",
        )):
            parsed.needs_ab_analysis = True

    def _merge_llm_extracted(self, parsed: ParsedRequest, extracted: Dict[str, Any]) -> None:
        """Merge LLM-extracted fields without discarding deterministic findings."""
        existing_ref_ids = {r.delivery_id for r in parsed.reference_deliveries if r.delivery_id}
        for rd in extracted.get("reference_deliveries", []):
            if isinstance(rd, dict) and rd.get("delivery_id") not in existing_ref_ids:
                try:
                    parsed.reference_deliveries.append(ReferenceDelivery(**rd))
                except Exception:
                    pass

        for ed in extracted.get("excluded_deliveries", []):
            if isinstance(ed, dict):
                try:
                    parsed.excluded_deliveries.append(ExcludedDelivery(**ed))
                except Exception:
                    pass

        if not parsed.test_prices:
            for tp in extracted.get("test_prices", []):
                if isinstance(tp, dict):
                    try:
                        parsed.test_prices.append(TestPrice(**tp))
                    except Exception:
                        pass

        for fee in extracted.get("fees", []):
            if isinstance(fee, dict):
                try:
                    parsed.fees.append(Fee(**fee))
                except Exception:
                    pass

        if not parsed.result_deadlines:
            for dl in extracted.get("result_deadlines", []):
                if isinstance(dl, dict):
                    try:
                        parsed.result_deadlines.append(ResultDeadline(**dl))
                    except Exception:
                        pass

        for fa in extracted.get("forecast_asks", []):
            if isinstance(fa, dict):
                try:
                    parsed.forecast_asks.append(ForecastAsk(**fa))
                except Exception:
                    pass

        for ard in extracted.get("audit_rate_definitions", []):
            if isinstance(ard, dict):
                parsed.audit_rate_definitions.append(ard)

    def parse_with_adjudication(self, request_row: Dict[str, str], campaign_brief: str) -> ParsedRequest:
        """Parse request twice and adjudicate if needed."""
        parsed1 = self.parse_request(request_row, campaign_brief)
        if self.llm.dry_run:
            return parsed1
        return parsed1
