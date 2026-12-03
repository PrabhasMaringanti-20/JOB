"""Score (and optionally tailor) saved JDs for a candidate, to judge quality by eye.

    python eval/run_eval.py <candidate> [--tailor] [--jds eval/jds]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jobpilot.config import load_candidate  # noqa: E402
from jobpilot.nlp.keywords import keywords  # noqa: E402
from jobpilot.pipeline import load_resume  # noqa: E402
from jobpilot.scoring import Scorer  # noqa: E402


def load_jd(path: Path) -> dict:
    head, body = {}, []
    for line in path.read_text().splitlines():
        key, sep, val = line.partition(":")
        if sep and key.isupper() and key in {"TITLE", "COMPANY", "EXPECT"} and not body:
            head[key.lower()] = val.strip()
        else:
            body.append(line)
    return {"file": path.name, "title": head.get("title", path.stem), "company": head.get("company", ""),
            "expect": head.get("expect", ""), "description": "\n".join(body).strip()}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("candidate")
    ap.add_argument("--jds", default=str(ROOT / "eval" / "jds"))
    ap.add_argument("--tailor", action="store_true", help="also run LLM tailoring and show the diff")
    args = ap.parse_args()

    cand = load_candidate(args.candidate)
    resume = load_resume(args.candidate)
    jds = [load_jd(p) for p in sorted(Path(args.jds).glob("*.txt"))]
    scorer = Scorer(cand, resume)
    print(f"similarity backend: {scorer.similarity.backend}   threshold: {cand.min_score}\n")
    results = scorer.score_many([(j["title"], j["company"], j["description"]) for j in jds])
    for jd, r in sorted(zip(jds, results), key=lambda x: -x[1].score):
        flag = "PASS" if r.score >= cand.min_score else "    "
        print(f"{flag} {r.score:5.1f}  {jd['title']} — {jd['company']}   [expected: {jd['expect'] or '?'}]")
        print(f"        breakdown: {json.dumps(r.breakdown)}")
        print(f"        matched:   {', '.join(r.matched_skills) or '-'}")
        print(f"        missing:   {', '.join(r.missing_skills) or '-'}")
        if args.tailor and r.score >= cand.min_score:
            from jobpilot.resume.tailor import resume_diff, tailor

            key = "eval-" + hashlib.sha1(jd["file"].encode()).hexdigest()[:10]
            res = tailor(resume, job_id=key, candidate_id=args.candidate, title=jd["title"], company=jd["company"],
                         jd=jd["description"], keywords=keywords(jd["description"]),
                         matched=r.matched_skills, missing=r.missing_skills)
            print(f"        tailored: ok={res.ok} attempts={res.attempts} cost=${res.cost_usd:.4f}")
            for p in res.problems:
                print(f"          ! {p}")
            print("\n".join("        " + line for line in resume_diff(resume, res.resume).splitlines()))
            print("        --- cover letter ---")
            print("\n".join("        " + line for line in res.cover_letter.splitlines()))
        print()


if __name__ == "__main__":
    main()
