"""LLM tailoring: rewrite summary + bullets and write a short cover letter, then validate.

The LLM never sees or returns employers, titles or dates: it only returns new text for the
summary and for the bullets of entries it is given by index. Everything else is copied from the
base resume, and the no-fabrication validator checks the result. One retry with the problems
listed; if it still fails, the untailored base resume is used.
"""
from __future__ import annotations

import copy
import difflib
import json
from dataclasses import dataclass, field

from ..llm import LLM
from .validator import validate

SYSTEM = (
    "You tailor resumes for specific job ads. Hard rule: you may only reorder, rephrase and emphasise facts "
    "already in the candidate's resume. Never add a skill, tool, employer, qualification, metric, number or "
    "responsibility that is not stated. Do not upgrade claims (e.g. 'basic SQL' must not become 'advanced SQL'; "
    "a portfolio project must not be described as client or employment work). British English. No buzzword padding."
)

PROMPT = """JOB: {title} at {company}
JD KEYWORDS: {keywords}
SKILLS THE JD ASKS FOR THAT THE RESUME HAS: {matched}
SKILLS THE JD ASKS FOR THAT THE RESUME LACKS (do NOT claim these): {missing}

JOB DESCRIPTION (excerpt):
<<<
{jd}
>>>

CANDIDATE RESUME (source of truth):
{resume}

Return JSON:
- "summary": the professional summary rewritten for this job (max 70 words), using only facts above.
- "work": for each work entry, {{"index": i, "highlights": [...]}} with the SAME or FEWER bullets, reordered so the most
  relevant come first and rephrased to echo the JD's wording where the underlying fact is the same.
- "projects": same treatment for projects, by index.
- "cover_letter": plain-text cover letter, max {max_words} words, addressed "Dear Hiring Manager,", specific to {company}
  and this role, citing 2-3 concrete facts from the resume, ending "Kind regards,\\n{name}". No placeholders.
{feedback}"""

SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "work": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"index": {"type": "integer"}, "highlights": {"type": "array", "items": {"type": "string"}}},
                "required": ["index", "highlights"],
                "additionalProperties": False,
            },
        },
        "projects": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"index": {"type": "integer"}, "highlights": {"type": "array", "items": {"type": "string"}}},
                "required": ["index", "highlights"],
                "additionalProperties": False,
            },
        },
        "cover_letter": {"type": "string"},
    },
    "required": ["summary", "work", "projects", "cover_letter"],
    "additionalProperties": False,
}


@dataclass
class TailorResult:
    resume: dict
    cover_letter: str
    ok: bool
    problems: list[str] = field(default_factory=list)
    cost_usd: float = 0.0
    attempts: int = 0


def _resume_for_prompt(base: dict) -> str:
    b = base.get("basics", {})
    lines = [f"NAME: {b.get('name', '')}", f"SUMMARY: {b.get('summary', '')}", "WORK:"]
    for i, w in enumerate(base.get("work", [])):
        lines.append(f"  [{i}] {w.get('position', '')} — {w.get('name', '')} ({w.get('startDate', '')} – {w.get('endDate', '')})")
        lines += [f"     - {h}" for h in w.get("highlights", [])]
    lines.append("PROJECTS:")
    for i, p in enumerate(base.get("projects", [])):
        kind = p.get("type", "")
        lines.append(f"  [{i}] {p.get('name', '')} ({kind}) {p.get('description', '')}")
        if p.get("keywords"):
            lines.append(f"     tools: {', '.join(p['keywords'])}")
        lines += [f"     - {h}" for h in p.get("highlights", [])]
    lines.append("EDUCATION:")
    for e in base.get("education", []):
        lines.append(f"  {e.get('studyType', '')} {e.get('area', '')}, {e.get('institution', '')}")
    lines.append("SKILLS:")
    for s in base.get("skills", []):
        lines.append(f"  {s.get('name', '')}: {', '.join(s.get('keywords', []))}")
    return "\n".join(lines)


