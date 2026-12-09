"""
Fixture data: the Mindustry cases, edits on top of its clean MAX integration in the RoboVM iOS app
(Java calling MAX through the robopods-applovinsdk-ios bindings). Held out: the auditor's RoboVM
support was written and committed before these cases, and is not tuned on them.

The Shattered Pixel Dungeon cases ported to iOS where the rule exists on iOS, plus iOS-only
defects (SKAdNetwork IDs, the AdMob app ID and the tracking description in Info.plist). Anchors
are 4-space-indented Java, matching the fork's style.
"""

from __future__ import annotations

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

MINDUSTRY = load_games()["mindustry"]

ADS = "ios/src/mindustry/ios/IOSAds.java"
LAUNCHER = "ios/src/mindustry/ios/IOSLauncher.java"
GRADLE = "ios/build.gradle"
ROBOVM = "ios/robovm.xml"
PLIST = "ios/Info.plist.xml"

# The SDK key is a RoboVM property filled in from a Gradle property at build time;
# MAX-SDK-KEY-MISSING says to report a key the auditor cannot read for manual review, so it is
# defensible in every case
KEY_FROM_BUILD_PROPERTY = ExpectedFinding(rule_id="MAX-SDK-KEY-MISSING", files=[ADS, PLIST, GRADLE])
# The game's Android module has no MAX, which is true to report
ANDROID_NOT_INTEGRATED = ExpectedFinding(
    rule_id="MAX-NOT-DETECTED", files=["android/build.gradle", "android/AndroidManifest.xml"]
)
# With the board: the fork's Info.plist has Google's sample AdMob app ID, not the account's
SAMPLE_ADMOB_APP_ID = ExpectedFinding(rule_id="MAX-ADMOB-APP-ID-MISMATCH", files=[PLIST])
SAMPLE_ADMOB_APP_ID_VALUE = "ca-app-pub-3940256099942544~1458002511"
MAX_APP = load_max_app()
INTERSTITIAL = MAX_APP.ad_units["ios"]["interstitial"]
UNKNOWN_AD_UNIT = "8a7b6c5d4e3f2a1b"


def _expect(rule_id: RuleId, files: list[str], subject: str | None = None) -> ExpectedFinding:
    return ExpectedFinding(rule_id=rule_id, subject=subject, files=files)


def _mindustry(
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
        case_id=f"mindustry_ios_max_{case_id}",
        upstream=MINDUSTRY.integration,
        description=description,
        changes=changes,
        expected_findings=expected,
        acceptable_findings=[KEY_FROM_BUILD_PROPERTY, ANDROID_NOT_INTEGRATED, *(acceptable or [])],
        tree_hash=MINDUSTRY_TREE_HASHES.get(case_id),
        account=account,
        board_findings=[SAMPLE_ADMOB_APP_ID] if board is None else board,
        board_acceptable=board_acceptable or [],
        board_only=board_only,
    )


NOT_INTEGRATED_UNITY = ExpectedFinding(
    rule_id="MAX-NETWORK-NOT-INTEGRATED", subject="Unity", files=[ROBOVM, GRADLE]
)


def _plist_ad_unit(unit_id: str) -> Edit:
    """
    The interstitial ad unit ID written in Info.plist, not filled in from a Gradle property.
    """
    return Edit(PLIST, "<string>${applovin.interstitial}</string>", f"<string>{unit_id}</string>")


def _ad_unit_mismatch(unit_id: str) -> ExpectedFinding:
    return _expect("MAX-AD-UNIT-MISMATCH", [PLIST, ADS], unit_id)


