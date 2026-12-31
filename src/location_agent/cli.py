"""The ``tot`` command."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from location_agent import __version__
from location_agent.logging import EventLogger
from location_agent.memory import MemoryFileError, MemoryStore, set_aside_memory_file
from location_agent.session import SessionController

MEMORY_FILE = "location_memory.json"
EVENT_FILE = "agent_events.jsonl"


def memory_folder(chosen: str | None = None) -> Path:
    """Where the command keeps its memory.

    In order: ``--memory``, the ``TOT_HOME`` variable, a ``runtime`` folder with
    a memory in the current folder (used by earlier versions, and by ``Agent()``
    in your own scripts), then ``~/.tot-agent``.
    """
    explicit = chosen or os.environ.get("TOT_HOME")
    if explicit:
        return Path(explicit).expanduser()
    local = Path.cwd() / "runtime"
    if (local / MEMORY_FILE).is_file():
        return local
    return Path.home() / ".tot-agent"


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tot",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Train of Thought Agent: teach a small agent to recognize places by how\n"
        "bright they are, correct it when it is wrong, and see everything it remembers.",
        epilog="commands:\n"
        "  tot demo    watch it learn, guess and be corrected (nothing is saved)\n"
        "  tot ui      open the visual version in your browser (runs on this computer)\n"
        "  tot         talk to it here in the terminal\n\n"
        "New here? Start with: tot demo",
    )
    parser.add_argument(
        "command", nargs="?", choices=("chat", "ui", "demo"), default="chat", help=argparse.SUPPRESS
    )
    parser.add_argument("-V", "--version", action="version", version=f"tot-agent {__version__}")
    parser.add_argument(
        "--memory", metavar="FOLDER", help="where to keep the memory (default: ~/.tot-agent)"
    )
    parser.add_argument(
        "-q", "--quiet", action="store_true", help="short, stable prompts for scripts"
    )
    parser.add_argument(
        "--reset", action="store_true", help="forget everything, keeping a dated backup, and exit"
    )
    parser.add_argument("--port", type=int, default=8765, help="port for 'tot ui' (default: 8765)")
    parser.add_argument(
        "--no-browser", action="store_true", help="with 'tot ui', do not open a browser window"
    )
    return parser


def _reset(path: Path) -> str:
    try:
        count = MemoryStore(path).reset_memory()
    except MemoryFileError:
        backup = set_aside_memory_file(path)
        MemoryStore(path)
        return f"Memory reset. The unreadable file was kept as {backup}"
    return f"Memory reset — {count} location model(s) removed."


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    if args.command == "demo":
        from location_agent.demo import run_demo

        run_demo()
        return 0

    folder = memory_folder(args.memory)
    path = folder / MEMORY_FILE
    try:
        if args.reset:
            print(_reset(path))
        elif args.command == "ui":
            from location_agent.ui.server import serve

            serve(folder, port=args.port, open_browser=not args.no_browser)
        else:
            SessionController(
                store=MemoryStore(path),
                event_logger=EventLogger(folder / EVENT_FILE),
                quiet=args.quiet,
            ).run()
    except MemoryFileError as exc:
        print(f"Sorry, I can't use this memory: {exc.reason}.\n  File: {exc.path}", file=sys.stderr)
        if "damaged" in exc.reason:
            print(
                "Nothing was changed. To set the file aside and start fresh, add --reset;\n"
                "to use another folder, add --memory FOLDER.",
                file=sys.stderr,
            )
        elif "newer" not in exc.reason:
            print("To use another folder, add --memory FOLDER.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
