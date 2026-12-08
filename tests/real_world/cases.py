"""
Fixture data: the real-world cases. The games and their commits come from `games.toml`, and
each case records the tree hash of its checkout (`python -m tests.real_world verify` prints
them).

The Shattered Pixel Dungeon cases are edits on top of its clean MAX integration: the iOS
development set (`tests/evals/cases.jsonl`) ported to Android where the rule exists on Android,
plus Android-only defects. Anchors are tab-indented Java, matching the fork's style.
"""

from __future__ import annotations

from adtech_agents.evals import ExpectedFinding
from adtech_agents.rules import RuleId
from tests.changes import Change, Edit, WriteFile
from tests.real_world.gh_game_source_utils import Case, load_games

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


def _expect(rule_id: RuleId, files: list[str], subject: str | None = None) -> ExpectedFinding:
    return ExpectedFinding(rule_id=rule_id, subject=subject, files=files)


def _spd(
    case_id: str, description: str, changes: list[Change], expected: list[ExpectedFinding]
) -> Case:
    return Case(
        case_id=f"spd_android_max_{case_id}",
        upstream=SHATTERED_PIXEL_DUNGEON.integration,
        description=description,
        changes=changes,
        expected_findings=expected,
        acceptable_findings=[KEY_FROM_BUILD_PROPERTY],
        tree_hash=SPD_TREE_HASHES.get(case_id),
    )


# Printed by `python -m tests.real_world verify`
SPD_TREE_HASHES = {
    "clean": "53141009e97c2b105496bc566705d7d65bc19bdd",
    "sdk_outdated": "f58267519cecf6cf42b70489210e352a6a974dc1",
    "mediation_provider_missing": "58ec1599a155af7ae1bc6db1eac1ce52a1426fd0",
    "sdk_key_missing": "452712e30a4fddc8a774ce9590a7c31c763b6316",
    "init_not_at_launch": "a9f7a26a5a9794eb9e7a0aa0cc89cf7234e8ebee",
    "no_ad_format": "8517726216d911fdc85404116a05debca724e7ed",
    "ad_load_missing": "f41c95c6b16a648e2e5efc3c1f6062b95439ca26",
    "ad_delegate_missing": "d33dd27b9853ac59d5a59dbe1f12ffcfb113eaf3",
    "ad_reload_missing_on_hide": "b93f296f54fbc52b746a6280811923ca09fc2a2e",
    "ad_reload_missing_on_display_fail": "7335c98da543492bc95ab8da14fa38dee026e3f7",
    "ad_reload_missing_on_load_fail": "7e0a6c977e2e8ec698ddec3439751513d0695c69",
    "load_before_init": "2491645c38e881ccbe0f8f624b0d44e5422fa13b",
    "network_missing": "0c26473e082d9317348a1f6d9692ba181cc75795",
    "network_missing_admob": "a513019f202577cb0e187dc77cfd04af38004f44",
    "cmp_missing": "3bcafc2881197b43acc4b4fe221c4fb57fd9c772",
    "clean_ump_consent": "24e17a9ab1e30cf4337ffaf6c67753a673439506",
    "decoy_commented_load": "8a3f80d442980d1438bb0dd6678ff8199fe51df4",
    "decoy_dead_reload": "f8862455a8420a269ce04b550d206e5b5517f73d",
    "decoy_sample_code": "eeaf88224a72bda569de48423a1dfb0b70be4675",
    "multi_gradle_and_privacy": "b0f1a0905e88548a7113775c94b03986a6174c9e",
    "multi_init_config": "cac496d7cc8cb1b646b74fae5e112f6ec2f80e12",
    "multi_ad_lifecycle": "67d0071b36fd23d2096060b1f50ef1e735560520",
    "admob_app_id_missing": "35815a1d756ff8e013cb59b88a76bf7b79379482",
    "ad_show_missing": "0093ce9e6fc5afc8e610b035b3d90d435bbd382d",
    "stale_activity": "52043bd91db22b6adedebfc1487ba6d74d262e26",
    "debug_in_release": "0e7aea65c6604b9ec38bda6125c983c932f45776",
}