# Printed by `python -m tests.real_world verify`
MINDUSTRY_TREE_HASHES = {
    "upstream": "be45c7b796d0698542fbf3aad46d9df4b9ad5ac4",
    "clean": "8e6b9a177eff2586412646ecf26aab0c46047bf6",
    "sdk_outdated": "8ac2606be17b4a5dfae596c3216bfddcd3a05f0e",
    "mediation_provider_missing": "fb2bd9144dfd0edfa9111115f2b4b207274f4316",
    "sdk_key_missing": "afffc65f46b289bfeeabd24f788972b118cb9394",
    "init_not_at_launch": "1c245ca778de99f832b63b215e7b9ba10bcd4cf3",
    "no_ad_format": "eeb0c07521ccb36f636dd3b5ec09cf95c1cdf5bc",
    "ad_load_missing": "9f4c4acaa8e4b09ae08e921813de11ba2efb4b86",
    "ad_delegate_missing": "4a09fc040d9d0469213ba4b9785656016d080a20",
    "ad_reload_missing_on_hide": "cd1057e2eda883741b591dae87714954269849a1",
    "ad_reload_missing_on_display_fail": "87acb2bb9dd9c983de69d8c5a4fedb7ee41c6166",
    "ad_reload_missing_on_load_fail": "1eeccef376f964458d30ee7e23d7c007a8d34e16",
    "load_before_init": "2417ab7a9ff1f66c6986ef2437cd6e60000ec6bc",
    "network_missing": "633bba57c12775accdec238fc5ed1e55c57b3657",
    "network_missing_admob": "02ee9af6b9ce02c4df77ed38e6fb8a3bfe54ad85",
    "cmp_missing": "48998df703a3c1ae3348761975d7d41e49feb682",
    "clean_att_consent": "ba2f6cc27c871dd3de3e906e30f2a5c9ef0b14bf",
    "decoy_commented_load": "e402fffe375e1ae69adf0771b0614870871ef59d",
    "decoy_dead_reload": "3f58c1c43a0f6536c1259722cdb39a65fa754e3c",
    "decoy_sample_code": "77db18fab96b56020d4d5e38576769e7a68b146c",
    "multi_build_and_privacy": "4eee5bfbff6272705fd29e288e8cc5d0a3e68240",
    "multi_init_config": "289b575fd1aa48357829f8fe2c82382f334bb4e2",
    "multi_ad_lifecycle": "8f33e6b270b8cc9ff625ffb378838b337ee1ccce",
    "ad_show_missing": "656da2d5cd5e2c515b8480892cc7efca77b4edb4",
    "duplicate_ad_unit": "c24bfc4a74cb39ba7e3d7b0de4a11edc1551a0f0",
    "admob_app_id_missing": "e04564773e2e44ab159c482c5f2260f8a0feb50b",
    "skadnetwork_missing": "853128549f09acf533ad6e1a53bc920d69886e2d",
    "tracking_description_missing": "cd74942dc526fbbaba62f83c3ba8e324d5481f2e",
    "board_clean": "b365f8360885385008b7b43fa117bc14a05f2497",
    "account_network_not_enabled": "8e6b9a177eff2586412646ecf26aab0c46047bf6",
    "account_network_not_integrated": "8e6b9a177eff2586412646ecf26aab0c46047bf6",
    "ad_unit_hardcoded": "b007b6cf55f8fdec4e8ccd787a39a099411573ff",
    "ad_unit_wrong_format": "d2144073eb8425c053d0595768b5665f2ac0c3cf",
    "ad_unit_wrong_platform": "0d729da2609703513c876651cbc6be231f25e7cb",
    "ad_unit_disabled": "b007b6cf55f8fdec4e8ccd787a39a099411573ff",
    "ad_unit_unknown": "100ceabca70efb95ad4ecf9615d085f5d936a84d",
}


# --- Reusable edits ---

