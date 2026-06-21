"""rewind command-line interface: ls / show / fork."""

from __future__ import annotations

import argparse
import os
import sys

from . import __version__
from .replay import Edits, replay
from .trace import Step, Trace


# --- color helpers (no third-party deps) ---------------------------------------

def _color_on() -> bool:
    return sys.stdout.isatty() and os.environ.get("NO_COLOR") is None


class C:
    def __init__(self, on: bool) -> None:
        g = lambda code: code if on else ""  # noqa: E731
        self.red, self.green, self.yellow = g("\033[31m"), g("\033[32m"), g("\033[33m")
        self.blue, self.magenta, self.cyan = g("\033[34m"), g("\033[35m"), g("\033[36m")
        self.dim, self.bold, self.reset = g("\033[2m"), g("\033[1m"), g("\033[0m")


COLOR = C(_color_on())


def _trunc(text: str, width: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= width else text[: width - 1] + "…"


def _stop_color(stop: str | None) -> str:
    return {
        "end_turn": COLOR.green,
        "tool_use": COLOR.cyan,
        "max_tokens": COLOR.yellow,
        "refusal": COLOR.red,
    }.get(stop or "", COLOR.dim)


# --- commands ------------------------------------------------------------------

def cmd_ls(args: argparse.Namespace) -> int:
    trace = Trace.load(args.trace)
    if not trace.steps:
        print(f"{COLOR.dim}(empty trace){COLOR.reset}")
        return 0

    print(
        f"{COLOR.bold}{'#':>3}  {'model':<18} {'msgs':>4} {'in→out tok':>12} "
        f"{'lat':>7}  {'stop':<10} preview{COLOR.reset}"
    )
    for s in trace.steps:
        usage = s.usage
        toks = f"{usage.get('input_tokens', '?')}→{usage.get('output_tokens', '?')}"
        if s.error:
            preview = f"{COLOR.red}ERROR: {_trunc(s.error, 50)}{COLOR.reset}"
            stop = "error"
        else:
            calls = s.tool_calls()
            if calls:
                names = ", ".join(c.get("name", "?") for c in calls)
                preview = f"{COLOR.cyan}🛠  {_trunc(names, 50)}{COLOR.reset}"
            else:
                preview = _trunc(s.text() or "(no text)", 50)
            stop = s.stop_reason or "?"
        fork = f"{COLOR.magenta} ⑂{s.parent}{COLOR.reset}" if s.parent is not None else ""
        print(
            f"{COLOR.bold}{s.id:>3}{COLOR.reset}  {s.model:<18} {len(s.messages):>4} "
            f"{toks:>12} {s.latency_ms / 1000:>6.1f}s  "
            f"{_stop_color(stop)}{stop:<10}{COLOR.reset} {preview}{fork}"
        )
    return 0


def _print_message(role: str, content, label_color: str) -> None:
    print(f"{label_color}{COLOR.bold}{role}{COLOR.reset}")
    if isinstance(content, str):
        print(f"  {_indent(content)}")
        return
    for block in content if isinstance(content, list) else [content]:
        if not isinstance(block, dict):
            print(f"  {_indent(str(block))}")
            continue
        btype = block.get("type")
        if btype == "text":
            print(f"  {_indent(block.get('text', ''))}")
        elif btype == "tool_use":
            print(f"  {COLOR.cyan}🛠  tool_use {block.get('name')}{COLOR.reset}")
            print(f"     {COLOR.dim}{_indent(str(block.get('input', {})), 5)}{COLOR.reset}")
        elif btype == "tool_result":
            body = block.get("content", "")
            print(f"  {COLOR.yellow}↩  tool_result{COLOR.reset}")
            print(f"     {COLOR.dim}{_indent(_stringify(body), 5)}{COLOR.reset}")
        else:
            print(f"  {COLOR.dim}[{btype}]{COLOR.reset}")


def _stringify(body) -> str:
    if isinstance(body, str):
        return body
    if isinstance(body, list):
        out = []
        for b in body:
            if isinstance(b, dict) and b.get("type") == "text":
                out.append(b.get("text", ""))
            else:
                out.append(str(b))
        return "\n".join(out)
    return str(body)


def _indent(text: str, pad: int = 2) -> str:
    prefix = " " * pad
    return ("\n" + prefix).join(text.splitlines()) if text else ""


def cmd_show(args: argparse.Namespace) -> int:
    trace = Trace.load(args.trace)
    s = trace.get(args.id)

    bar = "─" * 60
    print(f"{COLOR.bold}{COLOR.blue}{bar}{COLOR.reset}")
    print(
        f"{COLOR.bold}step {s.id}{COLOR.reset}  {s.model}  "
        f"{COLOR.dim}{s.ts}  {s.latency_ms / 1000:.1f}s{COLOR.reset}"
    )
    if s.parent is not None:
        print(f"{COLOR.magenta}forked from step {s.parent}{COLOR.reset}")
    print(f"{COLOR.bold}{COLOR.blue}{bar}{COLOR.reset}")

    if s.system:
        sys_text = s.system if isinstance(s.system, str) else _stringify(s.system)
        print(f"\n{COLOR.magenta}{COLOR.bold}system{COLOR.reset}")
        print(f"  {_indent(sys_text)}")

    if s.tools:
        names = ", ".join(t.get("name", t.get("type", "?")) for t in s.tools)
        print(f"\n{COLOR.cyan}{COLOR.bold}tools{COLOR.reset}  {names}")

    print(f"\n{COLOR.bold}── context ({len(s.messages)} messages) ──{COLOR.reset}")
    for msg in s.messages:
        role = msg.get("role", "?")
        color = COLOR.green if role == "user" else COLOR.blue
        _print_message(role, msg.get("content", ""), color)

    print(f"\n{COLOR.bold}── response ──{COLOR.reset}")
    if s.error:
        print(f"  {COLOR.red}ERROR: {s.error}{COLOR.reset}")
    else:
        _print_message("assistant", s.response.get("content", []) if s.response else [], COLOR.blue)
        u = s.usage
        print(
            f"\n{COLOR.dim}stop={s.stop_reason}  "
            f"in={u.get('input_tokens')} out={u.get('output_tokens')} "
            f"cache_read={u.get('cache_read_input_tokens', 0)}{COLOR.reset}"
        )
    return 0


def cmd_fork(args: argparse.Namespace) -> int:
    trace = Trace.load(args.trace)
    original = trace.get(args.id)

    edits = Edits(
        model=args.model,
        system=args.system,
        append_user=args.append_user,
        max_tokens=args.max_tokens,
        set_message=(args.set_message[0], args.set_message[1]) if args.set_message else None,
    )

    if not edits.any:
        print(
            f"{COLOR.yellow}No edits given — replaying step {args.id} as-is "
            f"(useful for checking nondeterminism).{COLOR.reset}"
        )

    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
        print(
            f"{COLOR.red}fork needs an API key to replay.{COLOR.reset}\n"
            "Set one with: export ANTHROPIC_API_KEY=sk-ant-...",
            file=sys.stderr,
        )
        return 1

    print(f"{COLOR.dim}replaying step {args.id}…{COLOR.reset}", flush=True)
    try:
        new = replay(original, edits)
    except Exception as exc:  # noqa: BLE001
        print(f"{COLOR.red}replay failed: {exc}{COLOR.reset}", file=sys.stderr)
        return 1

    # Persist the fork so it shows up in `ls`.
    out_path = args.out or args.trace
    out_trace = Trace.load(out_path)
    new.id = (max((s.id for s in out_trace.steps), default=-1)) + 1
    out_trace.append(new)

    _print_diff(original, new)
    print(
        f"\n{COLOR.dim}saved as step {new.id} in {out_path} "
        f"(see it with: rewind show {out_path} {new.id}){COLOR.reset}"
    )
    return 0


def _print_diff(original: Step, new: Step) -> None:
    bar = "═" * 60
    print(f"\n{COLOR.bold}{bar}{COLOR.reset}")
    print(f"{COLOR.bold}  original (step {original.id}){COLOR.reset}")
    print(f"{COLOR.dim}{bar}{COLOR.reset}")
    print(_render_outcome(original))
    print(f"\n{COLOR.bold}{COLOR.magenta}{bar}{COLOR.reset}")
    print(f"{COLOR.bold}{COLOR.magenta}  forked outcome{COLOR.reset}")
    print(f"{COLOR.magenta}{bar}{COLOR.reset}")
    print(_render_outcome(new))


def _render_outcome(s: Step) -> str:
    calls = s.tool_calls()
    if calls:
        lines = [f"  🛠  {c.get('name')}({c.get('input', {})})" for c in calls]
        head = "\n".join(lines)
    else:
        head = "  " + _indent(s.text() or "(no text)")
    u = s.usage
    meta = (
        f"  {COLOR.dim}stop={s.stop_reason} out_tok={u.get('output_tokens')} "
        f"lat={s.latency_ms / 1000:.1f}s{COLOR.reset}"
    )
    return head + "\n" + meta


# --- entrypoint ----------------------------------------------------------------

def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="rewind",
        description="Time-travel debugger for LLM agents.",
    )
    p.add_argument("--version", action="version", version=f"rewind {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    ls = sub.add_parser("ls", help="list every model call in a trace")
    ls.add_argument("trace")
    ls.set_defaults(func=cmd_ls)

    show = sub.add_parser("show", help="show the full context + response of one call")
    show.add_argument("trace")
    show.add_argument("id", type=int)
    show.set_defaults(func=cmd_show)

    fork = sub.add_parser("fork", help="re-run a call (optionally edited) and diff the result")
    fork.add_argument("trace")
    fork.add_argument("id", type=int)
    fork.add_argument("--model", help="replay with a different model")
    fork.add_argument("--system", help="replace the system prompt")
    fork.add_argument("--append-user", help="append a user message before replaying")
    fork.add_argument(
        "--set-message",
        nargs=2,
        metavar=("INDEX", "TEXT"),
        help="replace message at INDEX (negative ok) with TEXT",
    )
    fork.add_argument("--max-tokens", type=int, help="override max_tokens")
    fork.add_argument("--out", help="write the fork to a different trace file")
    fork.set_defaults(func=cmd_fork)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "fork" and args.set_message:
        try:
            args.set_message = (int(args.set_message[0]), args.set_message[1])
        except ValueError:
            parser.error("--set-message INDEX must be an integer")
    try:
        return args.func(args)
    except FileNotFoundError as exc:
        print(f"{COLOR.red}trace not found: {exc.filename}{COLOR.reset}", file=sys.stderr)
        return 1
    except KeyError as exc:
        print(f"{COLOR.red}{exc}{COLOR.reset}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
