"""
Inspect real-world cases:

    uv run python -m tests.real_world list
    uv run python -m tests.real_world checkout <case_id> --out <dir>
    uv run python -m tests.real_world verify
    uv run python -m tests.real_world max-account --out <file>

A checked-out case is a git worktree of the pinned commit, so `git -C <dir> diff` shows every
change the case made. Delete the directory when done. `verify` checks out every case and compares
its tree hash with the recorded one.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from tests.real_world.cases import CASES, find_case
from tests.real_world.gh_game_source_utils import CACHE_DIR, checkout_case, tree_hash
from tests.real_world.max_account import max_account


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.real_world")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="List the cases.")
    checkout = commands.add_parser("checkout", help="Write one case to a directory.")
    checkout.add_argument("case_id")
    checkout.add_argument("--out", type=Path, required=True)
    commands.add_parser("verify", help="Check every case against its recorded tree hash.")
    account = commands.add_parser(
        "max-account", help="Write the mock MAX API's account (for `adtech max-api serve`)."
    )
    account.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()

    match args.command:
        case "list":
            for case in CASES:
                scored = "scored" if case.expected_findings is not None else "base  "
                print(f"{case.case_id:40} {scored}  {case.description}")
        case "checkout":
            case = find_case(args.case_id)
            with checkout_case(case, args.out) as path:
                print(f"{case.case_id}: {len(case.changes)} changes applied at {path}")
                print(f"See them with: git -C {path} diff")
                print(f"Game source cache: {CACHE_DIR}")
        case "verify":
            failed = 0
            for case in CASES:
                with checkout_case(case) as path:
                    actual = tree_hash(path)
                if actual == case.tree_hash:
                    print(f"ok       {case.case_id}")
                else:
                    failed += 1
                    print(f"CHANGED  {case.case_id}: recorded {case.tree_hash}, got {actual}")
            return 1 if failed else 0
        case "max-account":
            args.out.write_text(max_account().model_dump_json(indent=2) + "\n")
            print(f"Wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
