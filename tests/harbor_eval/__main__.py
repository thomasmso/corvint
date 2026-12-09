"""
Export the eval cases as Harbor tasks, then run them with Harbor:

    uv run python -m tests.harbor_eval export --suite fixtures --out harbor-tasks/fixtures
    uv run python -m tests.harbor_eval export --suite real-world --out harbor-tasks/real-world \\
        [--case spd_android_max_clean ...]

    PYTHONPATH=. uv run --group harbor harbor run -p harbor-tasks/real-world \\
        -a tests.harbor_eval.agent:CorvintAgent --ak auditor=platform -n 4

`list --json` prints each suite's case ids (for the control panel). `check` tells whether the
cases still agree with the reference data their audits get (see `check.py`):

    uv run python -m tests.harbor_eval check --suite real-world [--case ...] [--live] [--json]

Each Harbor run tests one agent; run it once per auditor mode to compare them. Exporting the
real-world suite checks out every case (about a second each once the game source is cached).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from adtech_agents.config import Config
from adtech_agents.reference_data import fetch_reference_data, load_reference_data
from tests.harbor_eval.check import SNAPSHOT, check_suite
from tests.harbor_eval.export import SUITES, Suite, export_suite, suite_case_ids


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m tests.harbor_eval")
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export", help="Write one Harbor task per scored case.")
    export.add_argument("--suite", choices=SUITES, required=True)
    export.add_argument("--out", type=Path, required=True)
    export.add_argument(
        "--case", action="append", dest="cases", help="Only this case (repeatable)."
    )
    listing = commands.add_parser("list", help="Print each suite's case ids as JSON.")
    listing.add_argument("--json", action="store_true", required=True)
    check = commands.add_parser(
        "check", help="Check the cases against the reference data their audits get."
    )
    check.add_argument("--suite", choices=SUITES, required=True)
    check.add_argument("--case", action="append", dest="cases", help="Only this case (repeatable).")
    check.add_argument(
        "--live",
        action="store_true",
        help="Today's reference data (as end-to-end runs fetch) instead of the snapshot.",
    )
    check.add_argument("--json", action="store_true", help="One JSON object (for the panel).")
    args = parser.parse_args()

    if args.command == "list":
        print(json.dumps({suite: suite_case_ids(suite) for suite in SUITES}))
        return 0
    if args.command == "check":
        return _check(args.suite, args.cases, args.live, args.json)
    tasks = export_suite(args.suite, args.out, args.cases)
    if args.cases and len(tasks) != len(set(args.cases)):
        print(f"Unknown case among {args.cases}", file=sys.stderr)
        return 1
    print(f"Wrote {len(tasks)} tasks to {args.out}")
    return 0


def _check(suite: Suite, cases: list[str] | None, live: bool, as_json: bool) -> int:
    """
    With `--json`, exits 0 whatever it finds, so a non-zero exit means the check itself failed.
    """
    reference = fetch_reference_data(Config()) if live else load_reference_data(SNAPSHOT)
    checks = check_suite(suite, reference, cases)
    failed = [check for check in checks if check.problems]
    if as_json:
        print(
            json.dumps(
                {
                    "reference": "live" if live else "snapshot",
                    "checked": len(checks),
                    "failed": [check.model_dump() for check in failed],
                }
            )
        )
        return 0
    for check in checks:
        print(f"{'ok' if not check.problems else 'PROBLEM':8} {check.case_id}")
        for problem in check.problems:
            print(f"    {problem}")
    print(f"\n{len(checks) - len(failed)}/{len(checks)} cases agree with the reference data")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
