"""Configuration, pricing loader, and currency formatting helpers."""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env", override=False)


class Settings(BaseModel):
    """Runtime configuration resolved from environment variables and defaults."""

    base_dir: Path = BASE_DIR
    config_path: Path = BASE_DIR / "config" / "licence_prices.json"
    knowledge_base_dir: Path = BASE_DIR / "knowledge_base"
    data_dir: Path = BASE_DIR / "data"
    db_path: Path = Field(
        default_factory=lambda: BASE_DIR / os.getenv("CLOUDSAVER_DB_PATH", "data/cloudsaver.db")
    )

    llm_mode: str = Field(default_factory=lambda: os.getenv("CLOUDSAVER_LLM_MODE", "auto").lower())
    google_api_key: str = Field(
        default_factory=lambda: os.getenv("GOOGLE_API_KEY") or os.getenv("GEMINI_API_KEY") or ""
    )
    gemini_model: str = Field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite"))
    groq_api_key: str = Field(default_factory=lambda: os.getenv("GROQ_API_KEY", ""))
    groq_model: str = Field(
        default_factory=lambda: os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
    )
    openai_api_key: str = Field(default_factory=lambda: os.getenv("OPENAI_API_KEY", ""))
    openai_model: str = Field(default_factory=lambda: os.getenv("OPENAI_MODEL", "gpt-4o-mini"))

    inactive_days_threshold: int = Field(
        default_factory=lambda: int(os.getenv("CLOUDSAVER_INACTIVE_DAYS", "60"))
    )
    low_cpu_percent_threshold: float = Field(
        default_factory=lambda: float(os.getenv("CLOUDSAVER_LOW_CPU_PERCENT", "5.0"))
    )
    burst_max_cpu_guard_percent: float = Field(
        default_factory=lambda: float(os.getenv("CLOUDSAVER_BURST_MAX_CPU_PERCENT", "50.0"))
    )


def get_settings() -> Settings:
    """Return a fresh Settings instance reflecting current environment variables."""
    return Settings()


@lru_cache(maxsize=4)
def load_pricing_config(config_path: str | None = None) -> dict[str, Any]:
    """Load sample Microsoft 365 licence pricing and Azure FinOps savings parameters."""
    path = Path(config_path) if config_path else get_settings().config_path
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def format_inr(amount: float) -> str:
    """Format an amount in Indian Rupee notation cleanly (e.g., ₹1,24,500)."""
    sign = "-" if amount < 0 else ""
    rounded = int(round(abs(amount)))
    s = str(rounded)
    if len(s) <= 3:
        return f"{sign}₹{s}"
    last3 = s[-3:]
    rest = s[:-3]
    groups = []
    while len(rest) > 2:
        groups.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.append(rest)
    formatted_rest = ",".join(reversed(groups))
    return f"{sign}₹{formatted_rest},{last3}"
