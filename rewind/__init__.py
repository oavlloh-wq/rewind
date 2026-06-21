"""rewind — a time-travel debugger for LLM agents.

Record every model call your agent makes, then replay reality from any point:
inspect the exact context, edit a past step, and re-run to see what would have
happened.

    from rewind import RewindClient
    client = RewindClient(trace_path="run.jsonl")   # drop-in for anthropic.Anthropic()
    client.messages.create(model="claude-opus-4-8", max_tokens=1024, messages=[...])

Then, in the terminal:

    rewind ls run.jsonl          # timeline of every model call
    rewind show run.jsonl 3      # the full context of call #3
    rewind fork run.jsonl 3      # re-run call #3 (with edits) and diff the result
"""

from .recorder import RewindClient

__version__ = "0.1.0"
__all__ = ["RewindClient", "__version__"]
