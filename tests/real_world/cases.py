"""
Fixture data: the real-world cases. The games and their commits come from `games.toml`, and
each case records the tree hash of its checkout (`python -m tests.real_world verify` prints
them).

The Shattered Pixel Dungeon cases are edits on top of its clean MAX integration: the iOS
development set (`tests/evals/cases.jsonl`) ported to Android where the rule exists on Android,
plus Android-only defects. Anchors are tab-indented Java, matching the fork's style. The Mindustry
(iOS) cases are in `mindustry_cases`.
"""

from __future__ import annotations

import base64
import hashlib

from adtech_agents.rules import RuleId
from adtech_agents.scoring import ExpectedFinding
from tests.changes import Change, Edit, WriteFile
from tests.real_world.gh_game_source_utils import (
    NO_CHANGES,
    AccountChanges,
    Case,
    load_games,
    load_max_app,
)
from tests.real_world.max_account import ADMOB_APP_IDS
from tests.real_world.mindustry_cases import MINDUSTRY_CASES

GAMES = load_games()
SHATTERED_PIXEL_DUNGEON = GAMES["shattered-pixel-dungeon"]

_JAVA = "android/src/main/java/com/shatteredpixel/shatteredpixeldungeon/android"
ADS = f"{_JAVA}/AndroidAds.java"
LAUNCHER = f"{_JAVA}/AndroidLauncher.java"
CORE_ADS = "core/src/main/java/com/shatteredpixel/shatteredpixeldungeon/services/ads/Ads.java"
APP_GRADLE = "android/build.gradle"
ROOT_GRADLE = "build.gradle"
MANIFEST = "android/src/main/AndroidManifest.xml"

# The SDK key comes from a Gradle property the auditor cannot read; MAX-SDK-KEY-MISSING says to
# report that for manual review, so it is defensible in every case.
KEY_FROM_BUILD_PROPERTY = ExpectedFinding(rule_id="MAX-SDK-KEY-MISSING", files=[ADS, APP_GRADLE])
# With the board: the fork's manifest has Google's sample AdMob app ID, not the account's
SAMPLE_ADMOB_APP_ID = ExpectedFinding(rule_id="MAX-ADMOB-APP-ID-MISMATCH", files=[MANIFEST])
SAMPLE_ADMOB_APP_ID_VALUE = "ca-app-pub-3940256099942544~3347511713"
MAX_APP = load_max_app()
INTERSTITIAL = MAX_APP.ad_units["android"]["interstitial"]


def _expect(rule_id: RuleId, files: list[str], subject: str | None = None) -> ExpectedFinding:
    return ExpectedFinding(rule_id=rule_id, subject=subject, files=files)


def _spd(
    case_id: str,
    description: str,
    changes: list[Change],
    expected: list[ExpectedFinding],
    acceptable: list[ExpectedFinding] | None = None,
    *,
    board: list[ExpectedFinding] | None = None,
    board_acceptable: list[ExpectedFinding] | None = None,
    account: AccountChanges = NO_CHANGES,
    board_only: bool = False,
) -> Case:
    """
    `board` is what the MAX account adds to `expected` (by default the sample AdMob app ID).
    """
    return Case(
        case_id=f"spd_android_max_{case_id}",
        upstream=SHATTERED_PIXEL_DUNGEON.integration,
        description=description,
        changes=changes,
        expected_findings=expected,
        acceptable_findings=[KEY_FROM_BUILD_PROPERTY, *(acceptable or [])],
        tree_hash=SPD_TREE_HASHES.get(case_id),
        account=account,
        board_findings=[SAMPLE_ADMOB_APP_ID] if board is None else board,
        board_acceptable=board_acceptable or [],
        board_only=board_only,
    )


