"""SQLite storage via SQLModel: candidates, jobs, matches, applications, events (+ llm cache)."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from pydantic import NaiveDatetime
from sqlalchemy import UniqueConstraint
from sqlmodel import Field, Session, SQLModel, create_engine, select

from .config import ROOT, settings


def utcnow() -> datetime:
    """Naive local time. All timestamps in the DB use the machine's local clock, matching date.today()."""
    return datetime.now()


class Candidate(SQLModel, table=True):
    __tablename__ = "candidates"
    id: int | None = Field(default=None, primary_key=True)
    name: str = Field(index=True, unique=True)
    telegram_chat_id: str = ""
    created_at: NaiveDatetime = Field(default_factory=utcnow)


class Job(SQLModel, table=True):
    __tablename__ = "jobs"
    __table_args__ = (UniqueConstraint("source", "external_id"),)
    id: int | None = Field(default=None, primary_key=True)
    source: str
    external_id: str
    title: str
    company: str = ""
    location: str = ""
    description: str = ""
    url: str = ""
    salary_min: float | None = None
    salary_max: float | None = None
    posted_at: NaiveDatetime | None = None
    dedupe_key: str = Field(default="", index=True)
    fetched_at: NaiveDatetime = Field(default_factory=utcnow)


class Match(SQLModel, table=True):
    """One job scored for one candidate."""

    __tablename__ = "matches"
    __table_args__ = (UniqueConstraint("candidate_id", "job_id"),)
    id: int | None = Field(default=None, primary_key=True)
    candidate_id: int = Field(foreign_key="candidates.id", index=True)
    job_id: int = Field(foreign_key="jobs.id", index=True)
    score: float = 0
    breakdown_json: str = "{}"
    matched_skills_json: str = "[]"
    missing_skills_json: str = "[]"
    sponsor: bool | None = None
    # scored -> filtered | below_threshold | tailored | tailor_failed -> notified -> approved | skipped
    status: str = "scored"
    output_dir: str = ""
    scored_at: NaiveDatetime = Field(default_factory=utcnow)
    notified_at: NaiveDatetime | None = None

    @property
    def matched_skills(self) -> list[str]:
        return json.loads(self.matched_skills_json)

    @property
    def missing_skills(self) -> list[str]:
        return json.loads(self.missing_skills_json)

    @property
    def breakdown(self) -> dict:
        return json.loads(self.breakdown_json)


class Application(SQLModel, table=True):
    __tablename__ = "applications"
    id: int | None = Field(default=None, primary_key=True)
    candidate_id: int = Field(foreign_key="candidates.id", index=True)
    match_id: int | None = Field(default=None, foreign_key="matches.id")
    company: str = ""
    title: str = ""
    # to_apply -> applied -> replied -> interview | rejected | offer
    status: str = "to_apply"
    created_at: NaiveDatetime = Field(default_factory=utcnow)
    updated_at: NaiveDatetime = Field(default_factory=utcnow)


class Event(SQLModel, table=True):
    __tablename__ = "events"
    id: int | None = Field(default=None, primary_key=True)
    candidate_id: int | None = Field(default=None, index=True)
    kind: str = Field(index=True)  # fetched, scored, tailored, notified, approved, skipped, applied, llm_call, ...
    ref_id: int | None = None
    data_json: str = "{}"
    created_at: NaiveDatetime = Field(default_factory=utcnow, index=True)


class LLMCache(SQLModel, table=True):
    __tablename__ = "llm_cache"
    __table_args__ = (UniqueConstraint("cache_key"),)
    id: int | None = Field(default=None, primary_key=True)
    cache_key: str = Field(index=True)
    task: str
    output: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0
    created_at: NaiveDatetime = Field(default_factory=utcnow)


_engines: dict[str, object] = {}


def get_engine(path: str | None = None):
    path = path or settings().db_path
    if path != ":memory:" and not Path(path).is_absolute():
        path = str(ROOT / path)
    if path not in _engines:
        url = "sqlite://" if path == ":memory:" else f"sqlite:///{path}"
        eng = create_engine(url, connect_args={"check_same_thread": False})
        SQLModel.metadata.create_all(eng)
        _engines[path] = eng
    return _engines[path]


def session(path: str | None = None) -> Session:
    return Session(get_engine(path), expire_on_commit=False)


def log_event(s: Session, kind: str, candidate_id: int | None = None, ref_id: int | None = None, **data) -> None:
    s.add(Event(kind=kind, candidate_id=candidate_id, ref_id=ref_id, data_json=json.dumps(data, default=str)))


def get_or_create_candidate(s: Session, name: str, telegram_chat_id: str = "") -> Candidate:
    c = s.exec(select(Candidate).where(Candidate.name == name)).first()
    if c is None:
        c = Candidate(name=name, telegram_chat_id=telegram_chat_id)
        s.add(c)
        s.commit()
        s.refresh(c)
    elif telegram_chat_id and c.telegram_chat_id != telegram_chat_id:
        c.telegram_chat_id = telegram_chat_id
        s.add(c)
        s.commit()
    return c
