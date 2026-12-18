"""LLM providers (design.md §3). Language models only propose; deterministic code decides.

Two run modes:

* ``api``          — a provider is built from environment variables and called directly.
* ``agent-hosted`` — no provider is called. Task files are written to ``annotations/tasks/``;
                     an external coding agent (Claude Code, Codex, …) writes JSON answers to
                     ``annotations/answers/`` (``paperaudit tasks …``), which are validated
                     exactly like provider output.

Environment for ``api`` mode (per role: ANNOTATOR, PROPOSER, REFUTER; the generic variable is
the fallback)::

    PAPERAUDIT_<ROLE>_PROVIDER = anthropic | openai        (default: anthropic)
    PAPERAUDIT_<ROLE>_MODEL    = model id
    ANTHROPIC_API_KEY / OPENAI_API_KEY, OPENAI_BASE_URL (OpenAI-compatible servers, Ollama)

Every call is cached by a hash of (model, system, user, schema) under ``logs/llm_cache/``.
"""

from __future__ import annotations

import hashlib
import json
import os
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol


class Provider(Protocol):
    @property
    def name(self) -> str: ...

    @property
    def model(self) -> str: ...

    def complete_json(self, system: str, user: str, schema: dict[str, Any],
                      images: list[str] | None = None) -> dict[str, Any]:
        ...


class ProviderError(RuntimeError):
    pass


def _post(url: str, headers: dict[str, str], body: dict[str, Any], timeout: float = 120) -> Any:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except Exception as e:
        raise ProviderError(f"{url}: {e}") from e


def _json_from_text(text: str) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1].rsplit("```", 1)[0]
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < 0:
        raise ProviderError("no JSON object in model output")
    out = json.loads(text[start:end + 1])
    if not isinstance(out, dict):
        raise ProviderError("model output is not a JSON object")
    return out


def _b64(path: str) -> str:
    import base64

    return base64.b64encode(Path(path).read_bytes()).decode()


def _anthropic_content(user: str, images: list[str] | None) -> Any:
    if not images:
        return user
    return [*({"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                            "data": _b64(p)}} for p in images),
            {"type": "text", "text": user}]


def _openai_content(user: str, images: list[str] | None) -> Any:
    if not images:
        return user
    return [{"type": "text", "text": user},
            *({"type": "image_url", "image_url": {"url": f"data:image/png;base64,{_b64(p)}"}}
              for p in images)]


@dataclass
class AnthropicProvider:
    model: str
    api_key: str
    name: str = "anthropic"
    max_tokens: int = 4096

    def complete_json(self, system: str, user: str, schema: dict[str, Any],
                      images: list[str] | None = None) -> dict[str, Any]:
        tool = {"name": "answer", "description": "Return the answer.", "input_schema": schema}
        r = _post("https://api.anthropic.com/v1/messages",
                  {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"},
                  {"model": self.model, "max_tokens": self.max_tokens, "system": system,
                   "messages": [{"role": "user", "content": _anthropic_content(user, images)}],
                   "tools": [tool],
                   "tool_choice": {"type": "tool", "name": "answer"}})
        for block in r.get("content", []):
            if block.get("type") == "tool_use":
                return dict(block["input"])
        raise ProviderError("no tool_use block in response")


@dataclass
class OpenAIProvider:
    model: str
    api_key: str
    base_url: str = "https://api.openai.com/v1"
    name: str = "openai"

    def complete_json(self, system: str, user: str, schema: dict[str, Any],
                      images: list[str] | None = None) -> dict[str, Any]:
        r = _post(f"{self.base_url.rstrip('/')}/chat/completions",
                  {"authorization": f"Bearer {self.api_key}"},
                  {"model": self.model,
                   "messages": [{"role": "system", "content": system},
                                {"role": "user", "content": _openai_content(
                                    user + "\n\nAnswer with one JSON object matching this "
                                    "schema:\n" + json.dumps(schema), images)}],
                   "response_format": {"type": "json_object"}})
        return _json_from_text(r["choices"][0]["message"]["content"])


@dataclass
class FakeProvider:
    """Deterministic provider for tests: ``answers`` maps a task kind to a JSON answer (or a
    callable taking the user prompt)."""

    answers: dict[str, Any] = field(default_factory=dict)
    name: str = "fake"
    model: str = "fake-1"
    calls: int = 0

    def complete_json(self, system: str, user: str, schema: dict[str, Any],
                      images: list[str] | None = None) -> dict[str, Any]:
        self.calls += 1
        kind = schema.get("title", "")
        a = self.answers.get(kind)
        if a is None:
            raise ProviderError(f"no fake answer for {kind!r}")
        return dict(a(user) if callable(a) else a)


@dataclass
class CachedProvider:
    inner: Provider
    cache_dir: Path

    @property
    def name(self) -> str:
        return self.inner.name

    @property
    def model(self) -> str:
        return self.inner.model

    def complete_json(self, system: str, user: str, schema: dict[str, Any],
                      images: list[str] | None = None) -> dict[str, Any]:
        img_h = [hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in images or []]
        key = hashlib.sha256(json.dumps([self.inner.name, self.inner.model, system, user, schema,
                                         img_h], sort_keys=True).encode()).hexdigest()[:24]
        path = self.cache_dir / f"{key}.json"
        if path.exists():
            return dict(json.loads(path.read_text("utf-8"))["answer"])
        answer = self.inner.complete_json(system, user, schema, images)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"provider": self.inner.name, "model": self.inner.model,
                                    "answer": answer}, ensure_ascii=False), "utf-8")
        return answer


DEFAULT_MODELS = {"anthropic": "claude-sonnet-5-5", "openai": "gpt-5"}


def get_provider(role: str, env: dict[str, str] | None = None) -> Provider:
    """Provider for ``role`` ('annotator' | 'proposer' | 'refuter') from the environment."""
    env = dict(os.environ) if env is None else env
    r = role.upper()
    kind = env.get(f"PAPERAUDIT_{r}_PROVIDER") or env.get("PAPERAUDIT_PROVIDER") or "anthropic"
    model = (env.get(f"PAPERAUDIT_{r}_MODEL") or env.get("PAPERAUDIT_MODEL")
             or DEFAULT_MODELS.get(kind, ""))
    if kind == "anthropic":
        key = env.get("ANTHROPIC_API_KEY")
        if not key:
            raise ProviderError("ANTHROPIC_API_KEY is not set (or use agent-hosted mode)")
        return AnthropicProvider(model=model, api_key=key)
    if kind == "openai":
        key = env.get("OPENAI_API_KEY", "")
        base = env.get("OPENAI_BASE_URL", "https://api.openai.com/v1")
        if not key and "api.openai.com" in base:
            raise ProviderError("OPENAI_API_KEY is not set (or use agent-hosted mode)")
        return OpenAIProvider(model=model, api_key=key, base_url=base)
    raise ProviderError(f"unknown provider {kind!r}")