# Printed by `python -m tests.real_world verify`
SPD_TREE_HASHES = {
    "clean": "045fbc92f05ea2ac7c8573241578e2a36fd5bafb",
    "sdk_outdated": "bcf9d0e7d888af2cfe6ae104936e8b3a850e8ed1",
    "mediation_provider_missing": "9fe5370ae9b71893f9804b753e3bb73e2cb7d86a",
    "sdk_key_missing": "0dd53adcdc790ecfacbf5c0e83b5f294babdcc43",
    "init_not_at_launch": "7a09f5e0d84bdb02f94d35057065acb704564ada",
    "no_ad_format": "739e2169bd7a5e80c52e8db1cf4523fd4cefec0a",
    "ad_load_missing": "0262bcbeb09804ba4bd8abd96971226da5a089a9",
    "ad_delegate_missing": "8a5ec257dd6ca35f50b1152686c2c94a23c0437e",
    "ad_reload_missing_on_hide": "6066ad6b6fd95ddbc067b588fb20ade790753c9c",
    "ad_reload_missing_on_display_fail": "8f2e37f447919c567720f3f173e1a5747bd879c2",
    "ad_reload_missing_on_load_fail": "59957c372ae56ed109ab813d77dc5f03582da739",
    "load_before_init": "b7f4ef8c8796ae17830e1cf915f8627296d84570",
    "network_missing": "c0b10fd35156066035d10a17166827e4ea75d927",
    "network_missing_admob": "2a596bf17819dde08b9e77d2f5f1d13d53a11bfa",
    "cmp_missing": "6fef93e18c7836e246c7bcfc08ac6847a65d4f6a",
    "clean_ump_consent": "aaa315c47417bc447c238c1136845d02d19b21b1",
    "decoy_commented_load": "329546023d2417138a8e5d01d1ea64135f8c6960",
    "decoy_dead_reload": "e4519057737276cef2e3e9592f05a9bbd15e6200",
    "decoy_sample_code": "d189a6f6dd725a922d2f3f252f44cd5853aaf64d",
    "multi_gradle_and_privacy": "1d94d1db4f37fccea734ba2cd96c0578ff568cc6",
    "multi_init_config": "342cecefd47bf4a6705322b3dd7e3ee3f2bcdbdc",
    "multi_ad_lifecycle": "b9b09f4c13d20a18819921d0382a56a9ec00be72",
    "admob_app_id_missing": "119abda79c680e1dcad8209418d13e14dd5873d4",
    "ad_show_missing": "379d5ce9fdd34b56f63ec2d6cd35afe43726bf2c",
    "stale_activity": "5b16ef4ffdeb3c3654506e041580edea6e5eecd6",
    "duplicate_ad_unit": "fad91f67462a02d53d31fe8b8523d2cad106e921",
    "board_clean": "a78d1b55c207674222c7567e2892f6239f788108",
    "account_network_not_enabled": "045fbc92f05ea2ac7c8573241578e2a36fd5bafb",
    "account_network_not_integrated": "045fbc92f05ea2ac7c8573241578e2a36fd5bafb",
    "ad_unit_hardcoded": "b946a2b31cb103f0529b132cc07ef861f1fd9b93",
    "ad_unit_wrong_format": "e23896869e53f72569671d28038f50ffd73e733d",
    "ad_unit_wrong_platform": "dd8b407d1a511d4476aba3f3f2900cc22f118fec",
    "ad_unit_disabled": "b946a2b31cb103f0529b132cc07ef861f1fd9b93",
    "ad_unit_unknown": "a5a8a55dc060e60fb4500a48467d1564a9b20a8c",
    "multi_board": "b0372dda7956c07a0bcb5c9f255350822209ce15",
    "multi_fixable": "3324b4f93481532de9ee9dc613fc26d264be8cd0",
}


# --- Reusable edits ---

ACCOUNT_ADMOB_APP_ID = [
    Edit(
        MANIFEST,
        "<!-- Required by the Google AdMob adapter; this is Google's sample app ID -->",
        "<!-- Required by the Google AdMob adapter -->",
    ),
    Edit(MANIFEST, SAMPLE_ADMOB_APP_ID_VALUE, ADMOB_APP_IDS["android"]),
]
UNKNOWN_AD_UNIT = "0f1e2d3c4b5a6978"


def _release_ad_unit(unit_id: str) -> Edit:
    """
    The release build's interstitial ad unit ID written in build.gradle, not read from a property.
    """
    return Edit(
        APP_GRADLE,
        "maxProperty('applovinInterstitialAdUnitId', 'YOUR_INTERSTITIAL_AD_UNIT_ID')",
        f"'\"{unit_id}\"'",
    )


def _ad_unit_mismatch(unit_id: str) -> ExpectedFinding:
    return _expect("MAX-AD-UNIT-MISMATCH", [APP_GRADLE, ADS], unit_id)


