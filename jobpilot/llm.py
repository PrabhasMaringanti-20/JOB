"""Thin LLM wrapper: one `complete()` call, swappable provider, token/cost logging, DB cache.

Only two things in JobPilot use an LLM:
  1. one-time resume PDF -> JSON conversion
  2. tailoring (bullets + summary + cover letter) for jobs above the score threshold
Both go through `LLM.complete(..., cache_key=...)`, so a repeated call costs nothing.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
from dataclasses import dataclass

import httpx
from sqlmodel import select

from . import db
from .config import Settings, settings

log = logging.getLogger(__name__)

# USD per 1M tokens (input, output). Unknown models are logged at 0.
PRICES: dict[str, tuple[float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-haiku-4-5": (1.00, 5.00),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gemini-2.0-flash": (0.10, 0.40),
}


@dataclass
class LLMResult:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    cached: bool = False

    def json(self) -> dict:
        return parse_json(self.text)


def parse_json(text: str) -> dict:
    """Parse a JSON object from model output, tolerating ```json fences or surrounding prose."""
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    if not t.startswith("{"):
        start, end = t.find("{"), t.rfind("}")
        if start != -1 and end != -1:
            t = t[start : end + 1]
    return json.loads(t)


def cost(model: str, inp: int, out: int) -> float:
    pin, pout = PRICES.get(model, (0.0, 0.0))
    return (inp * pin + out * pout) / 1_000_000


class LLM:
    def __init__(self, cfg: Settings | None = None, provider: str | None = None, model: str | None = None, fake_responder=None):
        self.cfg = cfg or settings()
        self.provider = provider or self.cfg.llm_provider
        self.model = model or self.cfg.llm_model
        self.fake_responder = fake_responder  # callable(system, prompt) -> str, for tests / dry runs

    # ---- public -------------------------------------------------------------
    def complete(
        self,
        prompt: str,
        *,
        system: str = "",
        task: str = "generic",
        cache_key: str | None = None,
        json_schema: dict | None = None,
        max_tokens: int = 4000,
    ) -> LLMResult:
        key = cache_key or hashlib.sha256(f"{self.model}|{system}|{prompt}".encode()).hexdigest()
        key = f"{task}:{key}"
        with db.session() as s:
            hit = s.exec(select(db.LLMCache).where(db.LLMCache.cache_key == key)).first()
            if hit:
                log.info("LLM cache hit %s", key)
                return LLMResult(hit.output, hit.input_tokens, hit.output_tokens, 0.0, cached=True)

        text, inp, out = self._call(system, prompt, json_schema, max_tokens)
        c = cost(self.model, inp, out)
        log.info("LLM %s/%s task=%s in=%d out=%d cost=$%.5f", self.provider, self.model, task, inp, out, c)
        with db.session() as s:
            s.add(db.LLMCache(cache_key=key, task=task, output=text, input_tokens=inp, output_tokens=out, cost_usd=c))
            db.log_event(s, "llm_call", task=task, model=self.model, input_tokens=inp, output_tokens=out, cost_usd=c)
            s.commit()
        return LLMResult(text, inp, out, c)

    def invalidate(self, task: str, cache_key: str) -> None:
        with db.session() as s:
            for row in s.exec(select(db.LLMCache).where(db.LLMCache.cache_key == f"{task}:{cache_key}")):
                s.delete(row)
            s.commit()

    # ---- providers ----------------------------------------------------------
    def _call(self, system: str, prompt: str, schema: dict | None, max_tokens: int) -> tuple[str, int, int]:
        p = self.provider
        if p == "fake":
            if not self.fake_responder:
                raise RuntimeError("fake provider needs a fake_responder")
            return self.fake_responder(system, prompt), 0, 0
        if p == "anthropic":
            return self._anthropic(system, prompt, schema, max_tokens)
        if p == "openai":
            return self._openai(system, prompt, schema, max_tokens)
        if p == "gemini":
            return self._gemini(system, prompt, schema, max_tokens)
        if p == "ollama":
            return self._ollama(system, prompt, schema, max_tokens)
        raise ValueError(f"Unknown LLM provider {p!r}")

    def _anthropic(self, system, prompt, schema, max_tokens):
        import anthropic

        client = anthropic.Anthropic(api_key=self.cfg.anthropic_api_key or None)
        kwargs: dict = dict(
            model=self.model,
            max_tokens=max_tokens,
            messages=[{"role": "user", "content": prompt}],
        )
        if system:
            kwargs["system"] = system
        output_config: dict = {"effort": "low"}  # simple rewriting task: keep thinking (and cost) minimal
        if schema:
            output_config["format"] = {"type": "json_schema", "schema": schema}
        kwargs["output_config"] = output_config
        resp = client.messages.create(**kwargs)
        if resp.stop_reason == "refusal":
            raise RuntimeError("LLM refused the request")
        text = next((b.text for b in resp.content if b.type == "text"), "")
        return text, resp.usage.input_tokens, resp.usage.output_tokens

    def _openai(self, system, prompt, schema, max_tokens):
        body = {
            "model": self.model,
            "max_tokens": max_tokens,
            "messages": ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}],
        }
        if schema:
            body["response_format"] = {"type": "json_object"}
        r = httpx.post(
            "https://api.openai.com/v1/chat/completions",
            headers={"Authorization": f"Bearer {self.cfg.openai_api_key}"},
            json=body,
            timeout=120,
        )
        r.raise_for_status()
        d = r.json()
        return d["choices"][0]["message"]["content"], d["usage"]["prompt_tokens"], d["usage"]["completion_tokens"]

    def _gemini(self, system, prompt, schema, max_tokens):
        body = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"maxOutputTokens": max_tokens},
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if schema:
            body["generationConfig"]["responseMimeType"] = "application/json"
        r = httpx.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent",
            params={"key": self.cfg.gemini_api_key},
            json=body,
            timeout=120,
        )
        r.raise_for_status()
        d = r.json()
        text = "".join(p.get("text", "") for p in d["candidates"][0]["content"]["parts"])
        u = d.get("usageMetadata", {})
        return text, u.get("promptTokenCount", 0), u.get("candidatesTokenCount", 0)

    def _ollama(self, system, prompt, schema, max_tokens):
        body = {
            "model": self.model,
            "stream": False,
            "messages": ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}],
            "options": {"num_predict": max_tokens},
        }
        if schema:
            body["format"] = schema
        r = httpx.post(f"{self.cfg.ollama_url}/api/chat", json=body, timeout=600)
        r.raise_for_status()
        d = r.json()
        return d["message"]["content"], d.get("prompt_eval_count", 0), d.get("eval_count", 0)
