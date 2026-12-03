"""Resume <-> JD semantic similarity.

Uses sentence-transformers (all-MiniLM-L6-v2) when installed (`pip install -e .[nlp]`) and the
model can be loaded; otherwise falls back to TF-IDF cosine. Both return 0..1, rescaled so a
typical "good match" lands near 0.7-0.9 rather than the raw cosine's narrow band.
"""
from __future__ import annotations

import logging
from functools import lru_cache

log = logging.getLogger(__name__)

MODEL_NAME = "all-MiniLM-L6-v2"
# (low, high) raw-cosine anchors mapped to 0 and 1 for each backend.
RESCALE = {"embeddings": (0.15, 0.65), "tfidf": (0.03, 0.22)}  # tfidf calibrated on eval/jds; re-check embeddings with run_eval.py


def _rescale(x: float, backend: str) -> float:
    lo, hi = RESCALE[backend]
    return max(0.0, min(1.0, (x - lo) / (hi - lo)))


@lru_cache
def _st_model():
    try:
        from sentence_transformers import SentenceTransformer

        return SentenceTransformer(MODEL_NAME)
    except Exception as e:  # not installed, or model download blocked
        log.info("sentence-transformers unavailable (%s); using TF-IDF similarity", e)
        return None


class Similarity:
    def __init__(self, backend: str = "auto"):
        if backend == "auto":
            backend = "embeddings" if _st_model() is not None else "tfidf"
        self.backend = backend

    def scores(self, resume_text: str, jd_texts: list[str]) -> list[float]:
        if not jd_texts:
            return []
        if self.backend == "embeddings":
            model = _st_model()
            vecs = model.encode([resume_text, *jd_texts], normalize_embeddings=True)
            raw = (vecs[1:] @ vecs[0]).tolist()
        else:
            from sklearn.feature_extraction.text import TfidfVectorizer
            from sklearn.metrics.pairwise import cosine_similarity

            vec = TfidfVectorizer(stop_words="english", ngram_range=(1, 1), sublinear_tf=True)
            m = vec.fit_transform([resume_text, *jd_texts])
            raw = cosine_similarity(m[1:], m[0]).ravel().tolist()
        return [_rescale(r, self.backend) for r in raw]