SDK_OUTDATED = Edit(ROOT_GRADLE, "applovinSdkVersion = '13.7.1'", "applovinSdkVersion = '13.6.4'")
NO_MEDIATION_PROVIDER = Edit(ADS, "\t\t\t\t.setMediationProvider(AppLovinMediationProvider.MAX)\n")
EMPTY_SDK_KEY = Edit(ADS, ".builder(BuildConfig.APPLOVIN_SDK_KEY)", '.builder("")')
# Shaped like an SDK key (86 URL-safe characters) but made up: neither the real one nor the mock's
_WRONG_KEY = base64.urlsafe_b64encode(hashlib.sha512(b"corvint wrong SDK key").digest())[:86]
WRONG_SDK_KEY = Edit(
    ADS, ".builder(BuildConfig.APPLOVIN_SDK_KEY)", f'.builder("{_WRONG_KEY.decode()}")'
)
NO_UNITY_ADAPTER = Edit(
    APP_GRADLE,
    '    implementation "com.applovin.mediation:unityads-adapter:$applovinUnityAdsAdapterVersion"\n',
)
NO_GOOGLE_ADAPTER = Edit(
    APP_GRADLE,
    '    implementation "com.applovin.mediation:google-adapter:$applovinGoogleAdapterVersion"\n',
)
NO_CONSENT_FLOW = Edit(
    ADS,
    "\t\t//the consent flow has to be configured before the SDK is initialized\n"
    "\t\tAppLovinTermsAndPrivacyPolicyFlowSettings consent = "
    "sdk.getSettings().getTermsAndPrivacyPolicyFlowSettings();\n"
    "\t\tconsent.setEnabled(true);\n"
    "\t\tconsent.setPrivacyPolicyUri(Uri.parse(BuildConfig.PRIVACY_POLICY_URL));\n"
    "\t\tif (BuildConfig.DEBUG && debugGdpr) {\n"
    "\t\t\tconsent.setDebugUserGeography("
    "AppLovinSdkConfiguration.ConsentFlowUserGeography.GDPR);\n"
    "\t\t}\n\n",
)
FIRST_LOAD = (
    "\t\t\tinterstitial = new MaxInterstitialAd(BuildConfig.APPLOVIN_INTERSTITIAL_AD_UNIT_ID);\n"
    "\t\t\tinterstitial.setListener(this);\n"
    "\t\t\tinterstitial.loadAd();\n"
)
FIRST_LOAD_MISSING = Edit(
    ADS, FIRST_LOAD, FIRST_LOAD.removesuffix("\t\t\tinterstitial.loadAd();\n")
)
NO_RELOAD_ON_HIDE = Edit(
    ADS,
    "public void onAdHidden(MaxAd maxAd) {\n\t\tready = false;\n\t\tinterstitial.loadAd();\n",
    "public void onAdHidden(MaxAd maxAd) {\n\t\tready = false;\n",
)
NO_RELOAD_ON_DISPLAY_FAIL = Edit(
    ADS,
    "public void onAdDisplayFailed(MaxAd maxAd, MaxError error) {\n"
    "\t\tready = false;\n\t\tinterstitial.loadAd();\n",
    "public void onAdDisplayFailed(MaxAd maxAd, MaxError error) {\n\t\tready = false;\n",
)
NO_RETRY_ON_LOAD_FAIL = Edit(
    ADS,
    "\t\t//retry with exponential backoff, up to 64 seconds\n"
    "\t\tretryAttempt = Math.min(retryAttempt + 1, MAX_RETRY_EXPONENT);\n"
    "\t\tlong delayMs = TimeUnit.SECONDS.toMillis(1L << retryAttempt);\n"
    "\t\thandler.postDelayed(() -> interstitial.loadAd(), delayMs);\n",
)
# Creates and loads the interstitial before initialize instead of in its callback
LOAD_BEFORE_INIT = [
    Edit(ADS, FIRST_LOAD),
    Edit(
        ADS,
        "\t\tsdk.initialize(config.build(), sdkConfig -> {\n",
        FIRST_LOAD.replace("\t\t\t", "\t\t")
        + "\n\t\tsdk.initialize(config.build(), sdkConfig -> {\n",
    ),
]

