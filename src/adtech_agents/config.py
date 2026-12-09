"""
Configuration for the `adtech` CLI.
"""

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Config:
    # --- Credentials ---
    # Read when the instance is created, so create it after `.env` is loaded.
    OPENAI_API_KEY: str = field(
        default_factory=lambda: os.environ.get("OPENAI_API_KEY", ""), repr=False
    )
    # The publisher's MAX API key: the mock MAX API accepts only it, and AdMon's tools send it.
    # Never shown to a model.
    MAX_API_KEY: str = field(default_factory=lambda: os.environ.get("MAX_API_KEY", ""), repr=False)

    # --- Agent ---
    # Model turns per audit before the SDK raises `MaxTurnsExceeded`
    MAX_TURNS: int = 30

    # --- AdMon ---
    # Its own model, apart from the auditor's (`OPENAI_DEFAULT_MODEL`): the weakest by default.
    ADMON_MODEL: str = field(default_factory=lambda: os.environ.get("ADMON_MODEL", "gpt-5-nano"))
    ADMON_MAX_TURNS: int = 15
    # On the board AdMon keeps its read of the account plus its last few exchanges (a question,
    # the lookups it led to and the answer); older ones leave its context, not the board
    ADMON_KEPT_EXCHANGES: int = 3
    # When the auditor finishes with questions it never got the reply to: how long to wait for
    # those replies before the auditor gets one turn to revise its report with them
    BOARD_LATE_REPLY_WAIT_SECONDS: float = 120.0

    # --- Chat ---
    # Folder under src/adtech_agents/prompts/ with the chat agent's text (only "en" so far).
    CHAT_LOCALE: str = "en"

    # --- Project inspection ---
    # Max files supported per input project (excluding Pods/ and build output). Larger projects
    # raise `UnsupportedProjectError` instead of being audited on partial repository info.
    MAX_FILES: int = 20_000

    # --- Reference data ---
    # Fetched by our code at the start of each audit, never by the model.
    # Newest published AppLovinSDK version (CocoaPods trunk).
    SDK_VERSIONS_URL: str = "https://trunk.cocoapods.org/api/v1/pods/AppLovinSDK"
    # Newest published applovin-sdk version (Maven Central).
    ANDROID_SDK_VERSIONS_URL: str = (
        "https://repo1.maven.org/maven2/com/applovin/applovin-sdk/maven-metadata.xml"
    )
    # AppLovin's SKAdNetwork IDs (https://support.applovin.com/en/max/ios/overview/skadnetwork).
    SKADNETWORK_IDS_URL: str = "https://skadnetwork-ids.applovin.com/v1/skadnetworkids.json"
    # Check for newest iOS and Android mediation adapter versions (via AppLovin's Integration
    # Manager API)
    ADAPTER_VERSIONS_URL: str = (
        "https://unity.applovin.com/max/1.0/integration_manager_info?plugin_version=13.6.4"
    )
    HTTP_TIMEOUT_SECONDS: float = 20.0

    # --- Mock MAX API (`adtech max-api serve`) ---
    MAX_API_HOST: str = "127.0.0.1"
    MAX_API_PORT: int = 8765
    # Where AdMon's tools send requests
    MAX_API_URL: str = field(
        default_factory=lambda: os.environ.get("MAX_API_URL", "http://127.0.0.1:8765")
    )
    # Wait per request, so the delay shows in a demo; eval runs pass --latency-ms 0.
    MAX_API_LATENCY_SECONDS: float = 5.0

    # --- Project changes ---
    # Written to the app's Info.plist when installing the AdMob adapter without an AdMob app ID
    # (the Google Mobile Ads SDK crashes at launch without one). The publisher must replace it.
    ADMOB_APP_ID_PLACEHOLDER: str = "ca-app-pub-3555987499888888~8291888888"

    # --- Pull requests (GitHub App, see README) ---
    GITHUB_APP_ID: str = field(default_factory=lambda: os.environ.get("GITHUB_APP_ID", ""))
    # .pem downloaded from the app's settings page; keep it outside the repository.
    GITHUB_APP_PRIVATE_KEY_PATH: str = field(
        default_factory=lambda: os.environ.get("GITHUB_APP_PRIVATE_KEY_PATH", "")
    )
    GITHUB_API_URL: str = "https://api.github.com"
    # Base URL for clone, fetch and push (tests point it at local bare repositories).
    GITHUB_GIT_URL: str = "https://github.com"
    # Branch pushed for each pull request: prefix + UTC timestamp.
    PULL_REQUEST_BRANCH_PREFIX: str = "corvint/install-pods-"
    GIT_TIMEOUT_SECONDS: float = 300.0

    # --- Build check (before each pull request; skipped when Xcode or CocoaPods is missing) ---
    BUILD_DESTINATION: str = "generic/platform=iOS Simulator"
    # Per command (`pod install`, `xcodebuild`); a first build downloads and compiles every pod.
    BUILD_TIMEOUT_SECONDS: float = 1800.0

    # --- Evals ---
    # Relative to the working directory: run `adtech eval` from the repository root.
    EVAL_SUITE: Path = Path("tests/evals/cases.jsonl")
    # Saved reference data, so scores do not change when AppLovin publishes a release.
    EVAL_REFERENCE_DATA: Path = Path("tests/evals/reference_data.json")
    # One JSON file per run (git-ignored: reports quote fixture code).
    EVAL_RESULTS_DIR: Path = Path("eval-results")

    # --- Control panel (`adtech panel`, run from the repository root) ---
    PANEL_HOST: str = "127.0.0.1"
    PANEL_PORT: int = 8780
    # The built page (`cd panel && npm run build`)
    PANEL_DIST: Path = Path("panel/dist")
    # One folder per run started from the panel (git-ignored)
    PANEL_RUNS_DIR: Path = Path("runs")
    # Harbor's job folders, listed next to the panel's runs
    HARBOR_JOBS_DIR: Path = Path("jobs")
    # Setup steps of a run (case checkout, account file, mock MAX API start-up)
    PANEL_SETUP_TIMEOUT_SECONDS: float = 120.0
    # Exporting a suite as Harbor tasks (the real-world suite checks out every case)
    PANEL_EXPORT_TIMEOUT_SECONDS: float = 1800.0
    # Building a case and running it on the emulator until its ad shows
    PANEL_APP_TIMEOUT_SECONDS: float = 1800.0

    # --- Parallelism ---
    THREAD_POOL_SIZE: int = 8

    # --- Logging ---
    LOG_LEVEL: int = logging.INFO
    LOG_FORMAT: str = "[adtech] %(asctime)s %(levelname)s %(message)s"
    # Log every model request/response and tool call arguments/results (openai-agents DEBUG logs).
    # Off by default: the data contains customer code.
    LOG_AGENT_DATA: bool = False
