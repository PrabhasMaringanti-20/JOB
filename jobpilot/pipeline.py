"""The daily pipeline steps: fetch -> score -> tailor -> notify. Each is callable on its own from the CLI."""
from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta
from pathlib import Path

from sqlmodel import Session, func, select

from . import db
from .config import OUTPUT_DIR, CandidateConfig, Settings, load_candidate, profile_dir, settings
from .filters import ANYWHERE_UK, apply_filters, dedupe, dedupe_key, norm_text
from .llm import LLM
from .nlp.keywords import keywords
from .scoring import Scorer
from .sources import JobPosting, JobSource, build_sources

log = logging.getLogger(__name__)


# ---------------------------------------------------------------- helpers
def load_resume(name: str) -> dict:
    path = profile_dir(name) / "resume.json"
    if not path.exists():
        raise FileNotFoundError(f"No resume at {path}. Run `jobpilot import-resume {name} <pdf>`.")
    return json.loads(path.read_text())


def _posting(job: db.Job) -> JobPosting:
    return JobPosting(job.source, job.external_id, job.title, job.company, job.location, job.description, job.url,
                      job.posted_at, job.salary_min, job.salary_max)


def _slug(s: str, n: int = 40) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-")[:n] or "x"


def _start_of_today() -> datetime:
    return datetime.combine(date.today(), datetime.min.time())


# ---------------------------------------------------------------- fetch
def fetch(cand: CandidateConfig, sources: list[JobSource] | None = None, cfg: Settings | None = None, limit: int = 50) -> int:
    """Search every enabled source for every query; store new jobs. Returns number of new jobs."""
    cfg = cfg or settings()
    sources = build_sources(cfg) if sources is None else sources
    if not sources:
        log.warning("No job sources configured: set ADZUNA_APP_ID/ADZUNA_APP_KEY and/or REED_API_KEY in .env")
        return 0
    wanted = {norm_text(l) for l in cand.locations}
    locations = [""] if (wanted & ANYWHERE_UK or not wanted) else cand.locations
    postings: list[tuple[JobSource, JobPosting]] = []
    for src in sources:
        for q in cand.queries:
            for loc in locations:
                try:
                    postings += [(src, p) for p in src.search(q, location=loc, max_age_days=cand.max_age_days, limit=limit)]
                except Exception as e:
                    log.warning("%s search %r failed: %s", src.name, q, e)
    new = 0
    with db.session() as s:
        cid = db.get_or_create_candidate(s, cand.name, cand.telegram_chat_id).id
        seen: set[tuple[str, str]] = set()
        for src, p in postings:
            if (p.source, p.external_id) in seen:
                continue
            seen.add((p.source, p.external_id))
            exists = s.exec(select(db.Job).where(db.Job.source == p.source, db.Job.external_id == p.external_id)).first()
            if exists:
                continue
            src.enrich(p)
            s.add(db.Job(
                source=p.source, external_id=p.external_id, title=p.title, company=p.company, location=p.location,
                description=p.description, url=p.url, salary_min=p.salary_min, salary_max=p.salary_max,
                posted_at=p.posted_at, dedupe_key=dedupe_key(p.company, p.title),
            ))
            new += 1
        db.log_event(s, "fetched", cid, count=new, total=len(seen))
        s.commit()
    log.info("[%s] fetched %d postings, %d new", cand.name, len(postings), new)
    return new


# ---------------------------------------------------------------- score
def score(cand: CandidateConfig, resume: dict | None = None, scorer: Scorer | None = None, now: datetime | None = None) -> dict:
    """Score every recent job this candidate hasn't seen. Returns counts by status."""
    resume = resume or load_resume(cand.name)
    now = now or datetime.now()
    counts: dict[str, int] = {}
    with db.session() as s:
        c = db.get_or_create_candidate(s, cand.name, cand.telegram_chat_id)
        seen = select(db.Match.job_id).where(db.Match.candidate_id == c.id)
        since = now - timedelta(days=cand.max_age_days + 1)
        jobs = s.exec(select(db.Job).where(db.Job.fetched_at >= since, db.Job.id.not_in(seen))).all()
        # keys this candidate already has (seen in another source or applied to)
        taken = set(s.exec(
            select(db.Job.dedupe_key).join(db.Match, db.Match.job_id == db.Job.id).where(db.Match.candidate_id == c.id)
        ).all())
        taken |= {dedupe_key(a.company, a.title) for a in s.exec(select(db.Application).where(db.Application.candidate_id == c.id))}

        to_score: list[db.Job] = []
        by_key = {dedupe_key(p.company, p.title): p for p in dedupe([_posting(j) for j in jobs])}
        for j in jobs:
            reason = None
            if j.dedupe_key in taken:
                reason = "duplicate_or_applied"
            elif by_key.get(j.dedupe_key) is not None and (by_key[j.dedupe_key].source, by_key[j.dedupe_key].external_id) != (j.source, j.external_id):
                reason = "duplicate"
            else:
                reason = apply_filters(_posting(j), cand, now)
            if reason:
                s.add(db.Match(candidate_id=c.id, job_id=j.id, status="filtered", breakdown_json=json.dumps({"reason": reason})))
                counts["filtered"] = counts.get("filtered", 0) + 1
            else:
                to_score.append(j)
                taken.add(j.dedupe_key)

        if to_score:
            if scorer is None:
                sponsors = None
                if cand.needs_sponsorship:
                    from .sponsors import default_register

                    sponsors = default_register()
                scorer = Scorer(cand, resume, sponsors=sponsors)
            results = scorer.score_many([(j.title, j.company, j.description) for j in to_score])
            for j, r in zip(to_score, results):
                status = "scored" if r.score >= cand.min_score else "below_threshold"
                s.add(db.Match(
                    candidate_id=c.id, job_id=j.id, score=r.score, breakdown_json=json.dumps(r.breakdown),
                    matched_skills_json=json.dumps(r.matched_skills), missing_skills_json=json.dumps(r.missing_skills),
                    sponsor=r.sponsor, status=status,
                ))
                counts[status] = counts.get(status, 0) + 1
        db.log_event(s, "scored", c.id, **counts)
        s.commit()
    log.info("[%s] score: %s", cand.name, counts)
    return counts