def merge(base: dict, out: dict, jd_skills: list[str] | None = None) -> dict:
    """Apply LLM text onto a copy of the base resume. Structural fields always come from base."""
    t = copy.deepcopy(base)
    if out.get("summary", "").strip():
        t.setdefault("basics", {})["summary"] = out["summary"].strip()
    for section in ("work", "projects"):
        entries = t.get(section, [])
        for item in out.get(section, []) or []:
            i = item.get("index")
            hl = [h.strip() for h in item.get("highlights", []) if h and h.strip()]
            if isinstance(i, int) and 0 <= i < len(entries) and hl:
                entries[i]["highlights"] = hl[: len(base[section][i].get("highlights", [])) or len(hl)]
    # deterministic, LLM-free: inside each skills group, list JD-relevant keywords first
    if jd_skills:
        wanted = [s.lower() for s in jd_skills]

        def rank(k: str) -> int:
            kl = k.lower()
            return 0 if any(w in kl or kl in w for w in wanted) else 1

        for group in t.get("skills", []):
            group["keywords"] = sorted(group.get("keywords", []), key=rank)
    return t


def tailor(
    base: dict,
    *,
    job_id: int | str,
    candidate_id: int | str,
    title: str,
    company: str,
    jd: str,
    keywords: list[str],
    matched: list[str],
    missing: list[str],
    llm: LLM | None = None,
    max_words: int = 180,
    jd_chars: int = 3500,
) -> TailorResult:
    llm = llm or LLM()
    feedback = ""
    total_cost = 0.0
    problems: list[str] = []
    for attempt in (1, 2):
        prompt = PROMPT.format(
            title=title,
            company=company,
            keywords=", ".join(keywords) or "-",
            matched=", ".join(matched) or "-",
            missing=", ".join(missing) or "-",
            jd=jd[:jd_chars],
            resume=_resume_for_prompt(base),
            max_words=max_words,
            name=base.get("basics", {}).get("name", ""),
            feedback=feedback,
        )
        key = f"{job_id}:{candidate_id}:{attempt}"
        res = llm.complete(prompt, system=SYSTEM, task="tailor", cache_key=key, json_schema=SCHEMA, max_tokens=4000)
        total_cost += res.cost_usd
        try:
            out = res.json()
        except (json.JSONDecodeError, ValueError):
            problems = ["LLM output was not valid JSON"]
            llm.invalidate("tailor", key)
            feedback = "\nYour previous answer was not valid JSON. Return only the JSON object."
            continue
        tailored = merge(base, out, matched + missing)
        cover = (out.get("cover_letter") or "").strip()
        problems = validate(base, tailored, cover, allowed_context=f"{company} {title}", max_cover_words=max_words)
        if not problems:
            return TailorResult(tailored, cover, True, [], total_cost, attempt)
        feedback = (
            "\nYOUR PREVIOUS ATTEMPT WAS REJECTED by the fact checker for these reasons; fix every one:\n- "
            + "\n- ".join(problems)
        )
    return TailorResult(copy.deepcopy(base), "", False, problems, total_cost, 2)


def resume_diff(base: dict, tailored: dict) -> str:
    """Markdown diff of the human-readable resume text."""

    def lines(r: dict) -> list[str]:
        out = ["## Summary", r.get("basics", {}).get("summary", ""), ""]
        for sec in ("work", "projects"):
            for e in r.get(sec, []):
                out.append(f"## {e.get('position') or ''} {e.get('name', '')}".strip())
                out += [f"- {h}" for h in e.get("highlights", [])]
                out.append("")
        return out

    diff = difflib.unified_diff(lines(base), lines(tailored), "base", "tailored", lineterm="", n=1)
    body = "\n".join(diff)
    return "# Resume changes\n\n```diff\n" + (body or "(no changes)") + "\n```\n"
