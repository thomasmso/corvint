"""
Inspect real-world cases:

    uv run python -m tests.real_world list
    uv run python -m tests.real_world checkout <case_id> --out <dir>

A checked-out case is a git worktree of the pinned upstream commit, so `git -C <dir> diff` shows
every change the case made. Delete the directory when done.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from tests.real_world.cases import CASES, find_case
from tests.real_world.gh_game_source_utils import CACHE_DIR, checkout_case


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m tests.real_world")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="List the cases.")
    build = commands.add_parser("checkout", help="Write one case to a directory.")
    build.add_argument("case_id")
    build.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    if args.command == "list":
        for case in CASES:
            scored = "scored" if case.expected_findings is not None else "base  "
            print(f"{case.case_id:40} {scored}  {case.description}")
        return
    case = find_case(args.case_id)
    with checkout_case(case, args.out) as path:
        print(f"{case.case_id}: {len(case.changes)} changes applied at {path}")
        print(f"See them with: git -C {path} diff")
        print(f"Upstream cache: {CACHE_DIR}")


if __name__ == "__main__":
    main()
