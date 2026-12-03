from __future__ import annotations

import yaml

from ..config import DATA_DIR, Settings
from .adzuna import AdzunaSource
from .ats import GreenhouseSource, LeverSource
from .base import JobPosting, JobSource
from .reed import ReedSource

__all__ = ["JobPosting", "JobSource", "build_sources"]


def build_sources(cfg: Settings) -> list[JobSource]:
    companies = {}
    path = DATA_DIR / "companies.yaml"
    if path.exists():
        companies = yaml.safe_load(path.read_text()) or {}
    sources: list[JobSource] = [
        AdzunaSource(cfg.adzuna_app_id, cfg.adzuna_app_key),
        ReedSource(cfg.reed_api_key),
        GreenhouseSource(companies.get("greenhouse") or []),
        LeverSource(companies.get("lever") or []),
    ]
    return [s for s in sources if s.enabled()]
