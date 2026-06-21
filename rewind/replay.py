"""The fork-and-replay engine.

Take any recorded step, optionally edit its request, and run it again against
the live API. The result is a new step (with ``parent`` pointing at the original)
so you can diff "what actually happened" against "what would have happened".
"""

from __future__ import annotations

import copy
import datetime as _dt
import time
from dataclasses import dataclass, field
from typing import Any

from .trace import Step, _jsonable


@dataclass
class Edits:
    """Mutations to apply to a step's request before replaying it."""

    model: str | None = None
    system: str | None = None
    append_user: str | None = None
    set_message: tuple[int, str] | None = None  # (index, new text content)
    max_tokens: int | None = None

    def apply(self, request: dict[str, Any]) -> dict[str, Any]:
        req = copy.deepcopy(request)
        if self.model is not None:
            req["model"] = self.model
        if self.system is not None:
            req["system"] = self.system
        if self.max_tokens is not None:
            req["max_tokens"] = self.max_tokens
        if self.set_message is not None:
            idx, text = self.set_message
            msgs = req.setdefault("messages", [])
            if not -len(msgs) <= idx < len(msgs):
                raise IndexError(f"message index {idx} out of range (have {len(msgs)})")
            msgs[idx] = {"role": msgs[idx].get("role", "user"), "content": text}
        if self.append_user is not None:
            req.setdefault("messages", []).append(
                {"role": "user", "content": self.append_user}
            )
        return req

    @property
    def any(self) -> bool:
        return any(
            v is not None
            for v in (
                self.model,
                self.system,
                self.append_user,
                self.set_message,
                self.max_tokens,
            )
        )


def _sanitize_for_replay(request: dict[str, Any]) -> dict[str, Any]:
    """Drop fields the SDK won't accept back as create() kwargs."""
    req = copy.deepcopy(request)
    # Recorded requests are already plain dicts; nothing exotic to strip today,
    # but keep this hook so trace-format changes don't break replay.
    req.pop("stream", None)
    return req


def replay(step: Step, edits: Edits, *, client: Any | None = None) -> Step:
    """Re-run ``step`` (with ``edits`` applied) and return the resulting step."""
    if client is None:
        import anthropic

        client = anthropic.Anthropic()

    request = _sanitize_for_replay(edits.apply(step.request))
    t0 = time.perf_counter()
    resp = client.messages.create(**request)
    latency = (time.perf_counter() - t0) * 1000

    return Step(
        id=0,  # caller assigns/writes into a fork trace
        ts=_dt.datetime.now(_dt.timezone.utc).isoformat(),
        latency_ms=latency,
        request=_jsonable(request),
        response=_jsonable(resp),
        parent=step.id,
        note="fork",
    )
