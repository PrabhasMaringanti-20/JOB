"""Job <-> candidate score (0-100), no LLM.

  40%  semantic similarity of resume (summary + experience + projects) vs JD
  35%  skill coverage: share of the JD's skills that appear in the resume
  15%  title match vs the candidate's target titles
  10%  seniority fit (penalise Senior/Lead/"5+ years" for junior profiles)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz

from .config import CandidateConfig
from .filters import norm_title
from .nlp.similarity import Similarity
from .nlp.skills import SkillExtractor, default_extractor

WEIGHTS = {"semantic": 0.40, "skills": 0.35, "title": 0.15, "seniority": 0.10}
SPONSOR_BOOST = 5

SENIOR_TITLE = re.compile(r"\b(senior|sr\.?|lead|principal|staff|head of|director|vp|chief|manager)\b", re.I)
VERY_SENIOR_TITLE = re.compile(r"\b(principal|head of|director|vp|chief)\b", re.I)
JUNIOR_TITLE = re.compile(r"\b(junior|jr\.?|graduate|grad|entry[- ]level|trainee|associate|intern(ship)?|apprentice)\b", re.I)
YEARS_REQ = re.compile(
    r"(\d{1,2})\s*\+?\s*(?:(?:-|–|to)\s*\d{1,2}\s*)?(?:years?|yrs?)(?:['’]s?)?\s*(?:of\s+)?"
    r"(?:relevant\s+|proven\s+|professional\s+|commercial\s+|industry\s+|hands[- ]on\s+|post[- ]qualification\s+)?experience",
    re.I,
)


@dataclass
class ScoreResult:
    score: float
    breakdown: dict[str, float]
    matched_skills: list[str] = field(default_factory=list)
    missing_skills: list[str] = field(default_factory=list)
    jd_skills: list[str] = field(default_factory=list)
    sponsor: bool | None = None


def resume_text(resume: dict) -> str:
    """Flatten JSON Resume into the text used for similarity and skill matching."""
    parts = [resume.get("basics", {}).get("label", ""), resume.get("basics", {}).get("summary", "")]
    for w in resume.get("work", []):
        parts += [w.get("position", ""), w.get("summary", ""), *w.get("highlights", [])]
    for p in resume.get("projects", []):
        parts += [p.get("name", ""), p.get("description", ""), *p.get("highlights", []), *p.get("keywords", [])]
    for e in resume.get("education", []):
        parts += [e.get("studyType", ""), e.get("area", ""), *e.get("courses", [])]
    for s in resume.get("skills", []):
        parts += [s.get("name", ""), *s.get("keywords", [])]
    return "\n".join(x for x in parts if x)


def title_score(title: str, targets: list[str]) -> float:
    t = norm_title(title)
    if not targets or not t:
        return 0.5
    best = 0.0
    for target in targets:
        g = norm_title(target)
        if not g:
            continue
        if g in t:
            return 1.0
        best = max(best, fuzz.token_set_ratio(t, g) / 100)
    return best


def required_years(jd: str) -> int | None:
    nums = [int(m.group(1)) for m in YEARS_REQ.finditer(jd or "")]
    nums = [n for n in nums if 0 < n <= 20]
    return min(nums) if nums else None


def seniority_score(title: str, jd: str, years: float) -> float:
    title_fit = 0.8
    if JUNIOR_TITLE.search(title):
        title_fit = 1.0 if years <= 4 else 0.7
    elif VERY_SENIOR_TITLE.search(title):
        title_fit = 0.0 if years < 6 else 0.8
    elif SENIOR_TITLE.search(title):
        title_fit = 0.15 if years < 3 else (0.5 if years < 5 else 0.9)
    req = required_years(jd)
    years_fit = 1.0
    if req is not None and req > years + 0.5:
        years_fit = max(0.0, 1 - (req - years) / 4)
    return min(title_fit, years_fit)


class Scorer:
    def __init__(
        self,
        cand: CandidateConfig,
        resume: dict,
        extractor: SkillExtractor | None = None,
        similarity: Similarity | None = None,
        sponsors=None,
    ):
        self.cand = cand
        self.resume = resume
        self.extractor = extractor or default_extractor()
        self.similarity = similarity or Similarity()
        self.sponsors = sponsors
        self.resume_text = resume_text(resume)
        self.resume_skills = set(self.extractor.extract(self.resume_text))

    def score_many(self, jobs: list[tuple[str, str, str]]) -> list[ScoreResult]:
        """jobs: list of (title, company, description)."""
        sims = self.similarity.scores(self.resume_text, [f"{t}\n{d}" for t, _, d in jobs])
        return [self._one(t, c, d, s) for (t, c, d), s in zip(jobs, sims)]

    def _one(self, title: str, company: str, jd: str, sim: float) -> ScoreResult:
        jd_skills = self.extractor.extract(f"{title}\n{jd}")
        matched = [s for s in jd_skills if s in self.resume_skills]
        missing = [s for s in jd_skills if s not in self.resume_skills]
        coverage = len(matched) / len(jd_skills) if jd_skills else 0.5
        parts = {
            "semantic": round(sim, 3),
            "skills": round(coverage, 3),
            "title": round(title_score(title, self.cand.target_titles), 3),
            "seniority": round(seniority_score(title, jd, self.cand.years_experience), 3),
        }
        score = 100 * sum(WEIGHTS[k] * v for k, v in parts.items())
        sponsor = None
        if self.cand.needs_sponsorship and self.sponsors is not None:
            sponsor = self.sponsors.match(company) is not None
            if sponsor:
                score += SPONSOR_BOOST
                parts["sponsor_boost"] = SPONSOR_BOOST
        return ScoreResult(round(min(score, 100), 1), parts, matched, missing, jd_skills, sponsor)
