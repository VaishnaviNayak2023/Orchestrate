"""
Unified LLM client for campaign budget agent.
Supports Anthropic, OpenAI, Groq, and Gemini (via SDK or httpx REST),
with response caching, JSON extraction, multimodal support, and shared token tracking.
"""

import base64
import hashlib
import json
import re
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from config import Config


class QuotaExceeded(RuntimeError):
    """Raised when a provider's daily/free-tier quota is exhausted (no point retrying)."""


# Once a provider:model reports a per-day quota exhaustion, every later call in
# this process fails fast instead of hammering the API. Cache lookups still run
# first, so previously cached responses remain usable.
_EXHAUSTED_MODELS: set = set()


def _post_with_retry(url: str, *, json_payload: Dict[str, Any], timeout: float, headers: Optional[Dict[str, str]] = None, max_attempts: int = 6) -> httpx.Response:
    """POST with exponential backoff for rate limits and transient network/server errors."""
    delay = 2.0
    response = None
    for attempt in range(1, max_attempts + 1):
        try:
            response = httpx.post(url, json=json_payload, headers=headers, timeout=timeout)
        except httpx.HTTPError as exc:
            if attempt == max_attempts:
                raise
            print(f"  Vision request error (attempt {attempt}/{max_attempts}): {type(exc).__name__}; retrying in {delay:.0f}s")
            time.sleep(min(delay, 30.0))
            delay = min(delay * 2, 60.0)
            continue
        if response.status_code == 429:
            body = (response.text or "").lower()
            if "per day" in body or "perday" in body:
                raise QuotaExceeded("daily request quota exhausted")
        if response.status_code not in (429, 500, 502, 503, 504):
            return response
        if attempt == max_attempts:
            break
        wait = delay
        try:
            body = json.dumps(response.json())
            match = re.search(r'"retryDelay"\s*:\s*"([0-9.]+)s"', body)
            if not match:
                match = re.search(r"retry in ([0-9.]+)s", body)
            if match:
                wait = float(match.group(1)) + 1.0
        except Exception:
            pass
        print(f"  Vision request {response.status_code} (attempt {attempt}/{max_attempts}); retrying in {min(wait, 60.0):.0f}s")
        time.sleep(min(wait, 60.0))
        delay = min(delay * 2, 60.0)
    return response


