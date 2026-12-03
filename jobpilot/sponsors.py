"""UK Home Office Register of Licensed Sponsors (Workers): download weekly, fuzzy-match company names."""
from __future__ import annotations

import csv
import io
import logging
import re
import time
from functools import lru_cache
from pathlib import Path

import httpx
from rapidfuzz import fuzz, process

from .config import DATA_DIR
from .filters import norm_company

log = logging.getLogger(__name__)

PAGE = "https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers"
CSV_PATH = DATA_DIR / "sponsors.csv"
MAX_AGE = 7 * 24 * 3600


def download(path: Path = CSV_PATH, client: httpx.Client | None = None) -> Path:
    client = client or httpx.Client(timeout=120, follow_redirects=True)
    page = client.get(PAGE)
    page.raise_for_status()
    m = re.search(r'href="(https://assets\.publishing\.service\.gov\.uk/[^"]+\.csv)"', page.text)
    if not m:
        raise RuntimeError("Could not find the sponsor register CSV link on gov.uk")
    r = client.get(m.group(1))
    r.raise_for_status()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(r.content)
    log.info("Downloaded sponsor register (%d bytes)", len(r.content))
    return path


def ensure_fresh(path: Path = CSV_PATH) -> Path | None:
    """Refresh if missing or older than a week. Returns None if unavailable (offline etc.)."""
    if path.exists() and time.time() - path.stat().st_mtime < MAX_AGE:
        return path
    try:
        return download(path)
    except Exception as e:
        log.warning("Sponsor register refresh failed: %s", e)
        return path if path.exists() else None


class SponsorRegister:
    THRESHOLD = 92

    def __init__(self, names: list[str]):
        self.raw = names
        self.norm = {}
        for n in names:
            k = norm_company(n)
            if k:
                self.norm.setdefault(k, n)
        self._keys = list(self.norm)

    @classmethod
    def from_csv(cls, path: Path) -> "SponsorRegister":
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        rows = csv.DictReader(io.StringIO(text))
        names = []
        for row in rows:
            route = (row.get("Route") or "").lower()
            if route and "worker" not in route:
                continue
            name = row.get("Organisation Name") or row.get("Organisation name") or ""
            if name:
                names.append(name.strip())
        return cls(names)

    def match(self, company: str) -> str | None:
        """Registered organisation name matching `company`, or None."""
        k = norm_company(company)
        if not k:
            return None
        if k in self.norm:
            return self.norm[k]
        if len(k) < 4:  # too short to fuzzy match safely
            return None
        hit = process.extractOne(k, self._keys, scorer=fuzz.token_sort_ratio, score_cutoff=self.THRESHOLD)
        return self.norm[hit[0]] if hit else None


@lru_cache
def default_register() -> SponsorRegister | None:
    path = ensure_fresh()
    return SponsorRegister.from_csv(path) if path else None
