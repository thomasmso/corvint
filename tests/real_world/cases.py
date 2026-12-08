"""
Fixture data: the real-world cases. The games and their commits come from `games.toml`, and
each case records the tree hash of its checkout (`python -m tests.real_world verify` prints
them).
"""

from __future__ import annotations

from tests.real_world.gh_game_source_utils import Case, load_games

GAMES = load_games()
SHATTERED_PIXEL_DUNGEON = GAMES["shattered-pixel-dungeon"]

CASES = [
    Case(
        case_id="spd_android_upstream",
        upstream=SHATTERED_PIXEL_DUNGEON.base,
        description="Shattered Pixel Dungeon v4.0.3 as published, before the MAX integration.",
        tree_hash="fee1857476288c92ab2f5116e4d11580c048e4dd",
    ),
]


def find_case(case_id: str) -> Case:
    for case in CASES:
        if case.case_id == case_id:
            return case
    raise KeyError(f"no real-world case {case_id!r}; known: {', '.join(c.case_id for c in CASES)}")
