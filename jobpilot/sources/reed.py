"""Reed.co.uk Jobs API (https://www.reed.co.uk/developers/jobseeker). Basic auth: API key as username."""
from __future__ import annotations

from datetime import datetime, timedelta

from .base import JobPosting, JobSource, parse_dt, strip_html


class ReedSource(JobSource):
    name = "reed"
    SEARCH = "https://www.reed.co.uk/api/1.0/search"
    DETAIL = "https://www.reed.co.uk/api/1.0/jobs/{id}"

    def __init__(self, api_key: str, fetch_details: bool = True, **kw):
        super().__init__(**kw)
        self.api_key = api_key
        self.fetch_details = fetch_details

    def enabled(self) -> bool:
        return bool(self.api_key)

    def search(self, query, *, location="", max_age_days=3, limit=50):
        out: list[JobPosting] = []
        skip = 0
        cutoff = datetime.now() - timedelta(days=max_age_days)
        while len(out) < limit:
            params = {"keywords": query, "resultsToTake": min(100, limit), "resultsToSkip": skip}
            if location and location.lower() not in {"uk", "united kingdom", "anywhere"}:
                params["locationName"] = location
            r = self.client.get(self.SEARCH, params=params, auth=(self.api_key, ""))
            r.raise_for_status()
            results = r.json().get("results", [])
            if not results:
                break
            for x in results:
                job = self.parse(x)
                if job.posted_at and job.posted_at < cutoff:
                    continue
                out.append(job)
            skip += len(results)
            if len(results) < params["resultsToTake"]:
                break
        return out[:limit]

    def enrich(self, job: JobPosting) -> None:
        """Search results carry a truncated description; the detail endpoint has the full JD."""
        if not self.fetch_details:
            return
        try:
            r = self.client.get(self.DETAIL.format(id=job.external_id), auth=(self.api_key, ""))
            r.raise_for_status()
            d = r.json()
            if d.get("jobDescription"):
                job.description = strip_html(d["jobDescription"])
            job.url = d.get("externalUrl") or d.get("jobUrl") or job.url
        except Exception:  # keep the snippet if details fail
            pass

    @staticmethod
    def parse(x: dict) -> JobPosting:
        return JobPosting(
            source="reed",
            external_id=str(x.get("jobId")),
            title=x.get("jobTitle", ""),
            company=x.get("employerName", ""),
            location=x.get("locationName", ""),
            description=strip_html(x.get("jobDescription", "")),
            url=x.get("jobUrl", ""),
            posted_at=parse_dt(x.get("date"), "%d/%m/%Y"),
            salary_min=x.get("minimumSalary"),
            salary_max=x.get("maximumSalary"),
            raw=x,
        )