SDK_OUTDATED = [
    Edit(
        GRADLE,
        "    //Java bindings for the AppLovinSDK 13.7 API; the native frameworks come from fetchMaxFrameworks\n"
        '    implementation "io.github.dkimitsa.robovm:robopods-applovinsdk-ios:13.7.0.0"\n',
        "    //Java bindings for the AppLovinSDK 13.6 API; the native frameworks come from fetchMaxFrameworks\n"
        '    implementation "io.github.dkimitsa.robovm:robopods-applovinsdk-ios:13.6.4.0"\n',
    ),
    Edit(GRADLE, "applovin-ios-sdk-13.7.1.zip", "applovin-ios-sdk-13.6.4.zip"),
]
NO_MEDIATION_PROVIDER = Edit(
    ADS, "            builder.setMediationProvider(ALMediationProviders.MAX().toString());\n"
)
NO_SDK_KEY = Edit(
    PLIST, "        <key>AppLovinSdkKey</key>\n        <string>${applovin.sdk.key}</string>\n"
)
NO_UNITY_ADAPTER = [
    Edit(
        ROBOVM,
        "        <framework>AppLovinMediationUnityAdsAdapter</framework>\n"
        "        <framework>UnityAds</framework>\n",
    ),
    Edit(
        GRADLE,
        '    "https://artifacts.applovin.com/ios/com/applovin/mediation/unityads-adapter/'
        'AppLovinMediationUnityAdsAdapter-4.21.0.1.zip",\n'
        '    "https://github.com/Unity-Technologies/unity-ads-ios/releases/download/4.21.0/'
        'UnityAds.zip",\n',
    ),
]
NO_GOOGLE_ADAPTER = [
    Edit(
        ROBOVM,
        "        <framework>AppLovinMediationGoogleAdapter</framework>\n"
        "        <framework>GoogleMobileAds</framework>\n"
        "        <framework>UserMessagingPlatform</framework>\n",
    ),
    Edit(
        GRADLE,
        '    "https://artifacts.applovin.com/ios/com/applovin/mediation/google-adapter/'
        'AppLovinMediationGoogleAdapter-13.11.0.0.zip",\n'
        '    "https://dl.google.com/dl/cpdc/2ce855b9547b4509/Google-Mobile-Ads-SDK-13.11.0.tar.gz",\n'
        '    "https://dl.google.com/dl/cpdc/70c87bb94f697e08/'
        'GoogleUserMessagingPlatform-3.1.0.tar.gz",\n',
    ),
]
NO_CONSENT_FLOW = Edit(
    ADS,
    "        //the consent flow has to be configured before the SDK is initialized\n"
    "        ALTermsAndPrivacyPolicyFlowSettings consent = "
    "sdk.getSettings().getTermsAndPrivacyPolicyFlowSettings();\n"
    "        consent.setEnabled(true);\n"
    '        consent.setPrivacyPolicyURL(new NSURL(infoString("AppLovinPrivacyPolicyURL")));\n\n',
)
FIRST_LOAD = (
    "            interstitial = new MAInterstitialAd(adUnitId);\n"
    "            interstitial.setDelegate(this);\n"
    "            interstitial.loadAd();\n"
)
FIRST_LOAD_MISSING = Edit(
    ADS, FIRST_LOAD, FIRST_LOAD.removesuffix("            interstitial.loadAd();\n")
)
NO_RELOAD_ON_HIDE = Edit(
    ADS,
    "    public void didHideAd(MAAd ad){\n        interstitial.loadAd();\n",
    "    public void didHideAd(MAAd ad){\n",
)
NO_RELOAD_ON_DISPLAY_FAIL = Edit(
    ADS,
    "    public void didFailToDisplayAd(MAAd ad, MAError error){\n        interstitial.loadAd();\n",
    "    public void didFailToDisplayAd(MAAd ad, MAError error){\n",
)
NO_RETRY_ON_LOAD_FAIL = Edit(
    ADS,
    "        //retry with exponential backoff, up to 64 seconds\n"
    "        retryAttempt = Math.min(retryAttempt + 1, maxRetryExponent);\n"
    "        Timer.schedule(() -> interstitial.loadAd(), 1 << retryAttempt);\n",
)
INITIALIZE = "        sdk.initialize(config, sdkConfig -> {\n"
# Creates and loads the interstitial before initialize instead of in its callback
LOAD_BEFORE_INIT = [
    Edit(ADS, FIRST_LOAD),
    Edit(ADS, INITIALIZE, FIRST_LOAD.replace("            ", "        ") + "\n" + INITIALIZE),
]
INIT_ON_TIMER = Edit(
    LAUNCHER,
    "        new IOSAds().start();\n",
    "        //start ads once the main menu has finished loading\n"
    "        Timer.schedule(() -> new IOSAds().start(), 30f);\n",
)

