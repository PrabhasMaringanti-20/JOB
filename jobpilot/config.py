"""Settings (from .env) and per-candidate profile config (profiles/<name>/config.yaml)."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field

ROOT = Path(os.environ.get("JOBPILOT_HOME", Path(__file__).resolve().parent.parent))
PROFILES_DIR = ROOT / "profiles"
DATA_DIR = ROOT / "data"
OUTPUT_DIR = ROOT / "output"
CACHE_DIR = DATA_DIR / "cache"

load_dotenv(ROOT / ".env")


class Settings(BaseModel):
    adzuna_app_id: str = ""
    adzuna_app_key: str = ""
    reed_api_key: str = ""
    llm_provider: str = "anthropic"
    llm_model: str = "claude-haiku-5-5"
    anthropic_api_key: str = ""
    openai_api_key: str = ""
    gemini_api_key: str = ""
    ollama_url: str = "http://localhost:11434"
    telegram_bot_token: str = ""
    db_path: str = "jobpilot.db"
    daily_run_cron: str = "30 7 * * *"
    daily_run_tz: str = "Europe/London"
    summary_cron: str = "0 21 * * *"
    summary_tz: str = "Asia/Kolkata"

    @classmethod
    def from_env(cls) -> "Settings":
        e = os.environ.get
        return cls(
            adzuna_app_id=e("ADZUNA_APP_ID", ""),
            adzuna_app_key=e("ADZUNA_APP_KEY", ""),
            reed_api_key=e("REED_API_KEY", ""),
            llm_provider=e("LLM_PROVIDER", "anthropic"),
            llm_model=e("LLM_MODEL", "claude-haiku-5-5"),
            anthropic_api_key=e("ANTHROPIC_API_KEY", ""),
            openai_api_key=e("OPENAI_API_KEY", ""),
            gemini_api_key=e("GEMINI_API_KEY", ""),
            ollama_url=e("OLLAMA_URL", "http://localhost:11434"),
            telegram_bot_token=e("TELEGRAM_BOT_TOKEN", ""),
            db_path=e("JOBPILOT_DB", "jobpilot.db"),
            daily_run_cron=e("DAILY_RUN_CRON", "30 7 * * *"),
            daily_run_tz=e("DAILY_RUN_TZ", "Europe/London"),
            summary_cron=e("SUMMARY_CRON", "0 21 * * *"),
            summary_tz=e("SUMMARY_TZ", "Asia/Kolkata"),
        )


@lru_cache
def settings() -> Settings:
    return Settings.from_env()


class CandidateConfig(BaseModel):
    """Per-candidate preferences. See profiles/example/config.yaml."""

    name: str
    display_name: str = ""
    telegram_chat_id: str = ""
    target_titles: list[str] = Field(default_factory=list)
    # Search phrases sent to job APIs; defaults to target_titles.
    search_queries: list[str] = Field(default_factory=list)
    # "United Kingdom" / "UK" means anywhere in the UK.
    locations: list[str] = Field(default_factory=lambda: ["United Kingdom"])
    remote_ok: bool = True
    min_score: float = 65
    max_per_day: int = 20
    max_age_days: int = 3
    needs_sponsorship: bool = False
    exclude_keywords: list[str] = Field(default_factory=list)
    years_experience: float = 0
    min_salary: int | None = None

    @property
    def queries(self) -> list[str]:
        return self.search_queries or self.target_titles


def profile_dir(name: str) -> Path:
    return PROFILES_DIR / name


def load_candidate(name: str) -> CandidateConfig:
    path = profile_dir(name) / "config.yaml"
    if not path.exists():
        raise FileNotFoundError(f"No profile config at {path}. Run `jobpilot init-profile {name}`.")
    data = yaml.safe_load(path.read_text()) or {}
    data.setdefault("name", name)
    return CandidateConfig(**data)


def list_candidates() -> list[str]:
    if not PROFILES_DIR.exists():
        return []
    return sorted(
        p.name
        for p in PROFILES_DIR.iterdir()
        if p.is_dir() and p.name != "example" and (p / "config.yaml").exists()
    )