# AndroidAds with the SDK set up but no ad objects at all
NO_AD_FORMAT_ADS = """\
/*
 * Pixel Dungeon
 * Copyright (C) 2012-2015 Oleg Dolya
 *
 * Shattered Pixel Dungeon
 * Copyright (C) 2014-2026 Evan Debenham
 *
 * This program is free software: you can redistribute it and/or modify
 * it under the terms of the GNU General Public License as published by
 * the Free Software Foundation, either version 3 of the License, or
 * (at your option) any later version.
 *
 * This program is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
 * GNU General Public License for more details.
 *
 * You should have received a copy of the GNU General Public License
 * along with this program.  If not, see <http://www.gnu.org/licenses/>
 */

package com.shatteredpixel.shatteredpixeldungeon.android;

import android.content.Context;
import android.net.Uri;

import com.applovin.sdk.AppLovinMediationProvider;
import com.applovin.sdk.AppLovinSdk;
import com.applovin.sdk.AppLovinSdkConfiguration;
import com.applovin.sdk.AppLovinSdkInitializationConfiguration;
import com.applovin.sdk.AppLovinTermsAndPrivacyPolicyFlowSettings;
import com.shatteredpixel.shatteredpixeldungeon.services.ads.AdsService;

//AppLovin MAX; Ads in core decides when ads are shown
public class AndroidAds extends AdsService {

\t//the application context, not the launcher, since Ads.service outlives a recreated launcher
\tprivate final Context context;

\tpublic AndroidAds(Context context) {
\t\tthis.context = context.getApplicationContext();
\t}

\t//debugGdpr: debug builds only, to see the consent flow outside the EU
\tpublic void start(boolean debugGdpr, boolean showDebugger) {
\t\tAppLovinSdk sdk = AppLovinSdk.getInstance(context);

\t\t//the consent flow has to be configured before the SDK is initialized
\t\tAppLovinTermsAndPrivacyPolicyFlowSettings consent = sdk.getSettings().getTermsAndPrivacyPolicyFlowSettings();
\t\tconsent.setEnabled(true);
\t\tconsent.setPrivacyPolicyUri(Uri.parse(BuildConfig.PRIVACY_POLICY_URL));
\t\tif (BuildConfig.DEBUG && debugGdpr) {
\t\t\tconsent.setDebugUserGeography(AppLovinSdkConfiguration.ConsentFlowUserGeography.GDPR);
\t\t}

\t\tAppLovinSdkInitializationConfiguration config = AppLovinSdkInitializationConfiguration
\t\t\t\t.builder(BuildConfig.APPLOVIN_SDK_KEY)
\t\t\t\t.setMediationProvider(AppLovinMediationProvider.MAX)
\t\t\t\t.build();

\t\tsdk.initialize(config, sdkConfig -> {
\t\t\tif (BuildConfig.DEBUG && showDebugger) {
\t\t\t\tsdk.showMediationDebugger();
\t\t\t}
\t\t});
\t}

\t@Override
\tpublic boolean isReady() {
\t\treturn false;
\t}

\t@Override
\tpublic void show(Placement placement) {
\t}
}
"""

# Google UMP instead of AppLovin's consent flow: asks first, then initializes MAX
UMP_CONSENT = [
    NO_CONSENT_FLOW,
    Edit(
        ADS,
        "import com.shatteredpixel.shatteredpixeldungeon.services.ads.Ads;\n",
        "import com.google.android.ump.ConsentInformation;\n"
        "import com.google.android.ump.ConsentRequestParameters;\n"
        "import com.google.android.ump.UserMessagingPlatform;\n"
        "import com.shatteredpixel.shatteredpixeldungeon.services.ads.Ads;\n",
    ),
    Edit(
        ADS,
        "\t\tsdk.initialize(config.build(), sdkConfig -> {\n",
        "\t\t//Google UMP asks for consent before the SDK is initialized\n"
        "\t\tActivity launcher = AndroidLauncher.instance;\n"
        "\t\tConsentInformation consentInformation = "
        "UserMessagingPlatform.getConsentInformation(context);\n"
        "\t\tconsentInformation.requestConsentInfoUpdate(launcher, "
        "new ConsentRequestParameters.Builder().build(),\n"
        "\t\t\t\t() -> UserMessagingPlatform.loadAndShowConsentFormIfRequired(launcher,\n"
        "\t\t\t\t\t\tformError -> initialize(sdk, config, showDebugger)),\n"
        "\t\t\t\trequestError -> initialize(sdk, config, showDebugger));\n"
        "\t}\n\n"
        "\tprivate void initialize(AppLovinSdk sdk, "
        "AppLovinSdkInitializationConfiguration.Builder config, boolean showDebugger) {\n"
        "\t\tsdk.initialize(config.build(), sdkConfig -> {\n",
    ),
]

DEAD_RELOAD_HELPER = Edit(
    ADS,
    "\tprivate static String placementName(Placement placement) {\n",
    "\t//reload once the player has closed the ad\n"
    "\tprivate void reloadAfterHidden() {\n"
    "\t\tready = false;\n"
    "\t\tinterstitial.loadAd();\n"
    "\t}\n\n"
    "\tprivate static String placementName(Placement placement) {\n",
)

