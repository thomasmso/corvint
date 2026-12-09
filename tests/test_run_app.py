from __future__ import annotations

from pathlib import Path

from tests.real_world.cases import find_case
from tests.real_world.run_app import ad_on_screen, redactor, runnable

ACTIVITIES = """
ACTIVITY MANAGER ACTIVITIES (dumpsys activity activities)
  Task display areas in top down Z order:
    topResumedActivity=ActivityRecord{a1 u0 {front}/{activity} t12}
    ResumedActivity: ActivityRecord{a1 u0 {front}/{activity} t12}
  * Hist  #0: ActivityRecord{b2 u0 com.revolverolver.fliptrickster/{launcher} t12}
"""
LAUNCHER = "com.shatteredpixel.shatteredpixeldungeon.android.AndroidLauncher"
AD = "com.applovin.adview.AppLovinFullscreenActivity"


def _activities(front: str) -> str:
    return (
        ACTIVITIES.replace("{front}", "com.revolverolver.fliptrickster")
        .replace("{activity}", front)
        .replace("{launcher}", LAUNCHER)
    )


def test_the_ad_is_on_screen_only_when_applovin_s_activity_is_in_front() -> None:
    assert ad_on_screen(_activities(AD))
    assert not ad_on_screen(_activities(LAUNCHER))
    # An AppLovin activity further down the stack is not on screen
    assert not ad_on_screen(_activities(LAUNCHER) + f"  * Hist  #1: ActivityRecord{{c3 {AD}}}\n")


def test_the_sdk_key_is_redacted(tmp_path: Path) -> None:
    properties = tmp_path / "gradle.properties"
    properties.write_text("# keys\napplovinSdkKey = abc123SECRET\napplovinPackageName=com.x\n")
    redact = redactor(properties)
    assert redact("init with abc123SECRET for com.x") == "init with <sdk key> for com.x"
    assert redactor(tmp_path / "missing")("abc123SECRET") == "abc123SECRET"


def test_only_android_games_with_a_run_table_are_runnable() -> None:
    assert runnable(find_case("spd_android_max_clean"))
    assert not runnable(find_case("mindustry_ios_max_clean"))
