"""One-time resume PDF -> JSON Resume conversion (the only LLM call besides tailoring)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..llm import LLM

SYSTEM = (
    "You convert resumes into JSON Resume format (https://jsonresume.org/schema). "
    "Copy facts exactly as written: names, employers, job titles, dates, numbers, tools. "
    "Never add, infer, or embellish anything that is not in the text. If something is missing, leave it out."
)

PROMPT = """Convert this resume text into a single JSON object with these keys (omit empty ones):

basics: {{name, label, email, phone, url, summary, location: {{city, countryCode}}, profiles: []}}
work: [{{name, position, location, startDate, endDate, summary, highlights: [bullet strings]}}]
education: [{{institution, area, studyType, startDate, endDate, score, courses: []}}]
projects: [{{name, type ("portfolio" | "academic" | other), description, startDate, endDate, keywords: [tools], highlights: [bullets]}}]
skills: [{{name (group label), keywords: []}}]
languages: [{{language, fluency}}]
certificates: [{{name, issuer, date}}]
additional: [other bullet lines that don't fit above]

Dates: use YYYY-MM or YYYY-MM-DD when given; use "Present" literally if the resume says so.
Keep bullet text verbatim (fix only broken line-wraps).
Return only the JSON object.

RESUME TEXT:
<<<
{text}
>>>"""


def extract_pdf_text(pdf: Path) -> str:
    import pdfplumber

    with pdfplumber.open(pdf) as doc:
        return "\n".join((page.extract_text() or "") for page in doc.pages).strip()


def import_resume(pdf: Path, llm: LLM | None = None) -> dict:
    text = extract_pdf_text(pdf)
    if len(text) < 200:
        raise ValueError(f"Only {len(text)} characters extracted from {pdf}; is it a scanned image? OCR it first.")
    llm = llm or LLM()
    key = hashlib.sha256(text.encode()).hexdigest()
    res = llm.complete(PROMPT.format(text=text), system=SYSTEM, task="import_resume", cache_key=key, max_tokens=8000)
    data = res.json()
    if not data.get("basics", {}).get("name"):
        raise ValueError("LLM output has no basics.name; check the PDF text")
    data.setdefault("meta", {})["source_pdf"] = pdf.name
    return data


def write_resume(data: dict, out: Path, force: bool = False) -> Path:
    if out.exists() and not force:
        raise FileExistsError(f"{out} exists; pass --force to overwrite")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return out