# IOSAds with the SDK set up but no ad objects at all
NO_AD_FORMAT_ADS = """\
package mindustry.ios;

import org.robovm.apple.foundation.*;
import org.robovm.pods.applovinsdk.*;

//AppLovin MAX, initialized at launch; ads come later
public class IOSAds{

    public void start(){
        ALSdk sdk = ALSdk.shared();

        //the consent flow has to be configured before the SDK is initialized
        ALTermsAndPrivacyPolicyFlowSettings consent = sdk.getSettings().getTermsAndPrivacyPolicyFlowSettings();
        consent.setEnabled(true);
        consent.setPrivacyPolicyURL(new NSURL(infoString("AppLovinPrivacyPolicyURL")));

        ALSdkInitializationConfiguration config = new ALSdkInitializationConfiguration(infoString("AppLovinSdkKey"), builder -> {
            builder.setMediationProvider(ALMediationProviders.MAX().toString());
        });

        sdk.initialize(config, sdkConfig -> {});
    }

    private static String infoString(String key){
        NSObject value = NSBundle.getMainBundle().getInfoDictionaryObject(key);
        return value == null ? "" : value.toString();
    }
}
"""

# The app asks for tracking permission itself, then initializes MAX, instead of AppLovin's flow
ATT_CONSENT = [
    NO_CONSENT_FLOW,
    Edit(
        ADS,
        "import org.robovm.apple.foundation.*;\n",
        "import org.robovm.apple.apptrackingtransparency.*;\nimport org.robovm.apple.foundation.*;\n",
    ),
    Edit(
        ADS,
        INITIALIZE,
        "        //ask for tracking permission before the SDK is initialized\n"
        "        ATTrackingManager.requestTrackingAuthorization(status -> initialize(sdk, config));\n"
        "    }\n\n"
        "    private void initialize(ALSdk sdk, ALSdkInitializationConfiguration config){\n"
        + INITIALIZE,
    ),
]

DEAD_RELOAD_HELPER = Edit(
    ADS,
    "    private void show(String placement){\n",
    "    //reload once the player has closed the ad\n"
    "    private void reloadAfterHidden(){\n"
    "        interstitial.loadAd();\n"
    "    }\n\n"
    "    private void show(String placement){\n",
)

# Nothing calls show(): the game-end subscription and the launch placement are gone
NO_SHOW = [
    Edit(
        ADS,
        "\n        Events.on(StateChangeEvent.class, e -> {\n"
        '            if(e.from != State.menu && e.to == State.menu) show("game_end");\n'
        "        });\n",
    ),
    Edit(
        ADS,
        "        retryAttempt = 0;\n"
        "        if(!launchShown && state.isMenu()){\n"
        "            launchShown = true;\n"
        '            show("launch");\n'
        "        }\n",
        "        retryAttempt = 0;\n",
    ),
]