# --- Reusable edits ---

SDK_OUTDATED = Edit(ROOT_GRADLE, "applovinSdkVersion = '13.7.1'", "applovinSdkVersion = '13.6.4'")
NO_MEDIATION_PROVIDER = Edit(ADS, "\t\t\t\t.setMediationProvider(AppLovinMediationProvider.MAX)\n")
EMPTY_SDK_KEY = Edit(ADS, ".builder(BuildConfig.APPLOVIN_SDK_KEY)", '.builder("")')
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
FLOORS_NEVER_LOADED = Edit(
    ADS,
    "\t\t\tbetweenFloorsStarted = true;\n\t\t\tbetweenFloors.load();\n",
    "\t\t\tbetweenFloorsStarted = true;\n",
)
NO_RELOAD_ON_HIDE = Edit(
    ADS,
    "public void onAdHidden(MaxAd maxAd) {\n\t\t\tfinished();\n",
    "public void onAdHidden(MaxAd maxAd) {\n\t\t\tready = false;\n\t\t\tif (once) finished();\n",
)
NO_RELOAD_ON_DISPLAY_FAIL = Edit(
    ADS,
    "public void onAdDisplayFailed(MaxAd maxAd, MaxError error) {\n\t\t\tfinished();\n",
    "public void onAdDisplayFailed(MaxAd maxAd, MaxError error) {\n"
    "\t\t\tready = false;\n\t\t\tif (once) finished();\n",
)
NO_RETRY_ON_LOAD_FAIL = Edit(
    ADS,
    "\t\t\t//retry with exponential backoff, up to 64 seconds\n"
    "\t\t\tretryAttempt = Math.min(retryAttempt + 1, MAX_RETRY_EXPONENT);\n"
    "\t\t\tlong delayMs = TimeUnit.SECONDS.toMillis(1L << retryAttempt);\n"
    "\t\t\thandler.postDelayed(() -> {\n"
    "\t\t\t\tif (!once || Ads.onLaunchScreen()) ad.loadAd();\n"
    "\t\t\t\telse                               finished();\n"
    "\t\t\t}, delayMs);\n",
    "\t\t\tif (once) finished();\n",
)
# Creates the ads and loads the launch ad before initialize instead of in its callback
LOAD_BEFORE_INIT = [
    Edit(
        ADS,
        "\t\tsdk.initialize(config.build(), sdkConfig -> {\n"
        "\t\t\tlaunch = new Interstitial(BuildConfig.APPLOVIN_LAUNCH_AD_UNIT_ID, "
        '"launch", true);\n'
        "\t\t\tbetweenFloors = new Interstitial(BuildConfig.APPLOVIN_BETWEEN_FLOORS_AD_UNIT_ID, "
        '"between_floors", false);\n',
        "\t\tlaunch = new Interstitial(BuildConfig.APPLOVIN_LAUNCH_AD_UNIT_ID, "
        '"launch", true);\n'
        "\t\tbetweenFloors = new Interstitial(BuildConfig.APPLOVIN_BETWEEN_FLOORS_AD_UNIT_ID, "
        '"between_floors", false);\n'
        "\t\tlaunch.load();\n\n"
        "\t\tsdk.initialize(config.build(), sdkConfig -> {\n",
    ),
    Edit(
        ADS,
        "\t\t\t// placements may share a unit, so the between-floors ad waits for the launch ad\n"
        "\t\t\tlaunch.load();\n",
        "\t\t\t// placements may share a unit, so the between-floors ad waits for the launch ad\n",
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
\tpublic boolean isReady(Placement placement) {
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
    "\t\tvoid load() {\n\t\t\tad.loadAd();\n\t\t}\n",
    "\t\tvoid load() {\n\t\t\tad.loadAd();\n\t\t}\n\n"
    "\t\t//reload once the player has closed the ad\n"
    "\t\tprivate void reloadAfterHidden() {\n"
    "\t\t\tready = false;\n"
    "\t\t\tad.loadAd();\n"
    "\t\t}\n",
)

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
        "\t\t\tActivity activity = AndroidLauncher.instance;\n",
        "\t\t\tActivity activity = launcher;\n",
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
        "Unity Ads adapters, launch and between-floors interstitials with listeners, retries and "
        "reloads.",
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
        "The between-floors interstitial is never loaded the first time; its only loads are the "
        "retry and the reload, which run after a load.",
        [FLOORS_NEVER_LOADED],
        [_expect("MAX-AD-LOAD-MISSING", [ADS], "interstitial")],
    ),
    _spd(
        "ad_delegate_missing",
        "The interstitials never get their listener set.",
        [Edit(ADS, "\t\t\tad.setListener(this);\n")],
        [_expect("MAX-AD-DELEGATE-MISSING", [ADS], "interstitial")],
    ),
    _spd(
        "ad_reload_missing_on_hide",
        "The between-floors interstitial does not reload in onAdHidden.",
        [NO_RELOAD_ON_HIDE],
        [_expect("MAX-AD-RELOAD-MISSING", [ADS], "interstitial")],
    ),
    _spd(
        "ad_reload_missing_on_display_fail",
        "The between-floors interstitial does not reload in onAdDisplayFailed.",
        [NO_RELOAD_ON_DISPLAY_FAIL],
        [_expect("MAX-AD-RELOAD-MISSING", [ADS], "interstitial")],
    ),
    _spd(
        "ad_reload_missing_on_load_fail",
        "No retry in onAdLoadFailed for either interstitial.",
        [NO_RETRY_ON_LOAD_FAIL],
        [_expect("MAX-AD-RELOAD-MISSING", [ADS], "interstitial")],
    ),
    _spd(
        "load_before_init",
        "The interstitials are created and the launch ad loaded before initialize, not in its "
        "callback.",
        LOAD_BEFORE_INIT,
        [_expect("MAX-LOAD-BEFORE-INIT", [ADS])],
    ),
    _spd(
        "network_missing",
        "No Unity Ads adapter.",
        [NO_UNITY_ADAPTER],
        [_expect("MAX-NETWORK-MISSING", [APP_GRADLE], "UnityAds")],
    ),
    _spd(
        "network_missing_admob",
        "No Google AdMob adapter; the manifest still has the AdMob app ID.",
        [NO_GOOGLE_ADAPTER],
        [_expect("MAX-NETWORK-MISSING", [APP_GRADLE], "Google")],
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
        "The between-floors first load is commented out.",
        [
            Edit(
                ADS,
                "\t\t\tbetweenFloorsStarted = true;\n\t\t\tbetweenFloors.load();\n",
                "\t\t\tbetweenFloorsStarted = true;\n\t\t\t//betweenFloors.load();\n",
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
        "Two defects: the launch ad loads before initialize, and the between-floors ad does not "
        "reload in onAdDisplayFailed.",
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
                '\t\t\tandroid:value="ca-app-pub-3940256099942544~3347511713"/>\n',
            )
        ],
        [_expect("MAX-ADMOB-APP-ID-MISSING", [MANIFEST, APP_GRADLE])],
    ),
    _spd(
        "ad_show_missing",
        "Ads.service is never set, so the core never asks for an ad: both interstitials load but "
        "are never shown.",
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
        "debug_in_release",
        "The Mediation Debugger opens in release builds too, for any app that starts the "
        "exported launcher with applovin_debugger.",
        [Edit(ADS, "if (BuildConfig.DEBUG && showDebugger) {", "if (showDebugger) {")],
        [_expect("MAX-DEBUG-IN-RELEASE", [ADS, LAUNCHER])],
    ),
]


def find_case(case_id: str) -> Case:
    for case in CASES:
        if case.case_id == case_id:
            return case
    raise KeyError(f"no real-world case {case_id!r}; known: {', '.join(c.case_id for c in CASES)}")
