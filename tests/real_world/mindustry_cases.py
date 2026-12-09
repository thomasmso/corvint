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
from tests.real_world.gh_game_source_utils import Case, load_games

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


def _expect(rule_id: RuleId, files: list[str], subject: str | None = None) -> ExpectedFinding:
    return ExpectedFinding(rule_id=rule_id, subject=subject, files=files)


def _mindustry(
    case_id: str,
    description: str,
    changes: list[Change],
    expected: list[ExpectedFinding],
    acceptable: list[ExpectedFinding] | None = None,
) -> Case:
    return Case(
        case_id=f"mindustry_ios_max_{case_id}",
        upstream=MINDUSTRY.integration,
        description=description,
        changes=changes,
        expected_findings=expected,
        acceptable_findings=[KEY_FROM_BUILD_PROPERTY, ANDROID_NOT_INTEGRATED, *(acceptable or [])],
        tree_hash=MINDUSTRY_TREE_HASHES.get(case_id),
    )


# Printed by `python -m tests.real_world verify`
MINDUSTRY_TREE_HASHES = {
    "upstream": "be45c7b796d0698542fbf3aad46d9df4b9ad5ac4",
    "clean": "17a88f32e5e1a31b75c3e57a96a9edb285624a4a",
    "sdk_outdated": "ff78b72dc2ffb951a654a4aea3429978c4251c7a",
    "mediation_provider_missing": "6e0c14384b00ca439ed8dd61fb36f4539ce15073",
    "sdk_key_missing": "1ceae01621cecf0985c11bc19d9843b2c3f015e6",
    "init_not_at_launch": "4a09e5e1318ebeab74c6301555706b761d367098",
    "no_ad_format": "1c1d624a77e11e4b5ad43c5037cf756590f3dd9c",
    "ad_load_missing": "a87c06fce62b6e1e21d48793c6f40d9034f38104",
    "ad_delegate_missing": "a931b2c14ee27f7a8fa465dd381fd21ae644bd93",
    "ad_reload_missing_on_hide": "51b912298984f64da3b4805492b47b8415506213",
    "ad_reload_missing_on_display_fail": "178a27e857d78dce6d955e01105e11411ab8fb69",
    "ad_reload_missing_on_load_fail": "8af1ef26d250a231a427437c6d00c346f163797a",
    "load_before_init": "c3794f6944336aaf11151c8a275ebe92ac486dce",
    "network_missing": "2d5b136746864747a3232bcb28ddbe0591a7d2bd",
    "network_missing_admob": "7df89388b6db3db60d638a34dfff244034cbb38d",
    "cmp_missing": "e27f2d4e918d67dd410639f186966cd27ff5e1cc",
    "clean_att_consent": "fac7053b8f679ad15c6c5b8c625a86ef3fddc245",
    "decoy_commented_load": "0a6be3368651825af91ef6d4046cb8641f281a26",
    "decoy_dead_reload": "d5f8520b259564ffe3f8f9e0801ee8d1c2c8c741",
    "decoy_sample_code": "460f532f20c98e58e6bfec2bdb4459a10e1e2ad3",
    "multi_build_and_privacy": "e8f9452f38386c01a8c4a8caf1b85ec594789409",
    "multi_init_config": "4f6bbd0be20b16de6de288bd9ba6c156ce5ffb5b",
    "multi_ad_lifecycle": "57c61422dcb01dc4c25dc5304cd950147a5e3a8a",
    "ad_show_missing": "ff22a0c051d28060b3bb597197d59a750f523356",
    "duplicate_ad_unit": "64f38e24bd1347fa09aae25828959f8cefad8764",
    "admob_app_id_missing": "1996447f501065d8b2e495bee6215f9a340b86c0",
    "skadnetwork_missing": "093f78771d36aaa938043e364fcdc50889eeef0a",
    "tracking_description_missing": "5b753afda2bc62bbdc168960decf902925a3d030",
}


# --- Reusable edits ---

SDK_OUTDATED = [
    Edit(
        GRADLE,
        "    //Java bindings for AppLovinSDK 13.7.0; the native frameworks come from fetchMaxFrameworks\n"
        '    implementation "io.github.dkimitsa.robovm:robopods-applovinsdk-ios:13.7.0.0"\n',
        "    //Java bindings for AppLovinSDK 13.6.4; the native frameworks come from fetchMaxFrameworks\n"
        '    implementation "io.github.dkimitsa.robovm:robopods-applovinsdk-ios:13.6.4.0"\n',
    ),
    Edit(GRADLE, "applovin-ios-sdk-13.7.0.zip", "applovin-ios-sdk-13.6.4.zip"),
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
    "        <string>ca-app-pub-3940256099942544~1458002511</string>\n",
)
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
    ),
    _mindustry(
        "network_missing_admob",
        "No Google AdMob adapter; Info.plist still has the AdMob app ID.",
        NO_GOOGLE_ADAPTER,
        [_expect("MAX-NETWORK-MISSING", [ROBOVM, GRADLE], "Google")],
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
]
