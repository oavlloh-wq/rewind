"""The drop-in recording client.

Wrap your normal Anthropic client and every ``messages.create`` call is written
to a trace file as it happens — no other code changes.
"""

from __future__ import annotations

import datetime as _dt
import threading
import time
from typing import Any

from .trace import Step, _jsonable


class _Messages:
    """Proxy around ``client.messages`` that records ``create`` calls."""

    def __init__(self, inner: Any, recorder: "RewindClient") -> None:
        self._inner = inner
        self._rec = recorder

    def create(self, **kwargs: Any) -> Any:
        t0 = time.perf_counter()
        try:
            resp = self._inner.create(**kwargs)
        except Exception as exc:  # record the failure too, then re-raise
            self._rec._write(kwargs, None, (time.perf_counter() - t0) * 1000, error=str(exc))
            raise
        self._rec._write(kwargs, resp, (time.perf_counter() - t0) * 1000)
        return resp

    def __getattr__(self, name: str) -> Any:
        # stream(), count_tokens(), etc. pass straight through (not recorded yet).
        return getattr(self._inner, name)


class RewindClient:
    """A drop-in replacement for ``anthropic.Anthropic`` that records calls.

    Args:
        trace_path: where to append the JSONL trace.
        client: an existing Anthropic client to wrap. If omitted, one is created
            with the default environment-based auth.
    """

    def __init__(self, trace_path: str = "rewind.jsonl", client: Any | None = None) -> None:
        if client is None:
            import anthropic  # imported lazily so the package installs without a key

            client = anthropic.Anthropic()
        self._client = client
        self._trace_path = trace_path
        self._lock = threading.Lock()
        self._next_id = 0
        self.messages = _Messages(client.messages, self)

    # -- internal --------------------------------------------------------------

    def _write(
        self,
        request: dict[str, Any],
        response: Any,
        latency_ms: float,
        error: str | None = None,
    ) -> None:
        import json

        with self._lock:
            step = Step(
                id=self._next_id,
                ts=_dt.datetime.now(_dt.timezone.utc).isoformat(),
                latency_ms=latency_ms,
                request=_jsonable(request),
                response=_jsonable(response) if response is not None else None,
                error=error,
            )
            self._next_id += 1
            with open(self._trace_path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(step.to_json(), ensure_ascii=False) + "\n")

    def __getattr__(self, name: str) -> Any:
        # beta, models, files, with_options, etc. delegate to the real client.
        return getattr(self._client, name)
