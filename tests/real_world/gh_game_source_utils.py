"""
Check out a real-world case as a directory: the game's GitHub repository at its pinned commit,
with the case's changes applied in order. Used by the evals, by `python -m tests.real_world
checkout` for inspection, and later by Harbor task images.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import threading
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from adtech_agents.scoring import ExpectedFinding, ScoredCase
from tests.changes import Change, apply_change

# One bare repository per game, holding only the pinned commits; outside this repository
CACHE_DIR = Path(
    os.environ.get("CORVINT_UPSTREAM_CACHE", Path.home() / ".cache" / "corvint" / "upstream")
)

GAMES_FILE = Path(__file__).with_name("games.toml")

_COMMIT = re.compile(r"[0-9a-f]{40}")
_WORKTREES = threading.Lock()


@dataclass(frozen=True)
class Upstream:
    url: str
    commit: str
    """
    Full 40-character SHA, so the fetch is exact and the anchors of every change stay valid.
    """

    @property
    def cache_name(self) -> str:
        """
        `owner__repo`, e.g. `00-Evan__shattered-pixel-dungeon`.
        """
        return "__".join(self.url.rstrip("/").removesuffix(".git").split("/")[-2:])


@dataclass(frozen=True)
class AndroidRun:
    """
    How `run-app` installs and starts a game built with `Game.build` on the Android emulator.
    """

    apk: str
    """
    The built APK, relative to the checkout.
    """
    activity: str


@dataclass(frozen=True)
class Game:
    """
    One table of `games.toml`.
    """

    name: str
    upstream: str
    fork: str
    submodule: str
    base_commit: str
    engine: str
    platforms: list[str]
    build: str
    integration_branch: str | None = None
    integration_commit: str | None = None
    run: AndroidRun | None = None

    @property
    def base(self) -> Upstream:
        return Upstream(url=self.fork, commit=self.base_commit)

    @property
    def integration(self) -> Upstream:
        if self.integration_commit is None:
            raise CheckoutError(f"{self.name}: no integration_commit in games.toml yet")
        return Upstream(url=self.fork, commit=self.integration_commit)

    @property
    def pinned_commit(self) -> str:
        """
        The commit the submodule points at: the integration once it exists, else the base.
        """
        return self.integration_commit or self.base_commit


@dataclass(frozen=True)
class MaxApp:
    """
    The `[max_app]` table of `games.toml`: the app IDs the MAX account's ad units are registered to.
    """

    android_package: str
    ios_bundle_id: str
    ad_units: dict[str, dict[str, str]]
    """
    Platform (`android`, `ios`) to ad format (`interstitial`, `rewarded`) to ad unit ID.
    """


def load_games(path: Path = GAMES_FILE) -> dict[str, Game]:
    with path.open("rb") as file:
        tables = tomllib.load(file)["games"]
    games = {}
    for name, table in tables.items():
        run = table.pop("run", None)
        games[name] = Game(name=name, run=None if run is None else AndroidRun(**run), **table)
    return games


def game_of(case: Case) -> Game:
    """
    The game a case is built on (from its fork's URL).
    """
    for game in load_games().values():
        if game.fork == case.upstream.url:
            return game
    raise CheckoutError(f"{case.case_id}: no game in games.toml has the fork {case.upstream.url}")


def load_max_app(path: Path = GAMES_FILE) -> MaxApp:
    with path.open("rb") as file:
        return MaxApp(**tomllib.load(file)["max_app"])


@dataclass(frozen=True)
class AccountChanges:
    """
    How a case's MAX account differs from `max_account()`'s.
    """

    disabled_networks: tuple[str, ...] = ()
    """
    Integration Manager names, e.g. `UNITY_NETWORK`.
    """
    enabled_networks: tuple[str, ...] = ()
    """
    Networks the account enables besides the integrated ones (names from `max_account.NETWORKS`).
    """
    disabled_ad_units: tuple[str, ...] = ()


NO_CHANGES = AccountChanges()


@dataclass(frozen=True)
class Case:
    case_id: str
    upstream: Upstream
    description: str
    changes: list[Change] = field(default_factory=list)
    expected_findings: list[ExpectedFinding] | None = None
    """
    `None` for a base that is not scored (e.g. the game before the MAX integration).
    """
    acceptable_findings: list[ExpectedFinding] = field(default_factory=list)
    """
    Defensible but not required: neither a hit nor a false alarm (as in `EvalCase`).
    """
    tree_hash: str | None = None
    """
    `tree_hash()` of the checked-out case, so an accidental change to the case is caught.
    """
    account: AccountChanges = NO_CHANGES
    board_findings: list[ExpectedFinding] = field(default_factory=list)
    """
    Expected besides `expected_findings` when the auditor can ask about the MAX account (the
    board suite, and runs with the board).
    """
    board_acceptable: list[ExpectedFinding] = field(default_factory=list)
    board_only: bool = False
    """
    Only in the board suite: what is wrong shows only against the MAX account.
    """

    def scored(self, board: bool) -> ScoredCase:
        """
        The case as the grader scores it, with or without the MAX account.
        """
        expected = list(self.expected_findings or [])
        acceptable = list(self.acceptable_findings)
        if board:
            expected += self.board_findings
            acceptable += self.board_acceptable
        return ScoredCase(
            case_id=self.case_id, expected_findings=expected, acceptable_findings=acceptable
        )


class CheckoutError(Exception):
    pass


@contextmanager
def checkout_case(case: Case, out: Path | None = None) -> Iterator[Path]:
    """
    Yield a git worktree of the pinned commit with the case's changes applied. Without `out` it
    is a temporary directory, removed afterwards; with `out` it is kept for inspection (`git -C
    <out> diff` shows every change). A change that does not apply removes it either way.
    """
    temp = None
    if out is None:
        temp = Path(tempfile.mkdtemp(prefix=f"corvint-{case.case_id}-"))
        target = temp / case.upstream.cache_name.split("__")[-1]
    else:
        target = out.resolve()
        if target.exists() and any(target.iterdir()):
            raise CheckoutError(f"{target} exists and is not empty")
    # `ensure_upstream` prunes worktrees, which must not race another thread's `worktree add`
    with _WORKTREES:
        repo = ensure_upstream(case.upstream)
        _git(repo, "worktree", "add", "--detach", str(target), case.upstream.commit)
    keep = False
    try:
        for change in case.changes:
            apply_change(target, change)
        # So `git diff` also lists the files the case added
        _git(target, "add", "--intent-to-add", "--all")
        keep = out is not None
        yield target
    finally:
        if not keep:
            with _WORKTREES:
                _git(repo, "worktree", "remove", "--force", str(target))
            if temp is not None:
                shutil.rmtree(temp, ignore_errors=True)


def tree_hash(root: Path) -> str:
    """
    Git's tree hash of every file under `root` (paths, contents, executable bits), computed in a
    throwaway index so the worktree is left as it is.
    """
    with tempfile.TemporaryDirectory() as temp:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(temp) / "index")}
        for args in (["add", "--all"], ["write-tree"]):
            result = subprocess.run(
                ["git", *args], cwd=root, env=env, capture_output=True, text=True
            )
            if result.returncode != 0:
                raise CheckoutError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout.strip()


def is_cached(upstream: Upstream) -> bool:
    repo = CACHE_DIR / f"{upstream.cache_name}.git"
    return repo.is_dir() and _has_commit(repo, upstream.commit)


def ensure_upstream(upstream: Upstream) -> Path:
    """
    The cached bare repository for `upstream`, fetching the pinned commit if it is missing.
    """
    if not _COMMIT.fullmatch(upstream.commit):
        raise CheckoutError(f"{upstream.url}: commit must be a full SHA, got {upstream.commit}")
    repo = CACHE_DIR / f"{upstream.cache_name}.git"
    if not repo.is_dir():
        repo.parent.mkdir(parents=True, exist_ok=True)
        _git(repo.parent, "init", "--quiet", "--bare", repo.name)
    # Worktrees whose directory was deleted by hand
    _git(repo, "worktree", "prune")
    if not _has_commit(repo, upstream.commit):
        _git(repo, "fetch", "--quiet", "--depth", "1", upstream.url, upstream.commit)
    return repo


def _has_commit(repo: Path, commit: str) -> bool:
    result = subprocess.run(
        ["git", "cat-file", "-e", f"{commit}^{{commit}}"], cwd=repo, capture_output=True
    )
    return result.returncode == 0


def _git(cwd: Path, *args: str) -> None:
    result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if result.returncode != 0:
        raise CheckoutError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