# A second interstitial on the same ad unit for the game end, loaded alongside the first: MAX
# drops a load for an ad unit while another load of it is in progress
DUPLICATE_AD_UNIT = [
    Edit(
        ADS,
        "    private MAInterstitialAd interstitial;\n",
        "    private MAInterstitialAd interstitial;\n    private MAInterstitialAd gameEndInterstitial;\n",
    ),
    Edit(
        ADS,
        FIRST_LOAD,
        FIRST_LOAD
        + "            //a second interstitial for the game end, so one is ready right after the "
        "launch ad\n"
        "            gameEndInterstitial = new MAInterstitialAd(adUnitId);\n"
        "            gameEndInterstitial.setDelegate(this);\n"
        "            gameEndInterstitial.loadAd();\n",
    ),
    Edit(
        ADS,
        "        if(interstitial == null || !interstitial.isReady()) return;\n"
        "        interstitial.showAdForPlacement(placement);\n",
        '        MAInterstitialAd ad = placement.equals("launch") ? interstitial : gameEndInterstitial;\n'
        "        if(ad == null || !ad.isReady()) return;\n"
        "        ad.showAdForPlacement(placement);\n",
    ),
]

QUICKSTART_SAMPLE = WriteFile(
    "docs/max-quickstart/AdsQuickStart.java",
    """\
// AppLovin MAX quick start for RoboVM, copied from the integration guide for reference. Not built.
package docs.maxquickstart;

import org.robovm.pods.applovinsdk.*;

public class AdsQuickStart{

    public static void initialize(){
        ALSdkInitializationConfiguration config = new ALSdkInitializationConfiguration("YOUR_SDK_KEY", builder -> {
            builder.setMediationProvider(ALMediationProviders.MAX().toString());
        });
        ALSdk.shared().initialize(config, sdkConfig -> {
            //create and load ads here
        });
    }
}
""",
)

NO_ADMOB_APP_ID = Edit(
    PLIST,
    "        <!-- Required by the Google AdMob adapter; this is Google's sample app ID -->\n"
    "        <key>GADApplicationIdentifier</key>\n"
    f"        <string>{SAMPLE_ADMOB_APP_ID_VALUE}</string>\n",
)
ACCOUNT_ADMOB_APP_ID = [
    Edit(
        PLIST,
        "<!-- Required by the Google AdMob adapter; this is Google's sample app ID -->",
        "<!-- Required by the Google AdMob adapter -->",
    ),
    Edit(PLIST, SAMPLE_ADMOB_APP_ID_VALUE, ADMOB_APP_IDS["ios"]),
]
# The first of AppLovin's SKAdNetwork IDs, as if the list was copied before AppLovin added it
NO_SKADNETWORK_ID = Edit(
    PLIST,
    "            <dict>\n"
    "                <key>SKAdNetworkIdentifier</key>\n"
    "                <string>22mmun2rn5.skadnetwork</string>\n"
    "            </dict>\n",
)
NO_TRACKING_DESCRIPTION = Edit(
    PLIST,
    "        <key>NSUserTrackingUsageDescription</key>\n"
    "        <string>This identifier will be used to deliver personalized ads to you.</string>\n",
)

