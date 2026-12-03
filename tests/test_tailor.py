import json

from jobpilot.llm import LLM
from jobpilot.resume.tailor import merge, tailor

GOOD = {
    "summary": "Graduate Python developer: REST APIs with FastAPI, NLP and a LangChain RAG chatbot.",
    "work": [{"index": 0, "highlights": [
        "Wrote unit tests with pytest, raising coverage from 40% to 75%.",
        "Built REST APIs in Python with FastAPI and PostgreSQL serving 3 internal tools.",
    ]}],
    "projects": [{"index": 0, "highlights": ["Built a retrieval-augmented chatbot over 200 PDF documents using LangChain."]}],
    "cover_letter": "Dear Hiring Manager,\nAt Example Tech Ltd I built REST APIs in Python with FastAPI. I would like to bring this to Acme.\nKind regards,\nAlex Example",
}
BAD = dict(GOOD, summary="Python developer with 5 years of Kubernetes and Kafka experience at Google.")


def kw(**over):
    base = dict(job_id=1, candidate_id=1, title="Python Developer", company="Acme", jd="Python FastAPI role",
                keywords=["python"], matched=["Python", "FastAPI"], missing=["Kubernetes"])
    base.update(over)
    return base


def test_merge_keeps_structure(example_resume):
    out = merge(example_resume, {"summary": "x", "work": [{"index": 0, "highlights": ["a", "b", "c", "d", "e"]}],
                                 "projects": [{"index": 9, "highlights": ["ignored"]}]})
    assert out["work"][0]["name"] == example_resume["work"][0]["name"]
    assert len(out["work"][0]["highlights"]) == len(example_resume["work"][0]["highlights"])  # capped
    assert out["projects"] == example_resume["projects"]


def test_tailor_ok(example_resume):
    calls = []
    llm = LLM(provider="fake", fake_responder=lambda s, p: calls.append(p) or json.dumps(GOOD))
    res = tailor(example_resume, llm=llm, **kw())
    assert res.ok and res.attempts == 1, res.problems
    assert res.resume["basics"]["summary"] == GOOD["summary"]
    # cached: same (job, candidate) -> no new LLM call
    tailor(example_resume, llm=llm, **kw())
    assert len(calls) == 1


def test_tailor_retries_then_succeeds(example_resume):
    answers = iter([json.dumps(BAD), json.dumps(GOOD)])
    prompts = []
    llm = LLM(provider="fake", fake_responder=lambda s, p: prompts.append(p) or next(answers))
    res = tailor(example_resume, llm=llm, **kw(job_id=2))
    assert res.ok and res.attempts == 2
    assert "REJECTED" in prompts[1] and "Kubernetes" in prompts[1]


def test_tailor_falls_back_to_base(example_resume):
    llm = LLM(provider="fake", fake_responder=lambda s, p: json.dumps(BAD))
    res = tailor(example_resume, llm=llm, **kw(job_id=3))
    assert not res.ok and res.resume == example_resume and res.cover_letter == ""
    assert res.problems
