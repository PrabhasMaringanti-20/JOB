"""JD keyword extraction: KeyBERT when installed, otherwise a TF-IDF-free frequency heuristic."""
from __future__ import annotations

import logging
import re
from collections import Counter
from functools import lru_cache

log = logging.getLogger(__name__)

STOP = set(
    """a an and are as at be been being but by can could do does for from had has have having he her
    him his how i if in into is it its just may me more most must my no not of on once only or other our
    out over own same she should so some such than that the their them then there these they this those
    through to too under until up very was we were what when where which while who whom why will with
    would you your yours role team work working job candidate candidates experience ability skills
    strong excellent good great including within across support ensure using use new us company
    opportunity apply application please looking join based able well also year years day days
    per salary benefits hybrid office remote uk london full time part""".split()
)


@lru_cache
def _keybert():
    try:
        from keybert import KeyBERT

        from .similarity import MODEL_NAME

        return KeyBERT(model=MODEL_NAME)
    except Exception as e:
        log.info("KeyBERT unavailable (%s); using frequency keywords", e)
        return None


def keywords(text: str, top_n: int = 15) -> list[str]:
    kb = _keybert()
    if kb is not None:
        pairs = kb.extract_keywords(text, keyphrase_ngram_range=(1, 2), stop_words="english", top_n=top_n, use_mmr=True)
        return [k for k, _ in pairs]
    words = re.findall(r"[a-zA-Z][a-zA-Z+#.\-]{2,}", text.lower())
    words = [w.strip(".-") for w in words]
    words = [w for w in words if w not in STOP and len(w) > 2]
    counts: Counter = Counter(words)
    for a, b in zip(words, words[1:]):
        counts[f"{a} {b}"] += 1.5  # favour recurring 2-word phrases
    ranked = [k for k, c in counts.most_common(top_n * 4) if c >= 2 or " " not in k]
    out: list[str] = []
    for k in ranked:
        if any(k in o or o in k for o in out):
            continue
        out.append(k)
        if len(out) >= top_n:
            break
    return out