def extract_json_object(text: str) -> Dict[str, Any]:
    """Extract and parse a JSON object from raw LLM output (handling markdown fences)."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", cleaned, re.DOTALL)
    if match:
        candidate = match.group(0)
        try:
            parsed = json.loads(candidate)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            # Repair a common failure mode: trailing commas before a closing brace/bracket.
            repaired = re.sub(r",\s*([}\]])", r"\1", candidate)
            parsed = json.loads(repaired)
            if isinstance(parsed, dict):
                return parsed
    raise ValueError(f"Could not parse JSON object from LLM response: {cleaned[:200]}")


@dataclass
class LLMResponse:
    """Response from LLM with metadata."""
    content: str
    input_tokens: int
    output_tokens: int
    model: str
    provider: str
    cached: bool = False


@dataclass
class TokenUsage:
    """Track token usage across calls for a single provider:model."""
    provider: str
    model: str
    total_input_tokens: int = 0
    total_output_tokens: int = 0
    call_count: int = 0
    cache_hits: int = 0

    def add_call(self, response: LLMResponse) -> None:
        """Add a call to the usage tracking."""
        if not response.cached:
            self.total_input_tokens += response.input_tokens
            self.total_output_tokens += response.output_tokens
        self.call_count += 1
        if response.cached:
            self.cache_hits += 1

    def get_cost(self) -> float:
        """Calculate estimated cost in USD."""
        pricing = Config.get_pricing(self.provider, self.model)
        input_cost = (self.total_input_tokens / 1_000_000) * pricing["input"]
        output_cost = (self.total_output_tokens / 1_000_000) * pricing["output"]
        return input_cost + output_cost


class UsageTracker:
    """Shared token and cost tracker across all agent components."""

    def __init__(self):
        self.usage: Dict[str, TokenUsage] = {}
        self.request_count: int = 0

    def record(self, response: LLMResponse) -> None:
        key = f"{response.provider}:{response.model}"
        if key not in self.usage:
            self.usage[key] = TokenUsage(provider=response.provider, model=response.model)
        self.usage[key].add_call(response)

    def reset(self) -> None:
        self.usage = {}
        self.request_count = 0

    def get_report(self, num_requests: Optional[int] = None) -> str:
        """Generate usage report in markdown format matching problem_statement.md."""
        req_count = num_requests if num_requests is not None else self.request_count
        lines = [
            "# Token Usage and Cost Report\n",
            f"Generated: {datetime.now().isoformat()}\n",
            f"Requests in run: {req_count}\n\n",
        ]

        total_input = 0
        total_output = 0
        total_cost = 0.0
        total_calls = 0
        total_cache_hits = 0

        if not self.usage:
            lines.append("_No successful cloud model calls were executed in this run._\n\n")
            try:
                from local_vision import LOCAL_STATS

                if any(LOCAL_STATS.values()):
                    lines.append(
                        f"_Media was inspected locally with OCR/OpenCV at zero token cost: "
                        f"{LOCAL_STATS['images']} images, {LOCAL_STATS['videos']} videos "
                        f"({LOCAL_STATS['frames']} sampled frames); "
                        f"{LOCAL_STATS['cache_hits']} cached inspection results were reused._\n\n"
                    )
            except Exception:
                pass
        else:
            lines.append("## Per-Model Breakdown\n\n")
            lines.append("| Provider | Model | Model Calls | Cache Hits | Input Tokens | Output Tokens | Total Tokens | Estimated Cost (USD) |\n")
            lines.append("| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |\n")
            for _, u in sorted(self.usage.items()):
                tot = u.total_input_tokens + u.total_output_tokens
                cost = u.get_cost()
                lines.append(
                    f"| {u.provider} | {u.model} | {u.call_count} | {u.cache_hits} | "
                    f"{u.total_input_tokens:,} | {u.total_output_tokens:,} | {tot:,} | ${cost:.4f} |\n"
                )
                total_input += u.total_input_tokens
                total_output += u.total_output_tokens
                total_cost += cost
                total_calls += u.call_count
                total_cache_hits += u.cache_hits
            lines.append("\n")

        total_tokens = total_input + total_output
        lines.append("## Totals\n")
        lines.append(f"- Total model calls: {total_calls}\n")
        lines.append(f"- Total cache hits: {total_cache_hits}\n")
        lines.append(f"- Total input tokens: {total_input:,}\n")
        lines.append(f"- Total output tokens: {total_output:,}\n")
        lines.append(f"- Total tokens: {total_tokens:,}\n")
        lines.append(f"- Estimated total cost: ${total_cost:.4f}\n")

        if req_count > 0:
            lines.append(f"- Average tokens per request: {total_tokens / req_count:,.1f}\n")
            lines.append(f"- Estimated cost per request: ${total_cost / req_count:.6f}\n")
        elif total_calls > 0:
            lines.append(f"- Average tokens per call: {total_tokens / total_calls:,.1f}\n")
            lines.append(f"- Average cost per call: ${total_cost / total_calls:.6f}\n")

        if self.usage and not Config.USE_TEXT_LLM:
            lines.append(
                "\n_Note: the model calls above are multimodal image/video inspections. "
                "Narrative planning and allocation math ran deterministically (ENABLE_TEXT_LLM=0)._\n"
            )

        return "".join(lines)

    def save_report(self, path: Optional[Path] = None, num_requests: Optional[int] = None) -> Path:
        Config.ensure_evaluation_dir()
        target = path or Config.TOKEN_REPORT_PATH
        report = self.get_report(num_requests=num_requests)
        with open(target, 'w', encoding='utf-8') as f:
            f.write(report)
        return target


# Module-level shared tracker
GLOBAL_USAGE_TRACKER = UsageTracker()


class LLMClient:
    """Unified LLM client with caching, REST fallback, multimodal support, and shared token tracking."""

    def __init__(
        self,
        provider: str = None,
        model: str = None,
        require_api_key: bool = True,
        tracker: Optional[UsageTracker] = None,
    ):
        self.provider = provider or Config.MODEL_PROVIDER
        self.model = model or Config.MODEL_NAME
        self.api_key = Config.get_api_key(self.provider)
        self.require_api_key = require_api_key
        self.tracker = tracker or GLOBAL_USAGE_TRACKER
        self.dry_run = False
        self.client = None

        if not self.api_key:
            if require_api_key:
                raise ValueError(
                    f"API key not found for provider {self.provider}. "
                    f"Set {self.provider.upper()}_API_KEY environment variable."
                )
            else:
                self.dry_run = True
        else:
            self._init_client()

        # Local per-client usage dict preserved for backward compatibility
        self.usage: Dict[str, TokenUsage] = {}
        self.cache_dir = Config.ensure_cache_dir()
        self.enable_cache = Config.ENABLE_CACHE

    def _init_client(self) -> None:
        """Initialize provider-specific SDK if installed; REST fallback via httpx is always available."""
        if self.provider == "groq":
            try:
                from groq import Groq
                self.client = Groq(api_key=self.api_key)
            except ImportError:
                self.client = None
        elif self.provider == "anthropic":
            try:
                import anthropic
                self.client = anthropic.Anthropic(api_key=self.api_key)
            except ImportError:
                self.client = None
        elif self.provider == "openai":
            try:
                import openai
                self.client = openai.OpenAI(api_key=self.api_key)
            except ImportError:
                self.client = None
        elif self.provider == "gemini":
            self.client = None  # Uses httpx Gemini REST API directly
        else:
            raise ValueError(f"Unsupported provider: {self.provider}")

    def _get_cache_key(self, messages: List[Dict], **kwargs) -> str:
        cache_data = {
            "provider": self.provider,
            "model": self.model,
            "messages": messages,
            **kwargs,
        }
        cache_str = json.dumps(cache_data, sort_keys=True, default=str)
        return hashlib.sha256(cache_str.encode("utf-8")).hexdigest()

    def _get_cache_file(self, cache_key: str) -> Path:
        return self.cache_dir / f"{cache_key}.json"

    def _load_from_cache(self, cache_key: str) -> Optional[LLMResponse]:
        if not self.enable_cache:
            return None
        cache_file = self._get_cache_file(cache_key)
        if not cache_file.exists():
            return None
        try:
            with open(cache_file, 'r', encoding='utf-8') as f:
                cache_data = json.load(f)
            return LLMResponse(
                content=cache_data["content"],
                input_tokens=cache_data["input_tokens"],
                output_tokens=cache_data["output_tokens"],
                model=cache_data["model"],
                provider=cache_data["provider"],
                cached=True,
            )
        except Exception:
            return None

    def _save_to_cache(self, cache_key: str, response: LLMResponse) -> None:
        if not self.enable_cache:
            return
        cache_file = self._get_cache_file(cache_key)
        cache_data = {
            "content": response.content,
            "input_tokens": response.input_tokens,
            "output_tokens": response.output_tokens,
            "model": response.model,
            "provider": response.provider,
            "cached_at": datetime.now().isoformat(),
        }
        with open(cache_file, 'w', encoding='utf-8') as f:
            json.dump(cache_data, f)

    def _track_usage(self, response: LLMResponse) -> None:
        key = f"{self.provider}:{self.model}"
        if key not in self.usage:
            self.usage[key] = TokenUsage(provider=self.provider, model=self.model)
        self.usage[key].add_call(response)
        self.tracker.record(response)

    def call(
        self,
        messages: List[Dict[str, Any]],
        max_tokens: int = 4096,
        temperature: float = 0.2,
        **kwargs,
    ) -> LLMResponse:
        """Call LLM with messages (supports dry-run mode and caching)."""
        if self.dry_run:
            return LLMResponse(
                content="{}",
                input_tokens=0,
                output_tokens=0,
                model=self.model,
                provider=self.provider,
                cached=False,
            )

        cache_key = self._get_cache_key(messages, max_tokens=max_tokens, temperature=temperature, **kwargs)
        cached_response = self._load_from_cache(cache_key)
        if cached_response:
            self._track_usage(cached_response)
            return cached_response

        model_key = f"{self.provider}:{self.model}"
        if model_key in _EXHAUSTED_MODELS:
            raise QuotaExceeded(f"daily request quota exhausted for {model_key}")

        try:
            if self.provider == "anthropic":
                response = self._call_anthropic(messages, max_tokens, temperature, **kwargs)
            elif self.provider == "openai":
                response = self._call_openai(messages, max_tokens, temperature, **kwargs)
            elif self.provider == "groq":
                response = self._call_groq(messages, max_tokens, temperature, **kwargs)
            elif self.provider == "gemini":
                response = self._call_gemini(messages, max_tokens, temperature, **kwargs)
            else:
                raise ValueError(f"Unsupported provider: {self.provider}")
        except QuotaExceeded:
            _EXHAUSTED_MODELS.add(model_key)
            raise

        self._save_to_cache(cache_key, response)
        self._track_usage(response)
        return response

    def call_with_media(
        self,
        prompt_text: str,
        media_file: Path,
        system_prompt: Optional[str] = None,
        max_tokens: int = 1024,
        temperature: float = 0.1,
    ) -> LLMResponse:
        """Analyze an image (.jpg/.png) or video (.mp4) using a multimodal LLM."""
        if self.dry_run:
            return LLMResponse(
                content="{}",
                input_tokens=0,
                output_tokens=0,
                model=self.model,
                provider=self.provider,
                cached=False,
            )

        suffix = media_file.suffix.lower()
        mime_map = {
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".png": "image/png",
            ".mp4": "video/mp4",
            ".mov": "video/quicktime",
        }
        mime_type = mime_map.get(suffix, "application/octet-stream")
        raw_bytes = media_file.read_bytes()
        b64 = base64.b64encode(raw_bytes).decode("ascii")
        media_hash = hashlib.sha256(raw_bytes).hexdigest()

        cache_key = self._get_cache_key(
            [{"role": "user", "content": prompt_text, "system": system_prompt}],
            media_hash=media_hash,
            max_tokens=max_tokens,
            temperature=temperature,
        )
        cached_response = self._load_from_cache(cache_key)
        if cached_response:
            self._track_usage(cached_response)
            return cached_response

        model_key = f"{self.provider}:{self.model}"
        if model_key in _EXHAUSTED_MODELS:
            raise QuotaExceeded(f"daily request quota exhausted for {model_key}")

        try:
            response = self._call_with_media_dispatch(
                mime_type, b64, suffix, prompt_text, system_prompt, max_tokens, temperature
            )
        except QuotaExceeded:
            _EXHAUSTED_MODELS.add(model_key)
            raise

        self._save_to_cache(cache_key, response)
        self._track_usage(response)
        return response

    def _call_with_media_dispatch(
        self,
        mime_type: str,
        b64: str,
        suffix: str,
        prompt_text: str,
        system_prompt: Optional[str],
        max_tokens: int,
        temperature: float,
    ) -> LLMResponse:
        if self.provider == "gemini":
            parts = []
            if system_prompt:
                parts.append({"text": system_prompt})
            parts.append({"inline_data": {"mime_type": mime_type, "data": b64}})
            parts.append({"text": prompt_text})
            response = self._call_gemini_parts(parts, max_tokens=max_tokens, temperature=temperature)
        elif self.provider in ("openai", "groq") and suffix in (".jpg", ".jpeg", ".png"):
            messages: List[Dict[str, Any]] = []
            if system_prompt:
                messages.append({"role": "system", "content": system_prompt})
            messages.append({
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt_text},
                    {"type": "image_url", "image_url": {"url": f"data:{mime_type};base64,{b64}"}},
                ],
            })
            if self.provider == "openai":
                response = self._call_openai(messages, max_tokens, temperature)
            else:
                response = self._call_groq(messages, max_tokens, temperature)
        elif self.provider == "anthropic" and suffix in (".jpg", ".jpeg", ".png"):
            messages = [{
                "role": "user",
                "content": [
                    {"type": "image", "source": {"type": "base64", "media_type": mime_type, "data": b64}},
                    {"type": "text", "text": prompt_text},
                ],
            }]
            if system_prompt:
                messages.insert(0, {"role": "system", "content": system_prompt})
            response = self._call_anthropic(messages, max_tokens, temperature)
        else:
            raise ValueError(f"Provider {self.provider} does not support media type {suffix}")
        return response

    def _call_anthropic(self, messages: List[Dict], max_tokens: int, temperature: float, **kwargs) -> LLMResponse:
        system_messages = [m["content"] for m in messages if m["role"] == "system"]
        user_messages = [m for m in messages if m["role"] != "system"]
        if self.client is not None:
            response = self.client.messages.create(
                model=self.model,
                system=system_messages[0] if system_messages else None,
                messages=user_messages,
                max_tokens=max_tokens,
                temperature=temperature,
                **kwargs,
            )
            return LLMResponse(
                content=response.content[0].text,
                input_tokens=response.usage.input_tokens,
                output_tokens=response.usage.output_tokens,
                model=self.model,
                provider=self.provider,
            )
        payload: Dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "messages": user_messages,
        }
        if system_messages:
            payload["system"] = system_messages[0]
        r = httpx.post(
            "https://api.anthropic.com/v1/messages",
            headers={
                "x-api-key": self.api_key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            json=payload,
            timeout=60.0,
        )
        r.raise_for_status()
        data = r.json()
        return LLMResponse(
            content=data["content"][0]["text"],
            input_tokens=data.get("usage", {}).get("input_tokens", 0),
            output_tokens=data.get("usage", {}).get("output_tokens", 0),
            model=self.model,
            provider=self.provider,
        )

    def _call_openai(self, messages: List[Dict], max_tokens: int, temperature: float, **kwargs) -> LLMResponse:
        if self.client is not None:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
                **kwargs,
            )
            return LLMResponse(
                content=response.choices[0].message.content,
                input_tokens=response.usage.prompt_tokens,
                output_tokens=response.usage.completion_tokens,
                model=self.model,
                provider=self.provider,
            )
        r = httpx.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            json={
                "model": self.model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            },
            timeout=60.0,
        )
        r.raise_for_status()
        data = r.json()
        return LLMResponse(
            content=data["choices"][0]["message"]["content"],
            input_tokens=data.get("usage", {}).get("prompt_tokens", 0),
            output_tokens=data.get("usage", {}).get("completion_tokens", 0),
            model=self.model,
            provider=self.provider,
        )

    def _call_groq(self, messages: List[Dict], max_tokens: int, temperature: float, **kwargs) -> LLMResponse:
        if self.client is not None:
            response = self.client.chat.completions.create(
                model=self.model,
                messages=messages,
                max_tokens=max_tokens,
                temperature=temperature,
                **kwargs,
            )
            return LLMResponse(
                content=response.choices[0].message.content,
                input_tokens=response.usage.prompt_tokens,
                output_tokens=response.usage.completion_tokens,
                model=self.model,
                provider=self.provider,
            )
        r = httpx.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            json={
                "model": self.model,
                "messages": messages,
                "max_tokens": max_tokens,
                "temperature": temperature,
            },
            timeout=60.0,
        )
        r.raise_for_status()
        data = r.json()
        return LLMResponse(
            content=data["choices"][0]["message"]["content"],
            input_tokens=data.get("usage", {}).get("prompt_tokens", 0),
            output_tokens=data.get("usage", {}).get("completion_tokens", 0),
            model=self.model,
            provider=self.provider,
        )

    def _call_gemini(self, messages: List[Dict], max_tokens: int, temperature: float, **kwargs) -> LLMResponse:
        system_msgs = [m["content"] for m in messages if m["role"] == "system"]
        contents = []
        for m in messages:
            if m["role"] == "system":
                continue
            role = "model" if m["role"] == "assistant" else "user"
            contents.append({"role": role, "parts": [{"text": m["content"]}]})
        payload: Dict[str, Any] = {
            "contents": contents,
            "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature},
        }
        if "flash" in self.model.lower():
            payload["generationConfig"]["thinkingConfig"] = {"thinkingBudget": 0}
        if system_msgs:
            payload["systemInstruction"] = {"parts": [{"text": "\n".join(system_msgs)}]}
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        r = _post_with_retry(url, json_payload=payload, timeout=90.0, headers={"x-goog-api-key": self.api_key})
        r.raise_for_status()
        data = r.json()
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        usage = data.get("usageMetadata", {})
        return LLMResponse(
            content=text,
            input_tokens=usage.get("promptTokenCount", 0),
            output_tokens=usage.get("candidatesTokenCount", 0),
            model=self.model,
            provider=self.provider,
        )

    def _call_gemini_parts(self, parts: List[Dict], max_tokens: int, temperature: float) -> LLMResponse:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        payload = {
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature},
        }
        if "flash" in self.model.lower():
            payload["generationConfig"]["thinkingConfig"] = {"thinkingBudget": 0}
        r = _post_with_retry(url, json_payload=payload, timeout=120.0, headers={"x-goog-api-key": self.api_key})
        r.raise_for_status()
        data = r.json()
        text = data["candidates"][0]["content"]["parts"][0]["text"]
        usage = data.get("usageMetadata", {})
        return LLMResponse(
            content=text,
            input_tokens=usage.get("promptTokenCount", 0),
            output_tokens=usage.get("candidatesTokenCount", 0),
            model=self.model,
            provider=self.provider,
        )

    def get_usage_report(self, num_requests: Optional[int] = None) -> str:
        """Generate aggregated usage report in markdown format."""
        return self.tracker.get_report(num_requests=num_requests)

    def save_usage_report(self, num_requests: Optional[int] = None) -> None:
        """Save aggregated usage report to file."""
        self.tracker.save_report(num_requests=num_requests)
