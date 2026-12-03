"""Skill extraction from free text using the curated vocabulary in data/skills.yaml.

Exact alias matching on word boundaries, plus rapidfuzz for near-misses on longer phrases
(e.g. "visualisaton", "Power-BI dashboards"). spaCy isn't required; matching a curated list
is both cheaper and more precise than NER for this job.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml
from rapidfuzz import fuzz

from ..config import DATA_DIR


@dataclass(frozen=True)
class Skill:
    name: str
    aliases: tuple[str, ...]
    category: str = ""
    case_sensitive: bool = False


def _norm(s: str) -> str:
    s = s.replace("-", " ").replace("_", " ")
    return re.sub(r"\s+", " ", s).strip()


class SkillExtractor:
    FUZZY_MIN_LEN = 8
    FUZZY_THRESHOLD = 92

    def __init__(self, skills: list[Skill]):
        self.skills = skills
        self._patterns: list[tuple[Skill, re.Pattern]] = []
        for sk in skills:
            for alias in {sk.name, *sk.aliases}:
                a = _norm(alias)
                # word-ish boundaries that also work for tokens like "c#", ".net", "ci/cd"
                pat = rf"(?<![\w]){re.escape(a)}(?![\w#+])"
                if sk.case_sensitive and len(a) <= 3:
                    pat += r"(?![&'])"
                flags = 0 if sk.case_sensitive else re.IGNORECASE
                self._patterns.append((sk, re.compile(pat, flags)))
        self._fuzzy = [
            (sk, _norm(a).lower())
            for sk in skills
            if not sk.case_sensitive
            for a in {sk.name, *sk.aliases}
            if len(a) >= self.FUZZY_MIN_LEN
        ]

    @classmethod
    def from_yaml(cls, path: Path | None = None) -> "SkillExtractor":
        data = yaml.safe_load((path or DATA_DIR / "skills.yaml").read_text())
        return cls(
            [
                Skill(
                    name=d["name"],
                    aliases=tuple(str(a) for a in d.get("aliases", [])),
                    category=d.get("category", ""),
                    case_sensitive=bool(d.get("case_sensitive", False)),
                )
                for d in data
            ]
        )

    def extract(self, text: str, fuzzy: bool = True) -> list[str]:
        """Canonical skill names found in text, in order of first appearance."""
        t = _norm(text or "")
        found: dict[str, int] = {}
        for sk, pat in self._patterns:
            m = pat.search(t)
            if m and (sk.name not in found or m.start() < found[sk.name]):
                found[sk.name] = m.start()
        if fuzzy:
            words = re.findall(r"[\w#+./]+", t.lower())
            grams = {" ".join(words[i : i + n]) for n in (1, 2, 3) for i in range(len(words) - n + 1)}
            grams = {g for g in grams if len(g) >= self.FUZZY_MIN_LEN}
            for sk, alias in self._fuzzy:
                if sk.name in found:
                    continue
                for g in grams:
                    if abs(len(g) - len(alias)) <= 2 and fuzz.ratio(g, alias) >= self.FUZZY_THRESHOLD:
                        found[sk.name] = len(t)  # unknown position: put at end
                        break
        return sorted(found, key=found.get)

    def known(self, name: str) -> bool:
        return any(s.name == name for s in self.skills)


@lru_cache
def default_extractor() -> SkillExtractor:
    return SkillExtractor.from_yaml()