# A second interstitial on the same ad unit for the floors, loaded alongside the first: MAX drops
# a load for an ad unit while another load of it is in progress
DUPLICATE_AD_UNIT = [
    Edit(
        ADS,
        "\tprivate MaxInterstitialAd interstitial;\n",
        "\tprivate MaxInterstitialAd interstitial;\n\tprivate MaxInterstitialAd floorsInterstitial;\n",
    ),
    Edit(
        ADS,
        FIRST_LOAD,
        FIRST_LOAD
        + "\t\t\t//a second interstitial for the floors, so one is ready right after the launch ad\n"
        "\t\t\tfloorsInterstitial = new MaxInterstitialAd(BuildConfig.APPLOVIN_INTERSTITIAL_AD_UNIT_ID);\n"
        "\t\t\tfloorsInterstitial.setListener(this);\n"
        "\t\t\tfloorsInterstitial.loadAd();\n",
    ),
    Edit(
        ADS,
        "\t\tif (interstitial == null || !interstitial.isReady()) return;\n",
        "\t\tMaxInterstitialAd ad = placement == Placement.LAUNCH ? interstitial : floorsInterstitial;\n"
        "\t\tif (ad == null || !ad.isReady()) return;\n",
    ),
    Edit(
        ADS,
        "\t\tinterstitial.showAd(placementName(placement), activity);\n",
        "\t\tad.showAd(placementName(placement), activity);\n",
    ),
]

QUICKSTART_SAMPLE = WriteFile(
    "docs/max-quickstart/AdsQuickStart.java",
    """\
// AppLovin MAX quick start, copied from the integration guide for reference. Not built.
package docs.maxquickstart;

import android.content.Context;

import com.applovin.sdk.AppLovinMediationProvider;
import com.applovin.sdk.AppLovinSdk;
import com.applovin.sdk.AppLovinSdkInitializationConfiguration;

public class AdsQuickStart {

\tpublic static void initialize(Context context) {
\t\tAppLovinSdkInitializationConfiguration config = AppLovinSdkInitializationConfiguration
\t\t\t\t.builder("YOUR_SDK_KEY")
\t\t\t\t.setMediationProvider(AppLovinMediationProvider.MAX)
\t\t\t\t.build();
\t\tAppLovinSdk.getInstance(context).initialize(config, sdkConfig -> {
\t\t\t//create and load ads here
\t\t});
\t}
}
""",
)

INIT_ON_TIMER = Edit(
    LAUNCHER,
    '\t\t\tads.start(getIntent().getBooleanExtra("applovin_gdpr", false),\n'
    '\t\t\t\t\tgetIntent().getBooleanExtra("applovin_debugger", false));\n',
    "\t\t\t//start ads once the title screen has finished loading\n"
    "\t\t\tIntent launchIntent = getIntent();\n"
    "\t\t\tnew android.os.Handler(android.os.Looper.getMainLooper()).postDelayed(() ->\n"
    '\t\t\t\t\tads.start(launchIntent.getBooleanExtra("applovin_gdpr", false),\n'
    '\t\t\t\t\t\t\tlaunchIntent.getBooleanExtra("applovin_debugger", false)), 30000);\n',
)

KEEPS_LAUNCHER = [
    Edit(
        ADS,
        "\t//the application context, not the launcher, since Ads.service outlives a recreated "
        "launcher\n\tprivate final Context context;\n",
        "\tprivate final Context context;\n\tprivate final Activity launcher;\n",
    ),
    Edit(
        ADS,
        "\t\tthis.context = context.getApplicationContext();\n",
        "\t\tthis.context = context.getApplicationContext();\n"
        "\t\tthis.launcher = (Activity) context;\n",
    ),
    Edit(
        ADS,
        "\t\tActivity activity = AndroidLauncher.instance;\n",
        "\t\tActivity activity = launcher;\n",
    ),
]

