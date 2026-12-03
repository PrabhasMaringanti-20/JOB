"""Hard filters applied before scoring: location, age, excluded keywords, dedupe."""
from __future__ import annotations

import re
from datetime import datetime, timedelta

from .config import CandidateConfig
from .sources.base import JobPosting

UK_MARKERS = {
    "uk", "united kingdom", "england", "scotland", "wales", "northern ireland", "great britain", "gb",
    "london", "manchester", "birmingham", "leeds", "glasgow", "edinburgh", "bristol", "liverpool", "sheffield",
    "newcastle", "nottingham", "leicester", "cardiff", "belfast", "cambridge", "oxford", "reading", "milton keynes",
    "southampton", "brighton", "coventry", "aberdeen", "york", "bath", "exeter", "norwich", "derby", "luton",
    "slough", "watford", "croydon", "essex", "kent", "surrey", "berkshire", "hertfordshire", "middlesex",
    "dagenham", "stratford", "canary wharf", "city of london", "greater london",
}
ANYWHERE_UK = {"uk", "united kingdom", "anywhere", "anywhere in the uk", "england", "great britain"}
SENIORITY_WORDS = r"\b(senior|sr|jr|junior|graduate|grad|lead|principal|head|staff|entry level|entry-level|trainee|intern|i{1,3}|[123])\b"
COMPANY_SUFFIX = r"\b(ltd|limited|plc|llp|llc|inc|uk|group|holdings|the)\b"


def norm_text(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", (s or "").lower())).strip()


def norm_title(title: str) -> str:
    t = norm_text(re.sub(r"\(.*?\)", " ", title or ""))
    return re.sub(r"\s+", " ", re.sub(SENIORITY_WORDS, " ", t)).strip()


def norm_company(company: str) -> str:
    return re.sub(r"\s+", " ", re.sub(COMPANY_SUFFIX, " ", norm_text(company))).strip()


def dedupe_key(company: str, title: str) -> str:
    return f"{norm_company(company)}|{norm_title(title)}"


NON_UK = re.compile(r"\b(new york|usa|united states|canada|australia|india|ireland|germany|france|netherlands|spain|singapore|dubai|uae)\b")


def is_uk(location: str) -> bool:
    loc = norm_text(location)
    if NON_UK.search(loc):
        return False
    if not loc:
        return True  # UK-only boards often leave it blank; don't drop
    return any(re.search(rf"\b{re.escape(m)}\b", loc) for m in UK_MARKERS)


def is_remote(job: JobPosting) -> bool:
    return bool(re.search(r"\b(remote|work from home|wfh|home based|home-based)\b", f"{job.location} {job.title}".lower()))


def location_ok(job: JobPosting, cand: CandidateConfig) -> bool:
    if not is_uk(job.location) and not (is_remote(job) and "uk" in norm_text(job.description)):
        return False
    wanted = {norm_text(l) for l in cand.locations}
    if wanted & ANYWHERE_UK or not wanted:
        return True
    if cand.remote_ok and is_remote(job):
        return True
    loc = norm_text(job.location)
    return any(w and w in loc for w in wanted)


def age_ok(job: JobPosting, max_age_days: int, now: datetime | None = None) -> bool:
    if job.posted_at is None:
        return True
    now = now or datetime.now()
    return job.posted_at >= now - timedelta(days=max_age_days)


def excluded(job: JobPosting, keywords: list[str]) -> str | None:
    """Return the first excluded keyword found in the title (or description for multi-word phrases)."""
    title = job.title.lower()
    desc = job.description.lower()
    for kw in keywords:
        k = kw.lower().strip()
        if not k:
            continue
        pat = rf"\b{re.escape(k)}\b"
        if re.search(pat, title) or (" " in k and re.search(pat, desc)):
            return kw
    return None


def salary_ok(job: JobPosting, min_salary: int | None) -> bool:
    if not min_salary:
        return True
    top = job.salary_max or job.salary_min
    return top is None or top >= min_salary


def apply_filters(job: JobPosting, cand: CandidateConfig, now: datetime | None = None) -> str | None:
    """Return a reason string if the job should be dropped, else None."""
    if not location_ok(job, cand):
        return f"location:{job.location}"
    if not age_ok(job, cand.max_age_days, now):
        return "too_old"
    kw = excluded(job, cand.exclude_keywords)
    if kw:
        return f"excluded:{kw}"
    if not salary_ok(job, cand.min_salary):
        return "salary"
    return None


def dedupe(jobs: list[JobPosting]) -> list[JobPosting]:
    """Keep one posting per (company, normalised title); prefer the one with the longest description."""
    best: dict[str, JobPosting] = {}
    for j in jobs:
        k = dedupe_key(j.company, j.title)
        if k not in best or len(j.description) > len(best[k].description):
            best[k] = j
    return list(best.values())
