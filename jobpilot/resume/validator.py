"""No-fabrication validator.

A tailored resume (and cover letter) may only reorder, rephrase and emphasise what exists in
the base resume. This fails if the tailored text contains:
  * a skill/tool from data/skills.yaml that the base resume doesn't mention
  * a number (metric, count, percentage, year) not present in the base resume
  * a capitalised name (company, product, tool) not present in the base resume
  * changed employers, job titles, dates, education, or project names
  * more bullets than the base entry had
"""
from __future__ import annotations

import re

from ..nlp.skills import SkillExtractor, default_extractor

# Capitalised words that are fine anywhere (sentence-starting words are skipped separately).
ALLOWED_CAPS = {
    "i", "uk", "mba", "bba", "dear", "hiring", "manager", "team", "kind", "regards", "sincerely", "yours",
    "january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
    "november", "december", "jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec",
    "english", "british", "london", "england", "kpi", "kpis", "as-is", "to-be", "ai",
}
FIXED_KEYS = {
    "work": ("name", "position", "startDate", "endDate", "location"),
    "projects": ("name", "startDate", "endDate", "type"),
}
# Words that inflate a claim ("Basic SQL" -> "Advanced SQL"); allowed only if the base resume uses them.
INFLATION = re.compile(r"\b(expert|expertise|advanced|extensive|senior|specialist|certified|fluent|mastery|seasoned)\b", re.I)
NUM = re.compile(r"\d+(?:[.,]\d+)*")


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in NUM.findall(text)}


def _cap_words(text: str) -> set[str]:
    """Capitalised / acronym tokens that aren't the first word of a sentence or bullet."""
    out = set()
    for sentence in re.split(r"(?<=[.!?:;])\s+|\n+|•", text):
        tokens = re.findall(r"[A-Za-z][A-Za-z0-9&+#./'’-]*", sentence)
        for tok in tokens[1:]:
            if tok[0].isupper():
                out.add(tok.strip(".'’-").lower())
    return out


def validate(
    base: dict,
    tailored: dict,
    cover_letter: str = "",
    *,
    allowed_context: str = "",
    max_cover_words: int = 180,
    extractor: SkillExtractor | None = None,
) -> list[str]:
    """Return a list of problems (empty == OK).

    allowed_context: text the cover letter may legitimately reference besides the resume
    (target company name and job title), e.g. "Acme Ltd Data Analyst".
    """
    ex = extractor or default_extractor()
    problems: list[str] = []
    base_txt = _all_text(base)
    new_txt = _all_text(tailored)

    # 1. structure / facts that must never change
    for section, keys in FIXED_KEYS.items():
        b, t = base.get(section, []), tailored.get(section, [])
        if len(b) != len(t):
            problems.append(f"{section}: entry count changed {len(b)} -> {len(t)}")
            continue
        for i, (be, te) in enumerate(zip(b, t)):
            for k in keys:
                if be.get(k) != te.get(k):
                    problems.append(f"{section}[{i}].{k} changed: {be.get(k)!r} -> {te.get(k)!r}")
            if len(te.get("highlights", [])) > len(be.get("highlights", [])):
                problems.append(f"{section}[{i}]: more bullets than the base resume")
    if base.get("education") != tailored.get("education"):
        problems.append("education changed")
    if base.get("basics", {}).get("name") != tailored.get("basics", {}).get("name"):
        problems.append("name changed")

    # 2. skills / tools
    base_skills = set(ex.extract(base_txt))
    for label, txt in (("resume", new_txt), ("cover letter", cover_letter)):
        for sk in ex.extract(txt):
            if sk not in base_skills:
                problems.append(f"{label}: skill/tool not in base resume: {sk}")

    # 3. numbers
    base_nums = _numbers(base_txt)
    for label, txt in (("resume", new_txt), ("cover letter", cover_letter)):
        for n in sorted(_numbers(txt) - base_nums):
            problems.append(f"{label}: number not in base resume: {n}")

    # 4. proper nouns (companies, products)
    base_lower = base_txt.lower()
    ctx_lower = allowed_context.lower()
    for label, txt, ctx in (("resume", new_txt, ""), ("cover letter", cover_letter, ctx_lower)):
        for w in sorted(_cap_words(txt)):
            if w in ALLOWED_CAPS or w in base_lower or (ctx and w in ctx):
                continue
            problems.append(f"{label}: name/term not in base resume: {w}")

    # 5. claim inflation
    for label, txt in (("resume", new_txt), ("cover letter", cover_letter)):
        for w in sorted({m.lower() for m in INFLATION.findall(txt)}):
            if w not in base_lower:
                problems.append(f"{label}: inflated claim word not in base resume: {w}")

    # 6. cover letter length
    if cover_letter and len(cover_letter.split()) > max_cover_words:
        problems.append(f"cover letter too long: {len(cover_letter.split())} words (max {max_cover_words})")
    return problems


def _all_text(resume: dict) -> str:
    """Every string value in the resume (bullets, dates, names, contact...), one per line."""
    out: list[str] = []

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k != "meta":
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
        elif isinstance(x, (str, int, float)) and not isinstance(x, bool):
            out.append(str(x))

    walk(resume)
    return "\n".join(out)
