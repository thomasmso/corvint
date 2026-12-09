"""
Build a real-world case, run it on the Android emulator and wait for its interstitial:

    uv run python -m tests.real_world run-app <case_id> --out <dir> [--fix <report.json>]

It checks the case out (with `--fix`, the integration agent then fixes the report's findings in
the checkout, writing `<dir>/fix.diff` and `<dir>/fix.json`), builds it with the game's `build`
command (the SDK key and package name come from ~/.gradle/gradle.properties, as for any build of
the forks), starts the emulator if no
device is connected, installs and starts the app, and waits until AppLovin's full-screen ad
activity is in front. The emulator runs with its window, and stays up afterwards: the first
launch shows AppLovin's privacy prompt, which someone taps through there.

Each step is printed as a line starting with `== `, then its output. The SDK key is redacted from
everything printed. A screenshot of the device at the end goes to `<dir>/screen.png`. Exit status:
0 once the interstitial is on screen, 3 if it was not within `--timeout`, 1 on an error.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from tests.real_world.gh_game_source_utils import Case, checkout_case, game_of, load_max_app

SHOWN, NOT_SHOWN, FAILED = 0, 3, 1
STEP = "== "
AD_ACTIVITY = "com.applovin."
BOOT_TIMEOUT_SECONDS = 300
GRADLE_PROPERTIES = Path.home() / ".gradle/gradle.properties"
DEFAULT_JAVA_HOME = Path("/Applications/Android Studio.app/Contents/jbr/Contents/Home")
# The ad SDK's log tag
LOG_TAG = "AppLovinSdk"
_RESUMED = re.compile(r"(?:topResumedActivity|mResumedActivity|ResumedActivity)[=:].*")


class AppRunError(Exception):
    pass


def runnable(case: Case) -> bool:
    """
    Whether `run_app` can run the case: its game says how to start it on Android.
    """
    return game_of(case).run is not None


def run_app(
    case: Case,
    out: Path,
    timeout: float = 180.0,
    avd: str | None = None,
    fix: Callable[[Path], None] | None = None,
) -> bool:
    """
    True once the case's interstitial is on screen, False if it was not within `timeout` seconds.
    `fix`, when given, edits the checkout before it is built (`--fix`: the integration agent).
    """
    game = game_of(case)
    if game.run is None:
        raise AppRunError(f"{game.name} has no `run` table in games.toml, so it cannot be run here")
    out.mkdir(parents=True, exist_ok=True)
    sdk = android_sdk()
    adb = str(sdk / "platform-tools/adb")
    env = build_env(sdk)
    redact = redactor()
    package = load_max_app().android_package

    step("Checking out the case")
    with checkout_case(case) as app:
        if fix is not None:
            step("Fixing the findings (integration agent)")
            fix(app)
        step(f"Building ({game.build})")
        stream([*shlex.split(game.build), "--console=plain"], app, env, redact)
        apk = app / game.run.apk
        if not apk.is_file():
            raise AppRunError(f"The build did not write {game.run.apk}")
        step("Waiting for the emulator")
        ensure_device(sdk, adb, out, avd)
        step(f"Installing {package}")
        stream([adb, "install", "-r", str(apk)], app, env, redact)

    step("Starting the app")
    _adb(adb, "shell", "am", "force-stop", package)
    _adb(adb, "logcat", "-c")
    _adb(adb, "shell", "am", "start", "-n", f"{package}/{game.run.activity}")
    step("Waiting for the interstitial (tap through AppLovin's privacy prompt in the emulator)")
    printed = 0
    deadline = time.monotonic() + timeout
    shown = False
    while time.monotonic() < deadline:
        lines = _adb(adb, "logcat", "-d", "-v", "time", "-s", f"{LOG_TAG}:I").splitlines()
        for line in lines[printed:]:
            if line.strip() and not line.startswith("-"):
                print(redact(line), flush=True)
        printed = max(printed, len(lines))
        if ad_on_screen(_adb(adb, "shell", "dumpsys", "activity", "activities")):
            shown = True
            # Let the ad render before the screenshot
            time.sleep(2)
            break
        time.sleep(1)
    screenshot(adb, out / "screen.png")
    print(
        "The interstitial is on screen."
        if shown
        else f"No interstitial on screen within {timeout:.0f} s.",
        flush=True,
    )
    return shown


def ad_on_screen(activities: str) -> bool:
    """
    Whether `dumpsys activity activities` has an AppLovin activity in front.
    """
    return any(AD_ACTIVITY in match for match in _RESUMED.findall(activities))


def redactor(properties: Path = GRADLE_PROPERTIES) -> Callable[[str], str]:
    """
    Replaces the SDK key from `properties` (`applovinSdkKey=`) with `<sdk key>`.
    """
    try:
        text = properties.read_text()
    except OSError:
        return lambda line: line
    keys = [
        value.strip()
        for name, _, value in (line.partition("=") for line in text.splitlines())
        if name.strip() == "applovinSdkKey" and value.strip()
    ]

    def redact(line: str) -> str:
        for key in keys:
            line = line.replace(key, "<sdk key>")
        return line

    return redact


def android_sdk() -> Path:
    sdk = Path(
        os.environ.get("ANDROID_HOME")
        or os.environ.get("ANDROID_SDK_ROOT")
        or Path.home() / "Library/Android/sdk"
    )
    if not (sdk / "platform-tools/adb").is_file():
        raise AppRunError(f"No Android SDK at {sdk} (set ANDROID_HOME)")
    return sdk


def build_env(sdk: Path) -> dict[str, str]:
    env = {**os.environ, "ANDROID_HOME": str(sdk)}
    if "JAVA_HOME" not in env and DEFAULT_JAVA_HOME.is_dir():
        env["JAVA_HOME"] = str(DEFAULT_JAVA_HOME)
    return env


def ensure_device(sdk: Path, adb: str, out: Path, avd: str | None) -> None:
    """
    Start the emulator (in its own session, so it outlives this command) unless a device is
    connected, then wait for it to finish booting.
    """
    if not _devices(adb):
        emulator = str(sdk / "emulator/emulator")
        avds = _run([emulator, "-list-avds"]).split()
        name = avd or os.environ.get("CORVINT_AVD") or (avds[0] if avds else None)
        if name is None or name not in avds:
            raise AppRunError(f"No Android virtual device {name or ''} (have: {', '.join(avds)})")
        print(f"Starting the emulator {name}", flush=True)
        with (out / "emulator.log").open("ab") as log:
            subprocess.Popen(
                [emulator, "-avd", name, "-no-snapshot-save"],
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
    deadline = time.monotonic() + BOOT_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if _devices(adb) and _adb(adb, "shell", "getprop", "sys.boot_completed").strip() == "1":
            return
        time.sleep(2)
    raise AppRunError(f"The emulator did not boot within {BOOT_TIMEOUT_SECONDS} s")


def screenshot(adb: str, path: Path) -> None:
    result = subprocess.run([adb, "exec-out", "screencap", "-p"], capture_output=True)
    if result.returncode == 0 and result.stdout:
        path.write_bytes(result.stdout)


def step(name: str) -> None:
    print(f"{STEP}{name}", flush=True)


def stream(
    command: list[str], cwd: Path, env: dict[str, str], redact: Callable[[str], str]
) -> None:
    """
    Run `command`, printing its output (redacted) as it comes; raise if it fails.
    """
    process = subprocess.Popen(
        command,
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="replace",
    )
    assert process.stdout is not None
    for line in process.stdout:
        print(redact(line.rstrip("\n")), flush=True)
    if process.wait() != 0:
        raise AppRunError(f"{shlex.join(command[:3])} exited with {process.returncode}")


def _devices(adb: str) -> list[str]:
    lines = _run([adb, "devices"]).splitlines()[1:]
    return [line.split()[0] for line in lines if line.strip().endswith("device")]


def _adb(adb: str, *args: str) -> str:
    return _run([adb, *args])


def _run(command: list[str]) -> str:
    result = subprocess.run(command, capture_output=True, text=True, errors="replace")
    if result.returncode != 0:
        raise AppRunError(f"{shlex.join(command[:4])} failed: {result.stderr.strip()[:300]}")
    return result.stdout
