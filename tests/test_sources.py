import httpx

from jobpilot.sources.adzuna import AdzunaSource
from jobpilot.sources.reed import ReedSource

ADZUNA = {"results": [{
    "id": "4321", "title": "Junior <strong>Data</strong> Analyst", "company": {"display_name": "Acme"},
    "location": {"display_name": "London, UK"}, "description": "SQL and Power BI...", "redirect_url": "https://adzuna/x",
    "created": "2026-12-02T09:00:00Z", "salary_min": 28000, "salary_max": 32000,
}]}
REED_SEARCH = {"results": [{
    "jobId": 99, "jobTitle": "Business Analyst", "employerName": "Beta Ltd", "locationName": "Leeds",
    "jobDescription": "Short...", "jobUrl": "https://reed/99", "date": "02/12/2026", "minimumSalary": 30000,
}]}
REED_DETAIL = {"jobDescription": "<p>Full description with <b>SQL</b></p>", "externalUrl": "https://beta/apply"}


def transport(request: httpx.Request):
    url = str(request.url)
    if "adzuna" in url:
        assert request.url.params["what"] == "data analyst"
        return httpx.Response(200, json=ADZUNA)
    if url.endswith("/jobs/99"):
        return httpx.Response(200, json=REED_DETAIL)
    if "reed" in url:
        assert request.headers["authorization"].startswith("Basic ")
        return httpx.Response(200, json=REED_SEARCH)
    return httpx.Response(404)


def client():
    return httpx.Client(transport=httpx.MockTransport(transport))


def test_adzuna_parse():
    jobs = AdzunaSource("id", "key", client=client()).search("data analyst", max_age_days=30, limit=10)
    assert len(jobs) == 1
    j = jobs[0]
    assert j.title == "Junior Data Analyst" and j.company == "Acme" and j.salary_max == 32000
    assert j.posted_at.year == 2026


def test_reed_parse_and_enrich():
    src = ReedSource("key", client=client())
    jobs = src.search("business analyst", max_age_days=3650, limit=10)
    assert len(jobs) == 1 and jobs[0].description == "Short..."
    src.enrich(jobs[0])
    assert "Full description with SQL" in jobs[0].description
    assert jobs[0].url == "https://beta/apply"