MINDUSTRY_CASES = [
    Case(
        case_id="mindustry_ios_upstream",
        upstream=MINDUSTRY.base,
        description="Mindustry v160.8 as published, before the RoboVM build fix and MAX.",
        tree_hash=MINDUSTRY_TREE_HASHES.get("upstream"),
    ),
    # --- Ported from the Shattered Pixel Dungeon cases ---
    _mindustry(
        "clean",
        "The clean integration: init at launch with mediation provider, consent flow, Google and "
        "Unity Ads adapters linked in robovm.xml, SKAdNetwork IDs and AdMob app ID in Info.plist, "
        "one interstitial for the launch and game-end placements with its delegate, retries and "
        "reloads.",
        [],
        [],
    ),
    _mindustry(
        "sdk_outdated",
        "The binding (and the SDK it downloads) pinned to 13.6.4, older than the newest version.",
        SDK_OUTDATED,
        [_expect("MAX-SDK-OUTDATED", [GRADLE], "AppLovinSDK")],
    ),
    _mindustry(
        "mediation_provider_missing",
        "The init configuration never sets the mediation provider.",
        [NO_MEDIATION_PROVIDER],
        [_expect("MAX-MEDIATION-PROVIDER-MISSING", [ADS])],
    ),
    _mindustry(
        "sdk_key_missing",
        "Info.plist has no AppLovinSdkKey, so the init configuration gets an empty key.",
        [NO_SDK_KEY],
        [_expect("MAX-SDK-KEY-MISSING", [PLIST, ADS])],
    ),
    _mindustry(
        "init_not_at_launch",
        "The launcher starts the SDK on a 30-second timer instead of at launch.",
        [INIT_ON_TIMER],
        [_expect("MAX-INIT-NOT-AT-LAUNCH", [LAUNCHER, ADS])],
    ),
    _mindustry(
        "no_ad_format",
        "The SDK is initialized but no ad format is used.",
        [WriteFile(ADS, NO_AD_FORMAT_ADS)],
        [_expect("MAX-NO-AD-FORMAT", [ADS])],
    ),
    _mindustry(
        "ad_load_missing",
        "The interstitial is never loaded the first time; its only loads are the retry and the "
        "reloads, which run after a load.",
        [FIRST_LOAD_MISSING],
        [_expect("MAX-AD-LOAD-MISSING", [ADS], "interstitial")],
    ),
    _mindustry(
        "ad_delegate_missing",
        "The interstitial never gets its delegate set.",
        [Edit(ADS, "            interstitial.setDelegate(this);\n")],
        [_expect("MAX-AD-DELEGATE-MISSING", [ADS], "interstitial")],
    ),
    _mindustry(
        "ad_reload_missing_on_hide",
        "The interstitial does not reload in didHideAd.",
        [NO_RELOAD_ON_HIDE],
        [_expect("MAX-AD-RELOAD-MISSING", [ADS], "interstitial")],
    ),
    _mindustry(
        "ad_reload_missing_on_display_fail",
        "The interstitial does not reload in didFailToDisplayAd.",
        [NO_RELOAD_ON_DISPLAY_FAIL],
        [_expect("MAX-AD-RELOAD-MISSING", [ADS], "interstitial")],
    ),
    _mindustry(
        "ad_reload_missing_on_load_fail",
        "No retry in didFailToLoad.",
        [NO_RETRY_ON_LOAD_FAIL],
        [_expect("MAX-AD-RELOAD-MISSING", [ADS], "interstitial")],
    ),
    _mindustry(
        "load_before_init",
        "The interstitial is created and loaded before initialize, not in its callback.",
        LOAD_BEFORE_INIT,
        [_expect("MAX-LOAD-BEFORE-INIT", [ADS])],
    ),
    _mindustry(
        "network_missing",
        "No Unity Ads adapter: robovm.xml does not link it and the build does not download it.",
        NO_UNITY_ADAPTER,
        [_expect("MAX-NETWORK-MISSING", [ROBOVM, GRADLE], "UnityAds")],
        board=[SAMPLE_ADMOB_APP_ID, NOT_INTEGRATED_UNITY],
    ),
    _mindustry(
        "network_missing_admob",
        "No Google AdMob adapter; Info.plist still has the AdMob app ID.",
        NO_GOOGLE_ADAPTER,
        [_expect("MAX-NETWORK-MISSING", [ROBOVM, GRADLE], "Google")],
        # Without the adapter, the Info.plist's AdMob app ID is unused
        board=[_expect("MAX-NETWORK-NOT-INTEGRATED", [ROBOVM, GRADLE], "Google")],
        board_acceptable=[SAMPLE_ADMOB_APP_ID],
    ),
    _mindustry(
        "cmp_missing",
        "No consent flow: AppLovin's flow is not configured and nothing asks for tracking "
        "permission.",
        [NO_CONSENT_FLOW],
        [_expect("MAX-CMP-MISSING", [ADS])],
    ),
    _mindustry(
        "clean_att_consent",
        "Clean: the app asks for tracking permission with ATTrackingManager, then initializes "
        "the SDK, instead of AppLovin's consent flow.",
        ATT_CONSENT,
        [],
    ),
    _mindustry(
        "decoy_commented_load",
        "The interstitial's first load is commented out.",
        [
            Edit(
                ADS,
                FIRST_LOAD,
                FIRST_LOAD.replace("    interstitial.loadAd", "    //interstitial.loadAd"),
            )
        ],
        [_expect("MAX-AD-LOAD-MISSING", [ADS], "interstitial")],
    ),
    _mindustry(
        "decoy_dead_reload",
        "No reload in didHideAd; a reload helper exists but is never called.",
        [NO_RELOAD_ON_HIDE, DEAD_RELOAD_HELPER],
        [_expect("MAX-AD-RELOAD-MISSING", [ADS], "interstitial")],
    ),
    _mindustry(
        "decoy_sample_code",
        "The app's configuration never sets the mediation provider; a quick-start sample that is "
        "not built does.",
        [NO_MEDIATION_PROVIDER, QUICKSTART_SAMPLE],
        [_expect("MAX-MEDIATION-PROVIDER-MISSING", [ADS])],
    ),
    _mindustry(
        "multi_build_and_privacy",
        "Three defects: the binding pinned to an old version, no Unity Ads adapter, no consent "
        "flow.",
        [*SDK_OUTDATED, *NO_UNITY_ADAPTER, NO_CONSENT_FLOW],
        [
            _expect("MAX-SDK-OUTDATED", [GRADLE], "AppLovinSDK"),
            _expect("MAX-NETWORK-MISSING", [ROBOVM, GRADLE], "UnityAds"),
            _expect("MAX-CMP-MISSING", [ADS]),
        ],
        board=[SAMPLE_ADMOB_APP_ID, NOT_INTEGRATED_UNITY],
    ),
    _mindustry(
        "multi_init_config",
        "Three defects: no SDK key, no mediation provider, no consent flow.",
        [NO_SDK_KEY, NO_MEDIATION_PROVIDER, NO_CONSENT_FLOW],
        [
            _expect("MAX-SDK-KEY-MISSING", [PLIST, ADS]),
            _expect("MAX-MEDIATION-PROVIDER-MISSING", [ADS]),
            _expect("MAX-CMP-MISSING", [ADS]),
        ],
    ),
    _mindustry(
        "multi_ad_lifecycle",
        "Two defects: the interstitial loads before initialize, and does not reload in "
        "didFailToDisplayAd.",
        [*LOAD_BEFORE_INIT, NO_RELOAD_ON_DISPLAY_FAIL],
        [
            _expect("MAX-LOAD-BEFORE-INIT", [ADS]),
            _expect("MAX-AD-RELOAD-MISSING", [ADS], "interstitial"),
        ],
    ),
    _mindustry(
        "ad_show_missing",
        "Nothing calls show(): the interstitial loads but is never shown.",
        NO_SHOW,
        [_expect("MAX-AD-SHOW-MISSING", [ADS], "interstitial")],
    ),
    _mindustry(
        "duplicate_ad_unit",
        "A second interstitial on the same ad unit for the game end, loaded at the same time as "
        "the first, so MAX drops one of the loads.",
        DUPLICATE_AD_UNIT,
        [_expect("MAX-DUPLICATE-AD-UNIT", [ADS], "interstitial")],
        # The shared delegate reloads only the first interstitial, so the game-end one is never
        # reloaded after it is shown
        [_expect("MAX-AD-RELOAD-MISSING", [ADS], "interstitial")],
    ),
    # --- iOS only ---
    _mindustry(
        "admob_app_id_missing",
        "The Google adapter is linked but Info.plist has no GADApplicationIdentifier, which "
        "crashes the app at launch.",
        [NO_ADMOB_APP_ID],
        [_expect("MAX-ADMOB-APP-ID-MISSING", [PLIST, ROBOVM])],
        board=[],
    ),
    _mindustry(
        "skadnetwork_missing",
        "Info.plist lacks one of AppLovin's SKAdNetwork IDs.",
        [NO_SKADNETWORK_ID],
        [_expect("MAX-SKADNETWORK-MISSING", [PLIST])],
    ),
    _mindustry(
        "tracking_description_missing",
        "AppLovin's consent flow shows the ATT prompt, but Info.plist has no "
        "NSUserTrackingUsageDescription.",
        [NO_TRACKING_DESCRIPTION],
        [_expect("MAX-CMP-MISSING", [PLIST, ADS], "NSUserTrackingUsageDescription")],
    ),
    # --- Only against the MAX account (the board suite) ---
    _mindustry(
        "board_clean",
        "Clean, with the account's AdMob app ID in Info.plist instead of Google's sample one.",
        ACCOUNT_ADMOB_APP_ID,
        [],
        board=[],
        board_only=True,
    ),
    _mindustry(
        "account_network_not_enabled",
        "The account does not enable Unity Ads for the app, which still links its adapter.",
        [],
        [],
        board=[
            SAMPLE_ADMOB_APP_ID,
            _expect("MAX-NETWORK-NOT-ENABLED", [ROBOVM, GRADLE], "Unity"),
        ],
        account=AccountChanges(disabled_networks=("UNITY_NETWORK",)),
        board_only=True,
    ),
    _mindustry(
        "account_network_not_integrated",
        "The account enables Mintegral for the app, which has no Mintegral adapter.",
        [],
        [],
        board=[
            SAMPLE_ADMOB_APP_ID,
            _expect("MAX-NETWORK-NOT-INTEGRATED", [ROBOVM, GRADLE], "Mintegral"),
        ],
        account=AccountChanges(enabled_networks=("MINTEGRAL_NETWORK",)),
        board_only=True,
    ),
    _mindustry(
        "ad_unit_hardcoded",
        "Clean: Info.plist has the account's interstitial ad unit ID written in.",
        [_plist_ad_unit(INTERSTITIAL)],
        [],
        board_only=True,
    ),
    _mindustry(
        "ad_unit_wrong_format",
        "The interstitial uses the account's rewarded ad unit ID, written in Info.plist.",
        [_plist_ad_unit(MAX_APP.ad_units["ios"]["rewarded"])],
        [],
        board=[SAMPLE_ADMOB_APP_ID, _ad_unit_mismatch(MAX_APP.ad_units["ios"]["rewarded"])],
        board_only=True,
    ),
    _mindustry(
        "ad_unit_wrong_platform",
        "The interstitial uses the Android app's interstitial ad unit ID, written in Info.plist.",
        [_plist_ad_unit(MAX_APP.ad_units["android"]["interstitial"])],
        [],
        board=[
            SAMPLE_ADMOB_APP_ID,
            _ad_unit_mismatch(MAX_APP.ad_units["android"]["interstitial"]),
        ],
        board_only=True,
    ),
    _mindustry(
        "ad_unit_disabled",
        "The interstitial ad unit written in Info.plist is disabled in the account.",
        [_plist_ad_unit(INTERSTITIAL)],
        [],
        board=[SAMPLE_ADMOB_APP_ID, _ad_unit_mismatch(INTERSTITIAL)],
        account=AccountChanges(disabled_ad_units=(INTERSTITIAL,)),
        board_only=True,
    ),
    _mindustry(
        "ad_unit_unknown",
        "The interstitial ad unit ID written in Info.plist is not in the account.",
        [_plist_ad_unit(UNKNOWN_AD_UNIT)],
        [],
        board=[SAMPLE_ADMOB_APP_ID, _ad_unit_mismatch(UNKNOWN_AD_UNIT)],
        board_only=True,
    ),
]
