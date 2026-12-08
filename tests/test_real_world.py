from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

from tests.changes import ChangeFailed, Edit, WriteFile, apply_change
from tests.real_world import gh_game_source_utils as utils
from tests.real_world.cases import CASES
from tests.real_world.gh_game_source_utils import (
    Case,
    CheckoutError,
    Upstream,
    checkout_case,
    is_cached,
    load_games,
    load_max_app,
    tree_hash,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


@pytest.fixture
def upstream(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Upstream:
    """
    A local "upstream" app with two commits; the cases pin the first one.
    """
    monkeypatch.setattr(utils, "CACHE_DIR", tmp_path / "cache")
    origin = tmp_path / "acme" / "puzzle"
    origin.mkdir(parents=True)
    _git(origin, "init", "--quiet", "-b", "main")
    _git(origin, "config", "user.email", "test@example.com")
    _git(origin, "config", "user.name", "Test")
    # GitHub allows fetching a commit by SHA; a local repository has to be told to
    _git(origin, "config", "uploadpack.allowAnySHA1InWant", "true")
    (origin / "build.gradle").write_text('dependencies {\n    implementation "gdx"\n}\n')
    _git(origin, "add", ".")
    _git(origin, "commit", "--quiet", "-m", "v1")
    pinned = _git(origin, "rev-parse", "HEAD").strip()
    (origin / "build.gradle").write_text("changed after the pin\n")
    _git(origin, "commit", "--quiet", "-am", "v2")
    return Upstream(url=str(origin), commit=pinned)


ADD_SDK = Edit(
    "build.gradle",
    '    implementation "gdx"\n',
    '    implementation "gdx"\n    implementation "com.applovin:applovin-sdk:13.7.0"\n',
)
ADS = WriteFile("android/Ads.java", "class Ads {}\n")


def test_case_is_built_at_the_pinned_commit_and_removed(upstream: Upstream) -> None:
    case = Case("puzzle_sdk", upstream, "adds the SDK", [ADD_SDK, ADS])
    with checkout_case(case) as root:
        assert "applovin-sdk:13.7.0" in (root / "build.gradle").read_text()
        assert (root / "android" / "Ads.java").is_file()
    assert not root.exists()


def test_kept_case_shows_every_change_in_git_diff(upstream: Upstream, tmp_path: Path) -> None:
    out = tmp_path / "inspect"
    with checkout_case(Case("puzzle_sdk", upstream, "adds the SDK", [ADD_SDK, ADS]), out):
        pass
    diff = _git(out, "diff")
    assert '+    implementation "com.applovin:applovin-sdk:13.7.0"' in diff
    assert "+class Ads {}" in diff
    with (
        pytest.raises(CheckoutError, match="not empty"),
        checkout_case(Case("again", upstream, "", []), out),
    ):
        pass


def test_a_change_that_does_not_fit_removes_the_case(upstream: Upstream, tmp_path: Path) -> None:
    out = tmp_path / "inspect"
    stale = Edit("build.gradle", "implementation 'gdx'", "")
    with (
        pytest.raises(ChangeFailed, match="expected one"),
        checkout_case(Case("stale", upstream, "", [stale]), out),
    ):
        pass
    assert not out.exists()


def test_the_upstream_is_fetched_once(upstream: Upstream) -> None:
    case = Case("base", upstream, "", [])
    with checkout_case(case):
        pass
    repo = utils.CACHE_DIR / f"{upstream.cache_name}.git"
    assert upstream.cache_name == "acme__puzzle"
    fetched = (repo / "shallow").read_text()
    with checkout_case(case):
        pass
    assert (repo / "shallow").read_text() == fetched


def test_commits_must_be_full_shas(upstream: Upstream) -> None:
    short = Upstream(url=upstream.url, commit=upstream.commit[:7])
    with pytest.raises(CheckoutError, match="full SHA"), checkout_case(Case("x", short, "")):
        pass


def test_edit_anchor_must_occur_exactly_once(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("load()\nload()\n")
    with pytest.raises(ChangeFailed, match="found 2"):
        apply_change(tmp_path, Edit("a.txt", "load()\n"))


def test_same_case_gives_the_same_tree_every_time(upstream: Upstream) -> None:
    case = Case("puzzle_sdk", upstream, "adds the SDK", [ADD_SDK, ADS])
    hashes = []
    for _ in range(2):
        with checkout_case(case) as root:
            hashes.append(tree_hash(root))
            assert _git(root, "status", "--short").count("\n") == 2
    with checkout_case(Case("base", upstream, "")) as root:
        base = tree_hash(root)
    assert hashes[0] == hashes[1] != base
    assert base == _git(Path(upstream.url), "rev-parse", f"{upstream.commit}^{{tree}}").strip()


def test_registered_cases_are_pinned() -> None:
    ids = [case.case_id for case in CASES]
    assert len(ids) == len(set(ids))
    for case in CASES:
        assert case.upstream.url.startswith("https://github.com/")
        assert len(case.upstream.commit) == 40
        assert case.tree_hash is not None, f"{case.case_id}: record its tree hash"


def test_submodules_match_games_toml() -> None:
    games = load_games()
    entries = _git(REPO_ROOT, "config", "--file", ".gitmodules", "--get-regexp", r"\.(path|url)$")
    submodules: dict[str, dict[str, str]] = {}
    for line in entries.splitlines():
        key, value = line.split(" ", 1)
        name, attribute = key.removeprefix("submodule.").rsplit(".", 1)
        submodules.setdefault(name, {})[attribute] = value
    assert sorted(s["path"] for s in submodules.values()) == sorted(
        game.submodule for game in games.values()
    )
    urls = {s["path"]: s["url"] for s in submodules.values()}
    for game in games.values():
        assert urls[game.submodule] == game.fork, f"{game.name}: .gitmodules url"
        # The commit recorded in this repository's index, whether or not the submodule is cloned
        mode, commit = _git(REPO_ROOT, "ls-files", "--stage", game.submodule).split()[:2]
        assert mode == "160000", f"{game.submodule} is not a submodule"
        assert commit == game.pinned_commit, f"{game.name}: submodule is not at games.toml's commit"


def test_games_toml_commits_are_full_shas() -> None:
    for game in load_games().values():
        for commit in (game.base_commit, game.integration_commit):
            assert commit is None or len(commit) == 40, f"{game.name}: {commit}"
        assert (game.integration_branch is None) == (game.integration_commit is None)
        assert game.fork.startswith("https://github.com/")
        assert game.upstream.startswith("https://github.com/")
    max_app = load_max_app()
    assert max_app.android_package.count(".") >= 2
    assert max_app.ios_bundle_id.count(".") >= 2
    assert sorted(max_app.ad_units) == ["android", "ios"]
    for platform, units in max_app.ad_units.items():
        for ad_format, ad_unit_id in units.items():
            assert re.fullmatch(r"[0-9a-f]{16}", ad_unit_id), f"{platform} {ad_format}"


@pytest.mark.parametrize("case", CASES, ids=lambda case: case.case_id)
def test_registered_case_matches_its_tree_hash(case: Case) -> None:
    if not is_cached(case.upstream):
        pytest.skip(f"{case.upstream.url} is not cached; `python -m tests.real_world verify`")
    with checkout_case(case) as root:
        assert tree_hash(root) == case.tree_hash
