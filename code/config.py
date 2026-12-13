"""
Configuration for campaign budget agent.
Model provider settings, auto-detection, pricing, and paths.
"""

import os
from pathlib import Path
from typing import Optional

try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / ".env")
    load_dotenv(Path(__file__).parent.parent / ".env")
except ImportError:
    pass


def _detect_provider() -> tuple[str, str]:
    """Detect configured provider from environment variables."""
    explicit_provider = os.getenv("MODEL_PROVIDER")
    explicit_model = os.getenv("MODEL_NAME")
    if explicit_provider:
        defaults = {
            "gemini": "gemini-2.5-flash",
            "groq": "llama-3.3-70b-versatile",
            "anthropic": "claude-3-5-sonnet-20241022",
            "openai": "gpt-4o-mini",
        }
        return explicit_provider, explicit_model or defaults.get(explicit_provider, "gpt-4o-mini")

    if os.getenv("GEMINI_API_KEY"):
        return "gemini", explicit_model or "gemini-2.5-flash"
    if os.getenv("GROQ_API_KEY"):
        return "groq", explicit_model or "llama-3.3-70b-versatile"
    if os.getenv("ANTHROPIC_API_KEY"):
        return "anthropic", explicit_model or "claude-3-5-sonnet-20241022"
    if os.getenv("OPENAI_API_KEY"):
        return "openai", explicit_model or "gpt-4o-mini"
    return "groq", explicit_model or "llama-3.3-70b-versatile"


def _detect_vision_provider() -> tuple[str, str]:
    """Detect configured vision provider."""
    explicit_provider = os.getenv("VISION_MODEL_PROVIDER")
    explicit_model = os.getenv("VISION_MODEL_NAME")
    if explicit_provider:
        defaults = {
            "gemini": "gemini-2.5-flash",
            "anthropic": "claude-3-5-sonnet-20241022",
            "openai": "gpt-4o-mini",
            "groq": "meta-llama/llama-4-scout-17b-16e-instruct",
        }
        return explicit_provider, explicit_model or defaults.get(explicit_provider, "gemini-2.5-flash")

    if os.getenv("GEMINI_API_KEY"):
        return "gemini", "gemini-2.5-flash"
    if os.getenv("OPENAI_API_KEY"):
        return "openai", "gpt-4o-mini"
    if os.getenv("ANTHROPIC_API_KEY"):
        return "anthropic", "claude-3-5-sonnet-20241022"
    if os.getenv("GROQ_API_KEY"):
        return "groq", "meta-llama/llama-4-scout-17b-16e-instruct"
    return "gemini", "gemini-2.5-flash"


class Config:
    """Configuration for the campaign budget agent."""

    MODEL_PROVIDER, MODEL_NAME = _detect_provider()
    VISION_MODEL_PROVIDER, VISION_MODEL_NAME = _detect_vision_provider()

    # API keys (loaded from environment)
    ANTHROPIC_API_KEY: Optional[str] = os.getenv("ANTHROPIC_API_KEY")
    OPENAI_API_KEY: Optional[str] = os.getenv("OPENAI_API_KEY")
    GROQ_API_KEY: Optional[str] = os.getenv("GROQ_API_KEY")
    GEMINI_API_KEY: Optional[str] = os.getenv("GEMINI_API_KEY")

    # Data paths
    DATASET_PATH: Path = Path(__file__).parent.parent / "dataset"
    OUTPUT_PATH: Path = Path(__file__).parent.parent / "output.csv"

    # Caching
    ENABLE_CACHE: bool = True
    CACHE_DIR: Path = Path(__file__).parent / ".cache"

    # Text planning uses the deterministic writer unless explicitly enabled.
    # Vision inspection (VISION_MODEL_*) runs live whenever its key is present.
    USE_TEXT_LLM: bool = os.getenv("ENABLE_TEXT_LLM", "0") == "1"

    # Token/cost tracking
    TRACK_TOKENS: bool = True
    TOKEN_REPORT_PATH: Path = Path(__file__).parent / "evaluation" / "usage_report.md"

    # Pricing (USD per 1M tokens) - for cost estimation
    PRICING = {
        "anthropic": {
            "claude-3-5-sonnet-20241022": {"input": 3.0, "output": 15.0},
            "claude-sonnet-4-20250514": {"input": 3.0, "output": 15.0},
            "claude-3-opus-20240229": {"input": 15.0, "output": 75.0},
        },
        "openai": {
            "gpt-4o-mini": {"input": 0.15, "output": 0.60},
            "gpt-4o": {"input": 2.50, "output": 10.0},
            "gpt-4-turbo": {"input": 10.0, "output": 30.0},
        },
        "groq": {
            "llama-3.3-70b-versatile": {"input": 0.59, "output": 0.79},
            "mixtral-8x7b-32768": {"input": 0.27, "output": 0.27},
            "meta-llama/llama-4-scout-17b-16e-instruct": {"input": 0.11, "output": 0.34},
        },
        "gemini": {
            "gemini-2.5-flash": {"input": 0.15, "output": 0.60},
            "gemini-2.0-flash": {"input": 0.10, "output": 0.40},
            "gemini-2.5-pro": {"input": 1.25, "output": 10.0},
            # Newer Flash models are estimated at published 2.5 Flash rates.
            "gemini-3.5-flash": {"input": 0.15, "output": 0.60},
            "gemini-3.5-flash-lite": {"input": 0.075, "output": 0.30},
            "gemini-3.6-flash": {"input": 0.15, "output": 0.60},
            "gemini-3.7-flash": {"input": 0.15, "output": 0.60},
            "gemini-flash-latest": {"input": 0.15, "output": 0.60},
        },
    }

    @classmethod
    def get_api_key(cls, provider: str) -> Optional[str]:
        """Get API key for a provider (checks current environment dynamically as well)."""
        env_map = {
            "anthropic": ("ANTHROPIC_API_KEY", cls.ANTHROPIC_API_KEY),
            "openai": ("OPENAI_API_KEY", cls.OPENAI_API_KEY),
            "groq": ("GROQ_API_KEY", cls.GROQ_API_KEY),
            "gemini": ("GEMINI_API_KEY", cls.GEMINI_API_KEY),
        }
        if provider in env_map:
            env_name, cached_val = env_map[provider]
            return os.getenv(env_name) or cached_val
        return None

    @classmethod
    def get_pricing(cls, provider: str, model: str) -> dict:
        """Get pricing for a model."""
        return cls.PRICING.get(provider, {}).get(model, {"input": 0.0, "output": 0.0})

    @classmethod
    def ensure_cache_dir(cls) -> Path:
        """Ensure cache directory exists."""
        cls.CACHE_DIR.mkdir(parents=True, exist_ok=True)
        return cls.CACHE_DIR

    @classmethod
    def ensure_evaluation_dir(cls) -> Path:
        """Ensure evaluation directory exists."""
        eval_dir = cls.TOKEN_REPORT_PATH.parent
        eval_dir.mkdir(parents=True, exist_ok=True)
        return eval_dir
