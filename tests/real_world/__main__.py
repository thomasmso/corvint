"""
Inspect real-world cases:

    uv run python -m tests.real_world list [--json]
    uv run python -m tests.real_world checkout <case_id> --out <dir>
    uv run python -m tests.real_world verify
    uv run python -m tests.real_world max-account [--case <case_id>] --out <file>
    uv run python -m tests.real_world score <case_id> --report <adtech audit output> [--board]
    uv run python -m tests.real_world run-app <case_id> --out <dir> [--timeout <s>] [--avd <name>]
        [--fix <report.json>] [--model <model>]

A checked-out case is a git worktree of the pinned commit, so `git -C <dir> diff` shows every
change the case made. Delete the directory when done. `verify` checks out every case and compares
its tree hash with the recorded one. A case's MAX account (`max-account --case`) is the one its
board run serves, and `score --board` also expects what that account shows. `run-app` builds a
case and runs it on the Android emulator until its interstitial shows (see run_app.py).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from adtech_agents.schemas import AuditReport
from adtech_agents.scoring import score_case
from tests.real_world.cases import CASES, find_case
from tests.real_world.fix_app import integration_fix
from tests.real_world.gh_game_source_utils import (
    CACHE_DIR,
    NO_CHANGES,
    CheckoutError,
    checkout_case,
    tree_hash,
)
from tests.real_world.max_account import max_account
from tests.real_world.run_app import FAILED, NOT_SHOWN, SHOWN, AppRunError, run_app, runnable


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.real_world")
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="List the cases.")
    listing.add_argument("--json", action="store_true", help="One JSON array (for the panel).")
    checkout = commands.add_parser("checkout", help="Write one case to a directory.")
    checkout.add_argument("case_id")
    checkout.add_argument("--out", type=Path, required=True)
    commands.add_parser("verify", help="Check every case against its recorded tree hash.")
    account = commands.add_parser(
        "max-account", help="Write the mock MAX API's account (for `adtech max-api serve`)."
    )
    account.add_argument("--case", dest="case_id", help="The account as this case changes it.")
    account.add_argument("--out", type=Path, required=True)
    score = commands.add_parser(
        "score", help="Score a report (`adtech audit`'s output) against a case; prints JSON."
    )
    score.add_argument("case_id")
    score.add_argument("--report", type=Path, required=True)
    score.add_argument(
        "--board", action="store_true", help="The audit had the message board: expect its findings."
    )
    run = commands.add_parser(
        "run-app", help="Build a case and run it on the Android emulator until its ad shows."
    )
    run.add_argument("case_id")
    run.add_argument("--out", type=Path, required=True, help="For screen.png and emulator.log.")
    run.add_argument("--timeout", type=float, default=180.0, help="Seconds to wait for the ad.")
    run.add_argument("--avd", help="The virtual device (default CORVINT_AVD or the first).")
    run.add_argument(
        "--fix", type=Path, help="An audit report: the integration agent fixes it before the build."
    )
    run.add_argument("--model", help="The integration agent's model (default the auditor's).")
    args = parser.parse_args()

    match args.command:
        case "list" if args.json:
            listed = [
                {
                    "case_id": case.case_id,
                    "description": case.description,
                    "scored": case.expected_findings is not None,
                    "board_only": case.board_only,
                    "runnable": runnable(case),
                }
                for case in CASES
            ]
            print(json.dumps(listed))
        case "list":
            for case in CASES:
                scored = "scored" if case.expected_findings is not None else "base  "
                board = "board" if case.board_only else "     "
                print(f"{case.case_id:40} {scored} {board}  {case.description}")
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
            changes = find_case(args.case_id).account if args.case_id else NO_CHANGES
            args.out.write_text(max_account(changes=changes).model_dump_json(indent=2) + "\n")
            print(f"Wrote {args.out}")
        case "score":
            case = find_case(args.case_id)
            if case.expected_findings is None:
                print(f"{case.case_id} is not scored", file=sys.stderr)
                return 1
            report = AuditReport.model_validate_json(args.report.read_text())
            print(score_case(report.findings, case.scored(args.board)).model_dump_json())
        case "run-app":
            try:
                args.out.mkdir(parents=True, exist_ok=True)
                fix = None if args.fix is None else integration_fix(args.fix, args.out, args.model)
                shown = run_app(find_case(args.case_id), args.out, args.timeout, args.avd, fix)
            except (AppRunError, CheckoutError, OSError, ValueError) as exc:
                print(f"Error: {exc}", flush=True)
                return FAILED
            return SHOWN if shown else NOT_SHOWN
    return 0


if __name__ == "__main__":
    sys.exit(main())