# ---------------------------------------------------------------- tailor
def _notified_today(s: Session, cid: int) -> int:
    return s.exec(
        select(func.count()).select_from(db.Match).where(db.Match.candidate_id == cid, db.Match.notified_at >= _start_of_today())
    ).one()


def tailor(cand: CandidateConfig, resume: dict | None = None, llm: LLM | None = None, limit: int | None = None) -> list[int]:
    """Tailor resume + cover letter for today's best matches (up to max_per_day). Returns match ids."""
    from .resume.render import render_pdf
    from .resume.tailor import resume_diff, tailor as tailor_one

    resume = resume or load_resume(cand.name)
    llm = llm or LLM()
    done: list[int] = []
    with db.session() as s:
        c = db.get_or_create_candidate(s, cand.name, cand.telegram_chat_id)
        pending = s.exec(select(func.count()).select_from(db.Match).where(
            db.Match.candidate_id == c.id, db.Match.status.in_(["tailored", "tailor_failed"]))).one()
        budget = cand.max_per_day - _notified_today(s, c.id) - pending
        if limit is not None:
            budget = min(budget, limit)
        if budget <= 0:
            log.info("[%s] daily limit reached", cand.name)
            return []
        rows = s.exec(
            select(db.Match, db.Job).join(db.Job, db.Job.id == db.Match.job_id)
            .where(db.Match.candidate_id == c.id, db.Match.status == "scored")
            .order_by(db.Match.score.desc()).limit(budget)
        ).all()
        for m, j in rows:
            kws = keywords(f"{j.title}\n{j.description}")
            res = tailor_one(
                resume, job_id=j.id, candidate_id=c.id, title=j.title, company=j.company, jd=j.description,
                keywords=kws, matched=m.matched_skills, missing=m.missing_skills, llm=llm,
            )
            out = OUTPUT_DIR / cand.name / date.today().isoformat() / f"{_slug(j.company)}_{_slug(j.title)}"
            out.mkdir(parents=True, exist_ok=True)
            (out / "resume.json").write_text(json.dumps(res.resume, indent=2, ensure_ascii=False))
            (out / "cover_letter.txt").write_text(res.cover_letter + "\n")
            (out / "jd.txt").write_text(f"{j.title}\n{j.company} — {j.location}\n{j.url}\n\n{j.description}\n")
            diff = resume_diff(resume, res.resume)
            if res.problems:
                diff += "\n## Validator rejected the tailored version — base resume used\n" + "\n".join(f"- {p}" for p in res.problems) + "\n"
            (out / "diff.md").write_text(diff)
            engine = render_pdf(res.resume, out / "resume.pdf")
            m.status = "tailored" if res.ok else "tailor_failed"
            m.output_dir = str(out)
            s.add(m)
            db.log_event(s, "tailored", c.id, m.id, ok=res.ok, cost_usd=res.cost_usd, engine=engine, problems=res.problems)
            s.commit()
            done.append(m.id)
            log.info("[%s] tailored %s @ %s (score %.0f, ok=%s, $%.4f)", cand.name, j.title, j.company, m.score, res.ok, res.cost_usd)
    return done


# ---------------------------------------------------------------- notify
def ready_to_notify(s: Session, cid: int) -> list[tuple[db.Match, db.Job]]:
    return s.exec(
        select(db.Match, db.Job).join(db.Job, db.Job.id == db.Match.job_id)
        .where(db.Match.candidate_id == cid, db.Match.status.in_(["tailored", "tailor_failed"]))
        .order_by(db.Match.score.desc())
    ).all()


