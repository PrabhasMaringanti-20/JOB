import copy

from jobpilot.resume.validator import validate


def test_rephrase_passes(example_resume):
    t = copy.deepcopy(example_resume)
    t["basics"]["summary"] = "Python developer with machine learning and NLP projects, and REST APIs built with FastAPI."
    t["work"][0]["highlights"] = list(reversed(t["work"][0]["highlights"]))
    cover = "Dear Hiring Manager,\nI built REST APIs in Python with FastAPI at Example Tech Ltd and would bring that to Acme.\nKind regards,\nAlex Example"
    assert validate(example_resume, t, cover, allowed_context="Acme Python Developer") == []


def test_new_skill_fails(example_resume):
    t = copy.deepcopy(example_resume)
    t["work"][0]["highlights"][0] = "Built REST APIs in Python with FastAPI, Kubernetes and PostgreSQL serving 3 internal tools."
    problems = validate(example_resume, t)
    assert any("Kubernetes" in p for p in problems)


def test_new_number_fails(example_resume):
    t = copy.deepcopy(example_resume)
    t["work"][0]["highlights"][1] = "Wrote unit tests with pytest, raising coverage from 40% to 95%."
    assert any("95" in p for p in validate(example_resume, t))


def test_new_company_fails(example_resume):
    t = copy.deepcopy(example_resume)
    t["basics"]["summary"] += " Previously consulted for Barclays."
    assert any("barclays" in p for p in validate(example_resume, t))


def test_changed_dates_and_titles_fail(example_resume):
    t = copy.deepcopy(example_resume)
    t["work"][0]["position"] = "Senior Software Engineer"
    t["work"][0]["startDate"] = "2023-01"
    problems = validate(example_resume, t)
    assert any("position" in p for p in problems) and any("startDate" in p for p in problems)


def test_extra_bullets_fail(example_resume):
    t = copy.deepcopy(example_resume)
    t["work"][0]["highlights"].append("Built REST APIs in Python.")
    assert any("more bullets" in p for p in validate(example_resume, t))


def test_cover_letter_rules(example_resume):
    long_cover = "word " * 200
    assert any("too long" in p for p in validate(example_resume, example_resume, long_cover))
    fake = "Dear Hiring Manager,\nI have 5 years of Tableau experience."
    problems = validate(example_resume, example_resume, fake, allowed_context="Acme Data Analyst")
    assert any("Tableau" in p for p in problems) and any("5" in p for p in problems)


def test_claim_inflation_fails(example_resume):
    t = copy.deepcopy(example_resume)
    t["basics"]["summary"] = "Expert Python developer with advanced FastAPI skills."
    problems = validate(example_resume, t)
    assert any("expert" in p for p in problems) and any("advanced" in p for p in problems)
