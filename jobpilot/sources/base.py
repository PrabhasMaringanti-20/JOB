"""JobSource interface. Add a new board by subclassing JobSource and registering it in sources/__init__.py."""
from __future__ import annotations

import abc
import re
from dataclasses import dataclass, field
from datetime import datetime

import httpx


@dataclass
class JobPosting:
    source: str
    external_id: str
    title: str
    company: str
    location: str
    description: str
    url: str
    posted_at: datetime | None = None
    salary_min: float | None = None
    salary_max: float | None = None
    raw: dict = field(default_factory=dict, repr=False)


class JobSource(abc.ABC):
    name: str = "base"

    def __init__(self, client: httpx.Client | None = None):
        self.client = client or httpx.Client(timeout=30, headers={"User-Agent": "JobPilot/0.1 (personal job search)"})

    @abc.abstractmethod
    def enabled(self) -> bool:
        """True when the source has the credentials/config it needs."""

    @abc.abstractmethod
    def search(self, query: str, *, location: str = "", max_age_days: int = 3, limit: int = 50) -> list[JobPosting]:
        """Return live postings for a free-text query."""

    def enrich(self, job: "JobPosting") -> None:
        """Optionally fill in the full description. Called only for jobs not already stored."""


_TAG = re.compile(r"<[^>]+>")


def strip_html(s: str) -> str:
    import html

    s = re.sub(r"<(br|/p|/li|/h\d)[^>]*>", "\n", s or "", flags=re.I)
    s = html.unescape(_TAG.sub(" ", s))
    s = re.sub(r"[ \t]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n\n", s).strip()


def parse_dt(value: str | None, *formats: str) -> datetime | None:
    if not value:
        return None
    v = value.strip()
    try:
        dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
        return dt.replace(tzinfo=None) if dt.tzinfo is None else dt.astimezone(tz=None).replace(tzinfo=None)
    except ValueError:
        pass
    for fmt in formats:
        try:
            return datetime.strptime(v, fmt)
        except ValueError:
            continue
    return None
