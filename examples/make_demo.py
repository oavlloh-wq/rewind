"""Generate examples/demo.jsonl — a realistic recorded agent run, no API needed.

This is what a `rewind` trace looks like after wrapping a real agent. It lets you
try `rewind ls` / `rewind show` immediately, before you have a key or a real run.

    python examples/make_demo.py
    rewind ls examples/demo.jsonl
"""

import json
import os

SYSTEM = (
    "You are a travel assistant. Use the get_weather tool to look up conditions, "
    "then give one concrete clothing recommendation. Be brief."
)
TOOLS = [
    {
        "name": "get_weather",
        "description": "Get the current weather for a city.",
        "input_schema": {
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
    }
]


def step(i, messages, content, stop_reason, in_tok, out_tok, latency, cache_read=0):
    return {
        "id": i,
        "ts": f"2026-06-21T10:0{i}:00+00:00",
        "latency_ms": latency,
        "request": {
            "model": "claude-opus-4-8",
            "max_tokens": 1024,
            "system": SYSTEM,
            "tools": TOOLS,
            "messages": messages,
        },
        "response": {
            "model": "claude-opus-4-8",
            "stop_reason": stop_reason,
            "content": content,
            "usage": {
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "cache_read_input_tokens": cache_read,
            },
        },
        "error": None,
    }


def main():
    here = os.path.dirname(__file__)
    out = os.path.join(here, "demo.jsonl")

    m0 = [{"role": "user", "content": "I land in Paris in an hour. What should I wear?"}]
    s0 = step(
        0, m0,
        [{"type": "tool_use", "id": "toolu_1", "name": "get_weather", "input": {"city": "Paris"}}],
        "tool_use", 412, 38, 1840.0,
    )

    m1 = m0 + [
        {"role": "assistant", "content": s0["response"]["content"]},
        {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "toolu_1",
             "content": "Paris: 8°C, light rain, wind 20 km/h."}
        ]},
    ]
    s1 = step(
        1, m1,
        [{"type": "text", "text": "Bring a warm waterproof jacket and an umbrella — "
          "it's 8°C with light rain and gusty wind in Paris right now."}],
        "end_turn", 498, 41, 1320.0, cache_read=412,
    )

    # A second, buggier turn: the user asks a follow-up, but the agent re-calls the
    # tool for the wrong city — exactly the kind of thing you want to fork & fix.
    m2 = m1 + [
        {"role": "assistant", "content": s1["response"]["content"]},
        {"role": "user", "content": "And my connection in Rome tomorrow morning?"},
    ]
    s2 = step(
        2, m2,
        [{"type": "tool_use", "id": "toolu_2", "name": "get_weather", "input": {"city": "Paris"}}],
        "tool_use", 561, 36, 1655.0, cache_read=498,
    )

    with open(out, "w", encoding="utf-8") as fh:
        for s in (s0, s1, s2):
            fh.write(json.dumps(s, ensure_ascii=False) + "\n")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