def notify(cand: CandidateConfig, cfg: Settings | None = None) -> int:
    from .notify import telegram_bot

    cfg = cfg or settings()
    with db.session() as s:
        c = db.get_or_create_candidate(s, cand.name, cand.telegram_chat_id)
        rows = ready_to_notify(s, c.id)
        if not rows:
            return 0
        if not (cfg.telegram_bot_token and cand.telegram_chat_id):
            log.warning("[%s] Telegram not configured; %d matches waiting:", cand.name, len(rows))
            for m, j in rows:
                print(f"  #{m.id} {m.score:5.1f}  {j.title} — {j.company} ({j.location})  {m.output_dir}")
            return 0
        sent = telegram_bot.send_matches(cfg.telegram_bot_token, cand.telegram_chat_id, rows)
        for m, _ in rows[:sent]:
            m.status = "notified"
            m.notified_at = db.utcnow()
            s.add(m)
            db.log_event(s, "notified", c.id, m.id)
        s.commit()
        return sent


# ---------------------------------------------------------------- actions (from Telegram or CLI)
def set_status(match_id: int, action: str) -> tuple[db.Match, db.Job, db.Application | None]:
    """action: approve | skip | applied | replied | interview | rejected | offer"""
    with db.session() as s:
        m = s.get(db.Match, match_id)
        if m is None:
            raise KeyError(f"No match #{match_id}")
        j = s.get(db.Job, m.job_id)
        app = s.exec(select(db.Application).where(db.Application.match_id == m.id)).first()
        if action == "skip":
            m.status = "skipped"
        elif action == "approve":
            m.status = "approved"
            if app is None:
                app = db.Application(candidate_id=m.candidate_id, match_id=m.id, company=j.company, title=j.title)
        else:
            if app is None:
                app = db.Application(candidate_id=m.candidate_id, match_id=m.id, company=j.company, title=j.title)
            m.status = "approved"
            app.status = action
            app.updated_at = db.utcnow()
        s.add(m)
        if app is not None:
            s.add(app)
        db.log_event(s, action, m.candidate_id, m.id)
        s.commit()
        return m, j, app


def import_applied(cand: CandidateConfig, path: Path) -> int:
    """Seed applications already submitted outside JobPilot (so they're never suggested again)."""
    import yaml

    items = yaml.safe_load(path.read_text()) or []
    n = 0
    with db.session() as s:
        c = db.get_or_create_candidate(s, cand.name, cand.telegram_chat_id)
        have = {(a.company, a.title) for a in s.exec(select(db.Application).where(db.Application.candidate_id == c.id))}
        for it in items:
            key = (it["company"], it["title"])
            if key in have:
                continue
            s.add(db.Application(candidate_id=c.id, company=it["company"], title=it["title"], status=it.get("status", "applied")))
            n += 1
        s.commit()
    return n


# ---------------------------------------------------------------- run-daily / stats
def run_daily(names: list[str], cfg: Settings | None = None) -> None:
    cfg = cfg or settings()
    for name in names:
        cand = load_candidate(name)
        try:
            fetch(cand, cfg=cfg)
            score(cand)
            tailor(cand)
            notify(cand, cfg)
        except Exception:
            log.exception("[%s] daily run failed", name)


def stats(name: str, since: datetime | None = None) -> dict[str, int]:
    """Funnel: fetched -> matched -> approved -> applied -> replied -> interview."""
    cand = load_candidate(name)
    with db.session() as s:
        c = db.get_or_create_candidate(s, cand.name, cand.telegram_chat_id)
        mq = select(db.Match).where(db.Match.candidate_id == c.id)
        aq = select(db.Application).where(db.Application.candidate_id == c.id)
        eq = select(db.Event).where(db.Event.candidate_id == c.id, db.Event.kind == "fetched")
        if since:
            mq = mq.where(db.Match.scored_at >= since)
            aq = aq.where(db.Application.updated_at >= since)
            eq = eq.where(db.Event.created_at >= since)
        matches = s.exec(mq).all()
        apps = s.exec(aq).all()
        fetched = sum(json.loads(e.data_json).get("count", 0) for e in s.exec(eq))  # new unique jobs
        order = ["to_apply", "applied", "replied", "interview", "offer"]
        reached = lambda st: sum(1 for a in apps if a.status in order[order.index(st):])  # noqa: E731
        return {
            "fetched": fetched,
            "considered": len(matches),
            "matched": sum(1 for m in matches if m.score >= cand.min_score),
            "notified": sum(1 for m in matches if m.notified_at),
            "approved": sum(1 for m in matches if m.status == "approved"),
            "skipped": sum(1 for m in matches if m.status == "skipped"),
            "applied": reached("applied"),
            "replied": reached("replied") + sum(1 for a in apps if a.status == "rejected"),
            "interview": reached("interview"),
            "llm_cost_usd": round(s.exec(select(func.coalesce(func.sum(db.LLMCache.cost_usd), 0.0))).one(), 4),
        }
