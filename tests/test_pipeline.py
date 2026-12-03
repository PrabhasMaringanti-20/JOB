import json
from datetime import datetime
from pathlib import Path

from jobpilot import pipeline
from jobpilot.llm import LLM
from jobpilot.sources.base import JobPosting, JobSource

from .test_tailor import GOOD


class FakeSource(JobSource):
    name = "fake"

    def enabled(self):
        return True

    def search(self, query, *, location="", max_age_days=3, limit=50):
        now = datetime.now()
        return [
            JobPosting("fake", "1", "Python Developer", "Acme", "London", "Python FastAPI PostgreSQL Docker REST APIs pytest NLP", "u1", now),
            JobPosting("fake", "2", "Junior Python Developer", "ACME Ltd", "London", "Python FastAPI dup", "u2", now),
            JobPosting("fake", "3", "Senior Python Developer", "Beta", "London", "Python", "u3", now),
            JobPosting("fake", "4", "Chef", "Gamma", "Leeds", "Cooking pastry kitchen", "u4", now),
        ]


def test_end_to_end(example_cand, example_resume, capsys):
    cand = example_cand.model_copy(update={"needs_sponsorship": False, "min_score": 50})
    assert pipeline.fetch(cand, sources=[FakeSource()]) == 4
    assert pipeline.fetch(cand, sources=[FakeSource()]) == 0  # already stored

    counts = pipeline.score(cand, resume=example_resume)
    assert counts.get("filtered") == 2  # duplicate + "senior" excluded
    assert counts.get("scored") == 1 and counts.get("below_threshold") == 1

    llm = LLM(provider="fake", fake_responder=lambda s, p: json.dumps(GOOD))
    ids = pipeline.tailor(cand, resume=example_resume, llm=llm)
    assert len(ids) == 1
    from jobpilot import db

    with db.session() as s:
        m = s.get(db.Match, ids[0])
    out = Path(m.output_dir)
    assert m.status == "tailored"
    for f in ("resume.pdf", "cover_letter.txt", "jd.txt", "diff.md"):
        assert (out / f).exists(), f

    # no Telegram configured -> printed, not marked notified
    assert pipeline.notify(cand) == 0
    assert "Python Developer" in capsys.readouterr().out

    pipeline.set_status(ids[0], "approve")
    pipeline.set_status(ids[0], "applied")
    st = pipeline.stats("example")
    assert st["approved"] == 1 and st["applied"] == 1 and st["matched"] == 1 and st["fetched"] == 4


def test_import_applied_blocks_resuggest(example_cand, example_resume, tmp_path):
    p = tmp_path / "applied.yaml"
    p.write_text("- {company: Acme Ltd, title: Python Developer}\n")
    assert pipeline.import_applied(example_cand, p) == 1
    pipeline.fetch(example_cand, sources=[FakeSource()])
    cand = example_cand.model_copy(update={"needs_sponsorship": False})
    pipeline.score(cand, resume=example_resume)
    from sqlmodel import select

    from jobpilot import db

    with db.session() as s:
        rows = s.exec(select(db.Match, db.Job).join(db.Job, db.Job.id == db.Match.job_id)).all()
    reasons = {j.external_id: json.loads(m.breakdown_json).get("reason") for m, j in rows}
    assert reasons["1"] == "duplicate_or_applied"
