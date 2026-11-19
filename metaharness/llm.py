"""The frozen base model M, wrapped so every call a harness makes is traced to disk.

Harnesses receive a TracedLLM and call `llm.complete(prompt, system=None, max_tokens=...)`.
"""
from __future__ import annotations

import json
import threading
import time
from contextlib import contextmanager
from pathlib import Path

# Models that accept the server-side refusal fallback beta.
_FALLBACK_MODELS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}


class AnthropicBackend:
    def __init__(self, model: str, effort: str | None):
        import anthropic

        self.model, self.effort = model, effort
        self.client = anthropic.Anthropic(max_retries=4)

    def complete(self, prompt: str, system: str | None, max_tokens: int):
        kwargs: dict = dict(
            model=self.model,
            max_tokens=max_tokens,
            messages=[{"role": "user", "content": prompt}],
        )
        if system:
            kwargs["system"] = system
        if self.effort:
            kwargs["output_config"] = {"effort": self.effort}
        if self.model in _FALLBACK_MODELS:
            resp = self.client.beta.messages.create(
                betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs
            )
        else:
            resp = self.client.messages.create(**kwargs)
        text = "".join(b.text for b in resp.content if b.type == "text")
        if resp.stop_reason == "refusal":
            text = ""
        return text, resp.usage.input_tokens, resp.usage.output_tokens


class TracedLLM:
    """What a harness sees. Thread-safe; attributes each call to the current task."""

    def __init__(self, backend, trace_dir: Path):
        self._backend = backend
        self._dir = Path(trace_dir)
        self._dir.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()

    @contextmanager
    def task(self, task_id: str):
        t = {"id": task_id, "calls": 0, "input_tokens": 0, "output_tokens": 0}
        self._local.task = t
        try:
            yield t
        finally:
            self._local.task = None

    def log(self, record: dict) -> None:
        """Append any JSON record to the current task's trace (harnesses may use this too)."""
        t = getattr(self._local, "task", None)
        name = t["id"] if t else "_untracked"
        with open(self._dir / f"{name}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")

    def complete(self, prompt: str, system: str | None = None, max_tokens: int = 2048) -> str:
        t = getattr(self._local, "task", None)
        rec = {"event": "llm_call", "system": system, "prompt": prompt}
        t0 = time.time()
        try:
            text, tin, tout = self._backend.complete(str(prompt), system, max_tokens)
        except Exception as e:
            rec.update(error=f"{type(e).__name__}: {e}", latency_s=round(time.time() - t0, 3))
            self.log(rec)
            raise
        rec.update(output=text, input_tokens=tin, output_tokens=tout, latency_s=round(time.time() - t0, 3))
        if t:
            t["calls"] += 1
            t["input_tokens"] += tin
            t["output_tokens"] += tout
            rec["call"] = t["calls"]
        self.log(rec)
        return text
