"""
Fixture data: the real-world cases. Each upstream is pinned to a full commit SHA. Changes that
quote code from a GPL-licensed app go in a module of their own, under that app's license.
"""

from __future__ import annotations

from tests.real_world.gh_game_source_utils import Case, Upstream

SHATTERED_PIXEL_DUNGEON = Upstream(
    url="https://github.com/00-Evan/shattered-pixel-dungeon",
    commit="0fbf411d7e785c4cd99e2459d5361e2c534d65f6",  # v4.0.3
)

CASES = [
    Case(
        case_id="spd_android_upstream",
        upstream=SHATTERED_PIXEL_DUNGEON,
        description="Shattered Pixel Dungeon v4.0.3 as published, before the MAX integration.",
    ),
]


def find_case(case_id: str) -> Case:
    for case in CASES:
        if case.case_id == case_id:
            return case
    raise KeyError(f"no real-world case {case_id!r}; known: {', '.join(c.case_id for c in CASES)}")
