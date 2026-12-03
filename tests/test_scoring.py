from jobpilot.config import CandidateConfig
from jobpilot.nlp.similarity import Similarity
from jobpilot.scoring import Scorer, required_years, seniority_score, title_score

GOOD_JD = """Junior Data Analyst. You will build Power BI dashboards, write SQL queries, maintain Excel reports
and KPI reporting for stakeholders. Data validation and data quality checks. Process improvement."""
BAD_JD = """Senior Mechanical Engineer. 8+ years of experience designing HVAC systems with AutoCAD and SolidWorks,
leading site teams and managing contractors."""


def test_required_years():
    assert required_years("Minimum 5+ years of commercial experience in SQL") == 5
    assert required_years("2-3 years experience and 5 years' experience preferred") == 2
    assert required_years("No experience needed") is None


def test_seniority():
    assert seniority_score("Senior Data Analyst", "", 1.5) < 0.3
    assert seniority_score("Head of Data", "", 1.5) == 0
    assert seniority_score("Graduate Business Analyst", "", 1.5) == 1.0
    assert seniority_score("Data Analyst", "5+ years of experience required", 1.5) < 0.3


def test_title_score():
    targets = ["Data Analyst", "Business Analyst"]
    assert title_score("Junior Data Analyst (Hybrid)", targets) == 1.0
    assert title_score("Chef de Partie", targets) < 0.5


def test_scorer_ranks_good_above_bad():
    resume = {
        "basics": {"summary": "Analyst with Power BI, SQL, Excel dashboards and KPI reporting."},
        "work": [{"position": "Quality Auditor", "highlights": ["Created analytical reports on quality metrics.", "Data validation."]}],
        "skills": [{"name": "Tools", "keywords": ["Power BI", "SQL", "Excel", "Process improvement"]}],
    }
    cand = CandidateConfig(name="t", target_titles=["Data Analyst"], years_experience=1.5)
    s = Scorer(cand, resume, similarity=Similarity("tfidf"))
    good, bad = s.score_many([("Junior Data Analyst", "Acme", GOOD_JD), ("Senior Mechanical Engineer", "B", BAD_JD)])
    assert good.score > 65 > bad.score
    assert "Power BI" in good.matched_skills and "SQL" in good.matched_skills
    assert set(good.breakdown) >= {"semantic", "skills", "title", "seniority"}


def test_sponsor_boost():
    class Reg:
        def match(self, name):
            return "ACME LTD" if "acme" in name.lower() else None

    cand = CandidateConfig(name="t", target_titles=["Data Analyst"], needs_sponsorship=True)
    s = Scorer(cand, {"basics": {"summary": "SQL"}}, similarity=Similarity("tfidf"), sponsors=Reg())
    a, b = s.score_many([("Data Analyst", "Acme Ltd", "SQL"), ("Data Analyst", "Other", "SQL")])
    assert a.sponsor is True and b.sponsor is False
    assert a.score > b.score
