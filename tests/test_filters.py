from datetime import datetime, timedelta

from jobpilot.config import CandidateConfig
from jobpilot.filters import apply_filters, dedupe, dedupe_key, is_uk, norm_company, norm_title
from jobpilot.sources.base import JobPosting


def job(title="Data Analyst", company="Acme Ltd", location="London", desc="desc", days=0, source="reed", ext="1"):
    return JobPosting(source, ext, title, company, location, desc, "http://x", datetime.now() - timedelta(days=days))


def test_norm_title_strips_seniority_and_brackets():
    assert norm_title("Junior Data Analyst (Hybrid)") == "data analyst"
    assert norm_title("Graduate Business Analyst - 2026") == "business analyst 2026"


def test_norm_company():
    assert norm_company("ACME UK Limited") == norm_company("Acme Ltd") == "acme"


def test_dedupe_keeps_longest_description():
    a = job(desc="short", source="adzuna", ext="a")
    b = job(title="Junior Data Analyst", company="ACME LIMITED", desc="a much longer description", ext="b")
    c = job(title="Business Analyst", ext="c")
    out = dedupe([a, b, c])
    assert len(out) == 2
    assert any(j.external_id == "b" for j in out)
    assert dedupe_key("Acme Ltd", "Data Analyst") == dedupe_key("ACME LIMITED", "Junior Data Analyst")


def test_uk_location():
    assert is_uk("Dagenham, Essex")
    assert is_uk("London, UK")
    assert not is_uk("New York, NY")


def test_apply_filters():
    cand = CandidateConfig(name="x", exclude_keywords=["senior", "security clearance"], max_age_days=3)
    assert apply_filters(job(), cand) is None
    assert apply_filters(job(days=5), cand) == "too_old"
    assert apply_filters(job(title="Senior Data Analyst"), cand) == "excluded:senior"
    assert apply_filters(job(desc="Must hold security clearance."), cand) == "excluded:security clearance"
    assert apply_filters(job(location="Berlin, Germany"), cand).startswith("location")


def test_specific_locations():
    cand = CandidateConfig(name="x", locations=["Manchester"], remote_ok=True)
    assert apply_filters(job(location="Manchester"), cand) is None
    assert apply_filters(job(location="London"), cand).startswith("location")
    assert apply_filters(job(location="Remote, UK"), cand) is None
