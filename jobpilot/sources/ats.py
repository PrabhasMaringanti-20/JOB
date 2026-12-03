"""Greenhouse and Lever public job-board APIs for a list of company slugs (data/companies.yaml).

These return every open role at a company, so `search` filters by the query words locally.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from .base import JobPosting, JobSource, parse_dt, strip_html


def _query_hit(query: str, title: str) -> bool:
    words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2]
    t = title.lower()
    return bool(words) and sum(w in t for w in words) >= max(1, len(words) - 1)


class GreenhouseSource(JobSource):
    name = "greenhouse"
    URL = "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"

    def __init__(self, slugs: list[str], **kw):
        super().__init__(**kw)
        self.slugs = slugs
        self._cache: dict[str, list[JobPosting]] = {}

    def enabled(self) -> bool:
        return bool(self.slugs)

    def _board(self, slug: str) -> list[JobPosting]:
        if slug not in self._cache:
            r = self.client.get(self.URL.format(slug=slug))
            r.raise_for_status()
            self._cache[slug] = [self.parse(slug, j) for j in r.json().get("jobs", [])]
        return self._cache[slug]

    def search(self, query, *, location="", max_age_days=3, limit=50):
        cutoff = datetime.now() - timedelta(days=max_age_days)
        out = []
        for slug in self.slugs:
            for j in self._board(slug):
                if _query_hit(query, j.title) and (j.posted_at is None or j.posted_at >= cutoff):
                    out.append(j)
        return out[:limit]

    @staticmethod
    def parse(slug: str, x: dict) -> JobPosting:
        return JobPosting(
            source="greenhouse",
            external_id=f"{slug}:{x.get('id')}",
            title=x.get("title", ""),
            company=x.get("company_name") or slug,
            location=(x.get("location") or {}).get("name", ""),
            description=strip_html(x.get("content", "")),
            url=x.get("absolute_url", ""),
            posted_at=parse_dt(x.get("updated_at") or x.get("first_published")),
            raw=x,
        )


class LeverSource(GreenhouseSource):
    name = "lever"
    URL = "https://api.lever.co/v0/postings/{slug}?mode=json"

    def _board(self, slug: str) -> list[JobPosting]:
        if slug not in self._cache:
            r = self.client.get(self.URL.format(slug=slug))
            r.raise_for_status()
            self._cache[slug] = [self.parse(slug, j) for j in r.json()]
        return self._cache[slug]

    @staticmethod
    def parse(slug: str, x: dict) -> JobPosting:
        created = x.get("createdAt")
        desc = (x.get("descriptionPlain") or "") + "\n" + "\n".join(
            f"{l.get('text', '')}\n{strip_html(l.get('content', ''))}" for l in x.get("lists", [])
        )
        return JobPosting(
            source="lever",
            external_id=f"{slug}:{x.get('id')}",
            title=x.get("text", ""),
            company=slug,
            location=(x.get("categories") or {}).get("location", ""),
            description=desc.strip(),
            url=x.get("hostedUrl", ""),
            posted_at=datetime.fromtimestamp(created / 1000) if created else None,
            raw=x,
        )
