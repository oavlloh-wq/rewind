"""The trace file format and helpers.

A trace is a JSONL file: one JSON object per line, each describing a single
`messages.create` call — the exact request that went out and the response that
came back. This is the recording you later inspect, fork, and replay.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any


def _jsonable(obj: Any) -> Any:
    """Best-effort conversion of SDK objects into plain JSON-able structures."""
    if obj is None or isinstance(obj, (bool, int, float, str)):
        return obj
    # Anthropic SDK response objects (pydantic v2) expose to_dict()/model_dump().
    for method in ("to_dict", "model_dump"):
        fn = getattr(obj, method, None)
        if callable(fn):
            try:
                return fn(mode="json") if method == "model_dump" else fn()
            except TypeError:
                return fn()
    if isinstance(obj, dict):
        return {k: _jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_jsonable(v) for v in obj]
    return str(obj)


@dataclass
class Step:
    """One recorded model call."""

    id: int
    ts: str
    latency_ms: float
    request: dict[str, Any]
    response: dict[str, Any] | None = None
    error: str | None = None
    parent: int | None = None  # set on forked steps: which step this branched from
    note: str | None = None

    # --- convenient accessors -------------------------------------------------

    @property
    def model(self) -> str:
        if self.response and self.response.get("model"):
            return self.response["model"]
        return self.request.get("model", "?")

    @property
    def messages(self) -> list[dict[str, Any]]:
        return self.request.get("messages", []) or []

    @property
    def system(self) -> Any:
        return self.request.get("system")

    @property
    def tools(self) -> list[dict[str, Any]]:
        return self.request.get("tools", []) or []

    @property
    def stop_reason(self) -> str | None:
        return (self.response or {}).get("stop_reason")

    @property
    def usage(self) -> dict[str, Any]:
        return (self.response or {}).get("usage", {}) or {}

    def text(self) -> str:
        """The concatenated text the model produced (ignores tool_use blocks)."""
        if not self.response:
            return ""
        parts = []
        for block in self.response.get("content", []) or []:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(block.get("text", ""))
        return "".join(parts)

    def tool_calls(self) -> list[dict[str, Any]]:
        if not self.response:
            return []
        return [
            b
            for b in (self.response.get("content", []) or [])
            if isinstance(b, dict) and b.get("type") == "tool_use"
        ]

    def to_json(self) -> dict[str, Any]:
        d = {
            "id": self.id,
            "ts": self.ts,
            "latency_ms": round(self.latency_ms, 1),
            "request": _jsonable(self.request),
            "response": _jsonable(self.response),
            "error": self.error,
        }
        if self.parent is not None:
            d["parent"] = self.parent
        if self.note is not None:
            d["note"] = self.note
        return d

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> "Step":
        return cls(
            id=d["id"],
            ts=d.get("ts", ""),
            latency_ms=d.get("latency_ms", 0.0),
            request=d.get("request", {}) or {},
            response=d.get("response"),
            error=d.get("error"),
            parent=d.get("parent"),
            note=d.get("note"),
        )


@dataclass
class Trace:
    path: str
    steps: list[Step] = field(default_factory=list)

    @classmethod
    def load(cls, path: str) -> "Trace":
        steps: list[Step] = []
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    steps.append(Step.from_json(json.loads(line)))
        return cls(path=path, steps=steps)

    def get(self, step_id: int) -> Step:
        for s in self.steps:
            if s.id == step_id:
                return s
        raise KeyError(f"no step with id {step_id} in {self.path}")

    def append(self, step: Step) -> None:
        self.steps.append(step)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(step.to_json(), ensure_ascii=False) + "\n")