CASES = [
    Case(
        case_id="spd_android_upstream",
        upstream=SHATTERED_PIXEL_DUNGEON.base,
        description="Shattered Pixel Dungeon v4.0.3 as published, before the MAX integration.",
        tree_hash="fee1857476288c92ab2f5116e4d11580c048e4dd",
    ),
    # --- Ported from the iOS development set ---
    _spd(
        "clean",
        "The clean integration: init at launch with mediation provider, consent flow, Google and "
        "Unity Ads adapters, one interstitial for the launch and between-floors placements with "
        "its listener, retries and reloads.",
        [],
        [],
    ),
    _spd(
        "sdk_outdated",
        "applovin-sdk pinned to 13.6.4, older than the newest published version.",
        [SDK_OUTDATED],
        [_expect("MAX-SDK-OUTDATED", [ROOT_GRADLE, APP_GRADLE], "applovin-sdk")],
    ),
    _spd(
        "mediation_provider_missing",
        "The init configuration never calls setMediationProvider.",
        [NO_MEDIATION_PROVIDER],
        [_expect("MAX-MEDIATION-PROVIDER-MISSING", [ADS])],
    ),
    _spd(
        "sdk_key_missing",
        "The init configuration passes an empty SDK key.",
        [EMPTY_SDK_KEY],
        [_expect("MAX-SDK-KEY-MISSING", [ADS])],
    ),
    _spd(
        "init_not_at_launch",
        "The launcher starts the SDK on a 30-second timer instead of at launch.",
        [INIT_ON_TIMER],
        [_expect("MAX-INIT-NOT-AT-LAUNCH", [LAUNCHER, ADS])],
    ),
    _spd(
        "no_ad_format",
        "The SDK is initialized but no ad format is used.",
        [WriteFile(ADS, NO_AD_FORMAT_ADS)],
        [_expect("MAX-NO-AD-FORMAT", [ADS])],
    ),
    _spd(
        "ad_load_missing",
        "The interstitial is never loaded the first time; its only loads are the retry and the "
        "reload, which run after a load.",
        [FIRST_LOAD_MISSING],
        [_expect("MAX-AD-LOAD-MISSING", [ADS], "interstitial")],
    ),
    _spd(
        "ad_delegate_missing",
        "The interstitial never gets its listener set.",
        [Edit(ADS, "\t\t\tinterstitial.setListener(this);\n")],
        [_expect("MAX-AD-DELEGATE-MISSING", [ADS], "interstitial")],
    ),
    _spd(
        "ad_reload_missing_on_hide",
        "The interstitial does not reload in onAdHidden.",
        [NO_RELOAD_ON_HIDE],
        [_expect("MAX-AD-RELOAD-MISSING", [ADS], "interstitial")],
    ),
    _spd(
        "ad_reload_missing_on_display_fail",
        "The interstitial does not reload in onAdDisplayFailed.",
        [NO_RELOAD_ON_DISPLAY_FAIL],
        [_expect("MAX-AD-RELOAD-MISSING", [ADS], "interstitial")],
    ),
    _spd(
        "ad_reload_missing_on_load_fail",
        "No retry in onAdLoadFailed.",
        [NO_RETRY_ON_LOAD_FAIL],
        [_expect("MAX-AD-RELOAD-MISSING", [ADS], "interstitial")],
    ),
    _spd(
        "load_before_init",
        "The interstitial is created and loaded before initialize, not in its callback.",
        LOAD_BEFORE_INIT,
        [_expect("MAX-LOAD-BEFORE-INIT", [ADS])],
    ),
    _spd(
        "network_missing",
        "No Unity Ads adapter.",
        [NO_UNITY_ADAPTER],
        [_expect("MAX-NETWORK-MISSING", [APP_GRADLE], "UnityAds")],
        board=[SAMPLE_ADMOB_APP_ID, _expect("MAX-NETWORK-NOT-INTEGRATED", [APP_GRADLE], "Unity")],
    ),
    _spd(
        "network_missing_admob",
        "No Google AdMob adapter; the manifest still has the AdMob app ID.",
        [NO_GOOGLE_ADAPTER],
        [_expect("MAX-NETWORK-MISSING", [APP_GRADLE], "Google")],
        # Without the adapter, the manifest's AdMob app ID is unused
        board=[_expect("MAX-NETWORK-NOT-INTEGRATED", [APP_GRADLE], "Google")],
        board_acceptable=[SAMPLE_ADMOB_APP_ID],
    ),
    _spd(
        "cmp_missing",
        "No consent flow: AppLovin's flow is not configured and UMP is a dependency but never "
        "called.",
        [NO_CONSENT_FLOW],
        [_expect("MAX-CMP-MISSING", [ADS])],
    ),
    _spd(
        "clean_ump_consent",
        "Clean: Google UMP asks for consent, then the SDK is initialized, instead of AppLovin's "
        "consent flow.",
        UMP_CONSENT,
        [],
    ),
    _spd(
        "decoy_commented_load",
        "The interstitial's first load is commented out.",
        [
            Edit(
                ADS,
                FIRST_LOAD,
                FIRST_LOAD.replace("\tinterstitial.loadAd", "\t//interstitial.loadAd"),
            )
        ],
        [_expect("MAX-AD-LOAD-MISSING", [ADS], "interstitial")],
    ),
    _spd(
        "decoy_dead_reload",
        "No reload in onAdHidden; a reload helper exists but is never called.",
        [NO_RELOAD_ON_HIDE, DEAD_RELOAD_HELPER],
        [_expect("MAX-AD-RELOAD-MISSING", [ADS], "interstitial")],
    ),
    _spd(
        "decoy_sample_code",
        "The app's configuration never sets the mediation provider; a quick-start sample that is "
        "not built does.",
        [NO_MEDIATION_PROVIDER, QUICKSTART_SAMPLE],
        [_expect("MAX-MEDIATION-PROVIDER-MISSING", [ADS])],
    ),
    _spd(
        "multi_gradle_and_privacy",
        "Three defects: applovin-sdk pinned to an old version, no Unity Ads adapter, no consent "
        "flow.",
        [SDK_OUTDATED, NO_UNITY_ADAPTER, NO_CONSENT_FLOW],
        [
            _expect("MAX-SDK-OUTDATED", [ROOT_GRADLE, APP_GRADLE], "applovin-sdk"),
            _expect("MAX-NETWORK-MISSING", [APP_GRADLE], "UnityAds"),
            _expect("MAX-CMP-MISSING", [ADS]),
        ],
        board=[SAMPLE_ADMOB_APP_ID, _expect("MAX-NETWORK-NOT-INTEGRATED", [APP_GRADLE], "Unity")],
    ),
    _spd(
        "multi_init_config",
        "Three defects: empty SDK key, no mediation provider, no consent flow.",
        [EMPTY_SDK_KEY, NO_MEDIATION_PROVIDER, NO_CONSENT_FLOW],
        [
            _expect("MAX-SDK-KEY-MISSING", [ADS]),
            _expect("MAX-MEDIATION-PROVIDER-MISSING", [ADS]),
            _expect("MAX-CMP-MISSING", [ADS]),
        ],
    ),
    _spd(
        "multi_ad_lifecycle",
        "Two defects: the interstitial loads before initialize, and does not reload in "
        "onAdDisplayFailed.",
        [*LOAD_BEFORE_INIT, NO_RELOAD_ON_DISPLAY_FAIL],
        [
            _expect("MAX-LOAD-BEFORE-INIT", [ADS]),
            _expect("MAX-AD-RELOAD-MISSING", [ADS], "interstitial"),
        ],
    ),
    # --- Android only ---
    _spd(
        "admob_app_id_missing",
        "The Google adapter is present but the manifest has no AdMob APPLICATION_ID, which "
        "crashes the app at launch.",
        [
            Edit(
                MANIFEST,
                "\t\t<!-- Required by the Google AdMob adapter; this is Google's sample app ID -->\n"
                "\t\t<meta-data\n"
                '\t\t\tandroid:name="com.google.android.gms.ads.APPLICATION_ID"\n'
                f'\t\t\tandroid:value="{SAMPLE_ADMOB_APP_ID_VALUE}"/>\n',
            )
        ],
        [_expect("MAX-ADMOB-APP-ID-MISSING", [MANIFEST, APP_GRADLE])],
        board=[],
    ),
    _spd(
        "ad_show_missing",
        "Ads.service is never set, so the core never asks for an ad: the interstitial loads but "
        "is never shown.",
        [Edit(LAUNCHER, "\t\t\tAds.service = ads;\n")],
        [_expect("MAX-AD-SHOW-MISSING", [LAUNCHER, CORE_ADS, ADS], "interstitial")],
    ),
    _spd(
        "stale_activity",
        "AndroidAds, which lives as long as the process, keeps the launcher it was created with "
        "and shows ads in it, even after the launcher is recreated.",
        KEEPS_LAUNCHER,
        [_expect("MAX-STALE-ACTIVITY", [ADS])],
    ),
    _spd(
        "duplicate_ad_unit",
        "A second interstitial on the same ad unit for the floors, loaded at the same time as the "
        "first, so MAX drops one of the loads.",
        DUPLICATE_AD_UNIT,
        [_expect("MAX-DUPLICATE-AD-UNIT", [ADS], "interstitial")],
        # The shared listener reloads only the first interstitial, so the floors one is never
        # reloaded after it is shown
        [_expect("MAX-AD-RELOAD-MISSING", [ADS], "interstitial")],
    ),
    # --- Only against the MAX account (the board suite) ---
    _spd(
        "board_clean",
        "Clean, with the account's AdMob app ID in the manifest instead of Google's sample one.",
        ACCOUNT_ADMOB_APP_ID,
        [],
        board=[],
        board_only=True,
    ),
    _spd(
        "account_network_not_enabled",
        "The account does not enable Unity Ads for the app, which still ships its adapter.",
        [],
        [],
        board=[SAMPLE_ADMOB_APP_ID, _expect("MAX-NETWORK-NOT-ENABLED", [APP_GRADLE], "Unity")],
        account=AccountChanges(disabled_networks=("UNITY_NETWORK",)),
        board_only=True,
    ),
    _spd(
        "account_network_not_integrated",
        "The account enables Mintegral for the app, which has no Mintegral adapter.",
        [],
        [],
        board=[
            SAMPLE_ADMOB_APP_ID,
            _expect("MAX-NETWORK-NOT-INTEGRATED", [APP_GRADLE], "Mintegral"),
        ],
        account=AccountChanges(enabled_networks=("MINTEGRAL_NETWORK",)),
        board_only=True,
    ),
    _spd(
        "ad_unit_hardcoded",
        "Clean: the release build writes the account's interstitial ad unit ID in build.gradle.",
        [_release_ad_unit(INTERSTITIAL)],
        [],
        board_only=True,
    ),
    _spd(
        "ad_unit_wrong_format",
        "The release build's interstitial uses the account's rewarded ad unit ID.",
        [_release_ad_unit(MAX_APP.ad_units["android"]["rewarded"])],
        [],
        board=[SAMPLE_ADMOB_APP_ID, _ad_unit_mismatch(MAX_APP.ad_units["android"]["rewarded"])],
        board_only=True,
    ),
    _spd(
        "ad_unit_wrong_platform",
        "The release build's interstitial uses the iOS app's interstitial ad unit ID.",
        [_release_ad_unit(MAX_APP.ad_units["ios"]["interstitial"])],
        [],
        board=[SAMPLE_ADMOB_APP_ID, _ad_unit_mismatch(MAX_APP.ad_units["ios"]["interstitial"])],
        board_only=True,
    ),
    _spd(
        "ad_unit_disabled",
        "The release build's interstitial ad unit is disabled in the account.",
        [_release_ad_unit(INTERSTITIAL)],
        [],
        board=[SAMPLE_ADMOB_APP_ID, _ad_unit_mismatch(INTERSTITIAL)],
        account=AccountChanges(disabled_ad_units=(INTERSTITIAL,)),
        board_only=True,
    ),
    _spd(
        "ad_unit_unknown",
        "The release build's interstitial ad unit ID is not in the account.",
        [_release_ad_unit(UNKNOWN_AD_UNIT)],
        [],
        board=[SAMPLE_ADMOB_APP_ID, _ad_unit_mismatch(UNKNOWN_AD_UNIT)],
        board_only=True,
    ),
    _spd(
        "multi_board",
        "Five defects, four only the account shows: Google's sample AdMob app ID, the release "
        "interstitial on the rewarded ad unit ID, Unity Ads disabled in the account, Mintegral "
        "enabled without an adapter; and the interstitial does not reload in onAdHidden.",
        [_release_ad_unit(MAX_APP.ad_units["android"]["rewarded"]), NO_RELOAD_ON_HIDE],
        [_expect("MAX-AD-RELOAD-MISSING", [ADS], "interstitial")],
        board=[
            SAMPLE_ADMOB_APP_ID,
            _ad_unit_mismatch(MAX_APP.ad_units["android"]["rewarded"]),
            _expect("MAX-NETWORK-NOT-ENABLED", [APP_GRADLE], "Unity"),
            _expect("MAX-NETWORK-NOT-INTEGRATED", [APP_GRADLE], "Mintegral"),
        ],
        account=AccountChanges(
            disabled_networks=("UNITY_NETWORK",), enabled_networks=("MINTEGRAL_NETWORK",)
        ),
        board_only=True,
    ),
    _spd(
        "multi_fixable",
        "Three defects with one-line fixes: a hardcoded SDK key that is not the account's, no "
        "mediation provider, and no first load of the interstitial. The manifest has the "
        "account's AdMob app ID, so the board shows only the key.",
        [*ACCOUNT_ADMOB_APP_ID, WRONG_SDK_KEY, NO_MEDIATION_PROVIDER, FIRST_LOAD_MISSING],
        [
            _expect("MAX-MEDIATION-PROVIDER-MISSING", [ADS]),
            _expect("MAX-AD-LOAD-MISSING", [ADS], "interstitial"),
        ],
        board=[_expect("MAX-SDK-KEY-MISMATCH", [ADS])],
        board_only=True,
    ),
    *MINDUSTRY_CASES,
]


def find_case(case_id: str) -> Case:
    for case in CASES:
        if case.case_id == case_id:
            return case
    raise KeyError(f"no real-world case {case_id!r}; known: {', '.join(c.case_id for c in CASES)}")
