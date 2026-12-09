"""
Export the eval cases as Harbor tasks, then run them with Harbor:

    uv run python -m tests.harbor_eval export --suite fixtures --out harbor-tasks/fixtures
    uv run python -m tests.harbor_eval export --suite real-world --out harbor-tasks/real-world \\
        [--case spd_android_max_clean ...]

    PYTHONPATH=. uv run --group harbor harbor run -p harbor-tasks/real-world \\
        -a tests.harbor_eval.agent:CorvintAgent --ak auditor=platform -n 4

`list --json` prints each suite's case ids (for the control panel).

Each Harbor run tests one agent; run it once per auditor mode to compare them. Exporting the
real-world suite checks out every case (about a second each once the game source is cached).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from tests.harbor_eval.export import SUITES, export_suite, suite_case_ids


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
    args = parser.parse_args()

    if args.command == "list":
        print(json.dumps({suite: suite_case_ids(suite) for suite in SUITES}))
        return 0
    tasks = export_suite(args.suite, args.out, args.cases)
    if args.cases and len(tasks) != len(set(args.cases)):
        print(f"Unknown case among {args.cases}", file=sys.stderr)
        return 1
    print(f"Wrote {len(tasks)} tasks to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
