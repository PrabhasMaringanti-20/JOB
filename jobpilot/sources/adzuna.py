"""Adzuna API (https://developer.adzuna.com/), country gb."""
from __future__ import annotations

from .base import JobPosting, JobSource, parse_dt, strip_html


class AdzunaSource(JobSource):
    name = "adzuna"
    BASE = "https://api.adzuna.com/v1/api/jobs/gb/search/{page}"

    def __init__(self, app_id: str, app_key: str, **kw):
        super().__init__(**kw)
        self.app_id, self.app_key = app_id, app_key

    def enabled(self) -> bool:
        return bool(self.app_id and self.app_key)

    def search(self, query, *, location="", max_age_days=3, limit=50):
        out: list[JobPosting] = []
        page = 1
        while len(out) < limit:
            params = {
                "app_id": self.app_id,
                "app_key": self.app_key,
                "what": query,
                "results_per_page": min(50, limit),
                "max_days_old": max_age_days,
                "sort_by": "date",
                "content-type": "application/json",
            }
            if location and location.lower() not in {"uk", "united kingdom", "anywhere"}:
                params["where"] = location
            r = self.client.get(self.BASE.format(page=page), params=params)
            r.raise_for_status()
            results = r.json().get("results", [])
            if not results:
                break
            out.extend(self.parse(x) for x in results)
            page += 1
            if len(results) < params["results_per_page"]:
                break
        return out[:limit]

    @staticmethod
    def parse(x: dict) -> JobPosting:
        return JobPosting(
            source="adzuna",
            external_id=str(x.get("id")),
            title=strip_html(x.get("title", "")),
            company=(x.get("company") or {}).get("display_name", ""),
            location=(x.get("location") or {}).get("display_name", ""),
            # Adzuna only returns a snippet; the full JD is on the redirect page.
            description=strip_html(x.get("description", "")),
            url=x.get("redirect_url", ""),
            posted_at=parse_dt(x.get("created")),
            salary_min=x.get("salary_min"),
            salary_max=x.get("salary_max"),
            raw=x,
        )
