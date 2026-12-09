"""
MAX integration rules. The agent prompts and the evaluator share these ids.

One catalog for both platforms: a rule has wording for each platform it applies to, naming that
platform's APIs and files. Most rules apply to both.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Platform = Literal["ios", "android"]
PLATFORMS: tuple[Platform, ...] = ("ios", "android")
PLATFORM_NAMES: dict[Platform, str] = {"ios": "iOS", "android": "Android"}

RuleId = Literal[
    # AppLovin SDK integration
    "MAX-NOT-DETECTED",
    "MAX-SDK-OUTDATED",
    "MAX-INIT-MISSING",
    "MAX-MEDIATION-PROVIDER-MISSING",
    "MAX-SDK-KEY-MISSING",
    "MAX-INIT-NOT-AT-LAUNCH",
    # Configuration
    "MAX-SKADNETWORK-MISSING",
    "MAX-ADMOB-APP-ID-MISSING",
    # Ad load logic
    "MAX-NO-AD-FORMAT",
    "MAX-AD-LOAD-MISSING",
    "MAX-AD-DELEGATE-MISSING",
    "MAX-AD-RELOAD-MISSING",
    "MAX-LOAD-BEFORE-INIT",
    "MAX-AD-SHOW-MISSING",
    "MAX-DUPLICATE-AD-UNIT",
    "MAX-STALE-ACTIVITY",
    # Networks
    "MAX-NETWORK-MISSING",
    # Privacy
    "MAX-CMP-MISSING",
    # The MAX account
    "MAX-AD-UNIT-MISMATCH",
    "MAX-ADMOB-APP-ID-MISMATCH",
    "MAX-SDK-KEY-MISMATCH",
    "MAX-NETWORK-NOT-INTEGRATED",
    "MAX-NETWORK-NOT-ENABLED",
    # Anything else
    "MAX-OTHER",
]
Severity = Literal["info", "low", "medium", "high", "critical"]


@dataclass(frozen=True)
class RuleText:
    report_when: str
    do_not_report_when: str
    subject: str


@dataclass(frozen=True)
class Rule:
    rule_id: RuleId
    severity: Severity
    title: str
    """
    A few words, for agents given rule ids without descriptions (the Harbor task instruction).
    """
    ios: RuleText | None
    android: RuleText | None
    policy: str | None = None
    """
    Our product's requirement behind the rule, which no model could know, for auditors given no
    rule descriptions; `{ios_sdk}` and `{android_sdk}` are the newest SDK versions.
    """

    def text(self, platform: Platform) -> RuleText | None:
        return self.ios if platform == "ios" else self.android


_AD_FORMAT_SUBJECT = (
    "ad format: 'interstitial', 'rewarded', 'banner', 'mrec', 'app open' or 'native'"
)

_NOT_DETECTED = RuleText(
    "No MAX dependency or SDK usage was found.",
    "Any MAX dependency or SDK usage was found.",
    "platform",
)
_DUPLICATE_AD_UNIT = RuleText(
    "Two or more ad objects of the same format are created with the same ad unit ID (the same "
    "literal, constant or build setting), so their loads overlap: MAX ignores a load for an ad "
    "unit while another load of it is in progress.",
    "Each ad unit ID has one ad object, which may be shown at several placements (showAd with a "
    "placement name). Different settings that might hold the same value do not count.",
    _AD_FORMAT_SUBJECT,
)
# Facts only the MAX account holds; without a message board member who sees it, never reported
_NO_ACCOUNT = "The MAX account was not checked (there is no message board, or no member answered)"
_AD_UNIT_MISMATCH = RuleText(
    "An ad unit ID written in the repository (code, build file or Info.plist) is, according to "
    "the MAX account, not one of the app's ad units, disabled, for another platform, or of "
    "another ad format than the ad object the code creates with it.",
    f"{_NO_ACCOUNT}, or the ad unit ID comes from a build property the repository does not "
    "contain, or the account shows the ID as an enabled ad unit of this app, platform and format.",
    "ad unit ID",
)
_SDK_KEY_MISMATCH = RuleText(
    "An SDK key written in the repository (passed to the SDK's initialization configuration, or "
    "set as AppLovinSdkKey / applovin.sdk.key) is not the MAX account's SDK key, as AdMon checked "
    "it.",
    f"{_NO_ACCOUNT}, or the key comes from a build property, environment or remote config the "
    "repository does not contain, or it is empty (that is MAX-SDK-KEY-MISSING), or AdMon says it "
    "is the account's key.",
    "the path of the file the key is written in",
)
_NETWORK_NOT_INTEGRATED = RuleText(
    "The MAX account enables a mediation network for this app, and the app has no adapter for "
    "it. One finding per network.",
    f"{_NO_ACCOUNT}, or the app has the network's adapter. A baseline adapter missing without "
    "the account is MAX-NETWORK-MISSING.",
    "the network's name as the account shows it, e.g. 'Unity Ads'",
)
_NETWORK_NOT_ENABLED = RuleText(
    "The app has a mediation adapter for a network the MAX account does not enable for this "
    "app, so the adapter initializes but never fills. One finding per network.",
    f"{_NO_ACCOUNT}, or the account enables the network for this app.",
    "the network's name as the account shows it, e.g. 'Unity Ads'",
)
_OTHER = RuleText(
    "A concrete MAX integration defect with direct evidence that no other rule covers.",
    "Style, generic best practices, privacy/legal opinions, or anything without evidence.",
    "short identifier",
)

RULES: tuple[Rule, ...] = (
    # --- AppLovin SDK integration ---
    Rule("MAX-NOT-DETECTED", "info", "MAX not integrated", _NOT_DETECTED, _NOT_DETECTED),
    Rule(
        "MAX-SDK-OUTDATED",
        "medium",
        "AppLovin SDK older than the newest release",
        RuleText(
            "inspect_app_project reports allows_latest_version false for AppLovinSDK: its Podfile "
            "constraint excludes latest_sdk_version (in a RoboVM app: the native AppLovinSDK the "
            "Gradle build downloads, or without one the SDK version the robopods-applovinsdk-ios "
            "binding wraps, is older).",
            "allows_latest_version is true or null. Never judge versions yourself.",
            "'AppLovinSDK'",
        ),
        RuleText(
            "inspect_app_project reports allows_latest_version false for "
            "com.applovin:applovin-sdk: its declared version (resolved_version when it is "
            "declared through a variable) is older than latest_sdk_version.",
            "allows_latest_version is true or null. Never judge versions yourself.",
            "'applovin-sdk'",
        ),
        policy=(
            "the AppLovin SDK must allow the newest release: AppLovinSDK {ios_sdk} (iOS, "
            "CocoaPods), com.applovin:applovin-sdk {android_sdk} (Android, Gradle)."
        ),
    ),
    Rule(
        "MAX-INIT-MISSING",
        "high",
        "SDK never initialized",
        RuleText(
            "MAX pods are present but project source never initializes the SDK "
            "(ALSdk.shared().initialize(with:...) in Swift, or the Objective-C or RoboVM Java "
            "equivalent).",
            "An initialization call exists anywhere in project source.",
            "'ios'",
        ),
        RuleText(
            "MAX dependencies are present but project source never initializes the SDK "
            "(AppLovinSdk.getInstance(context).initialize(...)).",
            "An initialization call exists anywhere in project source.",
            "'android'",
        ),
    ),
    Rule(
        "MAX-MEDIATION-PROVIDER-MISSING",
        "medium",
        "Mediation provider not set to MAX",
        RuleText(
            "The ALSdkInitializationConfiguration builder never sets "
            "builder.mediationProvider = ALMediationProviderMAX.",
            "The builder sets it, or the SDK is never initialized (MAX-INIT-MISSING covers that).",
            "'mediationProvider'",
        ),
        RuleText(
            "The AppLovinSdkInitializationConfiguration builder never calls "
            "setMediationProvider(AppLovinMediationProvider.MAX).",
            "The builder sets it, or the SDK is never initialized (MAX-INIT-MISSING covers that).",
            "'mediationProvider'",
        ),
    ),
    Rule(
        "MAX-SDK-KEY-MISSING",
        "high",
        "No SDK key",
        RuleText(
            "Neither the ALSdkInitializationConfiguration (sdkKey: argument) nor Info.plist "
            "(AppLovinSdkKey) provides a non-empty SDK key.",
            "Either provides a non-empty key. If the key comes from somewhere you cannot read "
            "(remote config, build settings), report with requires_manual_review instead.",
            "'sdkKey'",
        ),
        RuleText(
            "Neither AppLovinSdkInitializationConfiguration.builder(sdkKey) nor an "
            "AndroidManifest.xml (applovin.sdk.key meta-data) provides a non-empty SDK key.",
            "Either provides a non-empty key. If the key comes from somewhere you cannot read (a "
            "BuildConfig field filled from a Gradle property, remote config), report with "
            "requires_manual_review instead.",
            "'sdkKey'",
        ),
    ),
    Rule(
        "MAX-INIT-NOT-AT-LAUNCH",
        "medium",
        "SDK not initialized at launch",
        RuleText(
            "SDK initialization does not run at app launch: it is deferred to a screen, a button, "
            "login, a timer or a remote config result instead of being reached from "
            "application(_:didFinishLaunchingWithOptions:) or the SwiftUI App initializer.",
            "Initialization is called from launch, directly or through helpers. Static analysis "
            "only: never claim when it runs on a device.",
            "method that initializes",
        ),
        RuleText(
            "SDK initialization does not run at app launch: it is deferred to a screen, a button, "
            "login, a timer or a remote config result instead of being reached from "
            "Application.onCreate or the launcher Activity's onCreate.",
            "Initialization is called from launch, directly or through helpers. Static analysis "
            "only: never claim when it runs on a device.",
            "method that initializes",
        ),
    ),
    # --- Configuration ---
    Rule(
        "MAX-SKADNETWORK-MISSING",
        "high",
        "AppLovin SKAdNetwork IDs missing",
        RuleText(
            "The app's Info.plist has no SKAdNetworkItems, or inspect_app_project lists "
            "missing_applovin_skadnetwork_ids for it.",
            "No AppLovin SKAdNetwork IDs are missing. Info.plist files of test targets or "
            "extensions do not count.",
            "Info.plist path",
        ),
        None,
    ),
    Rule(
        "MAX-ADMOB-APP-ID-MISSING",
        "high",
        "AdMob app ID missing for the Google adapter",
        RuleText(
            "AppLovinMediationGoogleAdapter is in the Podfile (or robovm.xml) but "
            "inspect_app_project reports "
            "admob_app_id_present false for the app's Info.plist (no GADApplicationIdentifier): "
            "the app crashes at launch.",
            "The adapter is not declared, or GADApplicationIdentifier is set (any value).",
            "Info.plist path",
        ),
        RuleText(
            "com.applovin.mediation:google-adapter is a dependency but inspect_app_project reports "
            "admob_app_id_present false for every AndroidManifest.xml (no "
            "com.google.android.gms.ads.APPLICATION_ID meta-data): the app crashes at launch.",
            "The adapter is not a dependency, or the meta-data is set (any value, including a "
            "manifest placeholder).",
            "AndroidManifest.xml path",
        ),
    ),
    # --- Ad load logic ---
    Rule(
        "MAX-NO-AD-FORMAT",
        "high",
        "No ad format used",
        RuleText(
            "MAX is integrated but no ad format is: no MAInterstitialAd, MARewardedAd, MAAdView, "
            "MAAppOpenAd or MANativeAdLoader in project source.",
            "At least one ad format class is used.",
            "'ad formats'",
        ),
        RuleText(
            "MAX is integrated but no ad format is: no MaxInterstitialAd, MaxRewardedAd, "
            "MaxAdView, MaxAppOpenAd or MaxNativeAdLoader in project source.",
            "At least one ad format class is used.",
            "'ad formats'",
        ),
    ),
    Rule(
        "MAX-AD-LOAD-MISSING",
        "high",
        "Ad never loaded",
        RuleText(
            "An ad object is created but nothing outside its own delegate callbacks ever calls its "
            "first load (load() in Swift, loadAd in Objective-C). Retries in didFailToLoadAd and "
            "reloads in didHide or didFail(toDisplay:) only run after a load, so they do not "
            "count.",
            "A first load is called from app code, e.g. from the initialization callback.",
            _AD_FORMAT_SUBJECT,
        ),
        RuleText(
            "An ad object is created but nothing outside its own listener callbacks ever calls its "
            "first loadAd(). Retries in onAdLoadFailed and reloads in onAdHidden or "
            "onAdDisplayFailed only run after a load, so they do not count.",
            "A first load is called from app code, e.g. from the initialization callback.",
            _AD_FORMAT_SUBJECT,
        ),
    ),
    Rule(
        "MAX-AD-DELEGATE-MISSING",
        "high",
        "Ad delegate or listener never set",
        RuleText(
            "An ad object never gets its delegate set (delegate = ... before loading).",
            "The delegate is set on that object.",
            _AD_FORMAT_SUBJECT,
        ),
        RuleText(
            "An ad object never gets its listener set (setListener(...) before loading).",
            "The listener is set on that object.",
            _AD_FORMAT_SUBJECT,
        ),
    ),
    Rule(
        "MAX-AD-RELOAD-MISSING",
        "medium",
        "Full-screen ad not reloaded after a failure or after it is shown",
        RuleText(
            "A full-screen ad (interstitial, rewarded, app open) does not load again in one of: "
            "didFailToLoadAd (retry, ideally with backoff), didFail(toDisplay:) or didHide. Report "
            "one finding per format, naming the callbacks missing a reload.",
            "Each of those callbacks reloads, directly or through a helper. Banners and MRECs "
            "refresh automatically: never report them.",
            "'<format>:<callbacks>', e.g. 'interstitial:didHide'",
        ),
        RuleText(
            "A full-screen ad (interstitial, rewarded, app open) does not load again in one of: "
            "onAdLoadFailed (retry, ideally with backoff), onAdDisplayFailed or onAdHidden. Report "
            "one finding per format, naming the callbacks missing a reload.",
            "Each of those callbacks reloads, directly or through a helper. Banners and MRECs "
            "refresh automatically: never report them.",
            "'<format>:<callbacks>', e.g. 'interstitial:onAdHidden'",
        ),
    ),
    Rule(
        "MAX-LOAD-BEFORE-INIT",
        "medium",
        "Ad loaded before the SDK is initialized",
        RuleText(
            "An ad load or show call is reachable before the SDK initialization callback fires.",
            "Loads happen only from the initialization callback or code that runs after it, or the "
            "call goes through an ad object that only exists after initialization (e.g. created in "
            "the callback and reached through an optional, so the call does nothing before).",
            "ad format or method name",
        ),
        RuleText(
            "An ad load or show call is reachable before the SDK initialization callback fires.",
            "Loads happen only from the initialization callback or code that runs after it, or the "
            "call goes through an ad object that only exists after initialization (e.g. created in "
            "the callback, behind a null check, so the call does nothing before).",
            "ad format or method name",
        ),
    ),
    Rule(
        "MAX-AD-SHOW-MISSING",
        "high",
        "Ad loaded but never shown",
        RuleText(
            "A full-screen ad (interstitial, rewarded, app open) is loaded but app code never "
            "shows it: showAd is never called, or only "
            "from code that nothing calls.",
            "showAd is reachable from app code, e.g. a game event or a screen transition. "
            "Banners and MRECs show without showAd: never report them.",
            _AD_FORMAT_SUBJECT,
        ),
        RuleText(
            "A full-screen ad (interstitial, rewarded, app open) is loaded but app code never "
            "shows it: showAd is never called, or only "
            "from code that nothing calls (e.g. an ads service that is never registered with the "
            "code that decides when to show it).",
            "showAd is reachable from app code, e.g. a game event or a screen transition. "
            "Banners and MRECs show without showAd: never report them.",
            _AD_FORMAT_SUBJECT,
        ),
    ),
    Rule(
        "MAX-DUPLICATE-AD-UNIT",
        "medium",
        "Several ad objects on one ad unit ID",
        _DUPLICATE_AD_UNIT,
        _DUPLICATE_AD_UNIT,
    ),
    Rule(
        "MAX-STALE-ACTIVITY",
        "medium",
        "Ads shown in an Activity that may be gone",
        None,
        RuleText(
            "An object that outlives Activities (a singleton, a static field, an "
            "Application-scoped service) keeps an Activity it was given earlier and passes it to "
            "showAd, so ads show in, and keep alive, an Activity that may have been destroyed "
            "(e.g. after a rotation or when the launcher is recreated).",
            "The Activity is looked up when showing (e.g. the current foreground Activity), or the "
            "object holding it lives no longer than that Activity.",
            "'activity'",
        ),
    ),
    # --- Networks ---
    Rule(
        "MAX-NETWORK-MISSING",
        "medium",
        "Baseline mediation adapter missing",
        RuleText(
            "The Podfile (or robovm.xml) lacks a baseline mediation adapter: "
            "AppLovinMediationGoogleAdapter "
            "(Google AdMob) or AppLovinMediationUnityAdsAdapter (Unity Ads). One finding per "
            "missing adapter.",
            "Both adapters are declared. Never claim revenue impact.",
            "'Google' or 'UnityAds'",
        ),
        RuleText(
            "The Gradle dependencies lack a baseline mediation adapter: "
            "com.applovin.mediation:google-adapter (Google AdMob) or "
            "com.applovin.mediation:unityads-adapter (Unity Ads). One finding per missing adapter.",
            "Both adapters are declared. Never claim revenue impact.",
            "'Google' or 'UnityAds'",
        ),
        policy="every app needs the Google AdMob and the Unity Ads mediation adapters.",
    ),
    # --- Privacy ---
    Rule(
        "MAX-CMP-MISSING",
        "medium",
        "No consent flow",
        RuleText(
            "No consent flow shows the ATT prompt: AppLovin's Terms and Privacy Policy flow is not "
            "enabled (termsAndPrivacyPolicyFlowSettings.isEnabled in code, or ConsentFlowEnabled "
            "in AppLovin-Settings.plist) and there is no other CMP (e.g. Google UMP: "
            "UMPConsentInformation) or ATTrackingManager.requestTrackingAuthorization call. Also "
            "report when such a flow exists but the app's Info.plist lacks "
            "NSUserTrackingUsageDescription.",
            "A flow is present and NSUserTrackingUsageDescription is set. Do not give legal "
            "opinions.",
            "'consent flow' or 'NSUserTrackingUsageDescription'",
        ),
        RuleText(
            "No consent flow: AppLovin's Terms and Privacy Policy flow is not enabled "
            "(getTermsAndPrivacyPolicyFlowSettings().setEnabled(true) before initialization) and "
            "there is no other CMP (e.g. Google UMP: UserMessagingPlatform). A CMP dependency "
            "that is never called does not count.",
            "A flow is present. Do not give legal opinions.",
            "'consent flow'",
        ),
        policy="every app needs a consent flow, whichever regions it ships in.",
    ),
    # --- The MAX account ---
    Rule(
        "MAX-AD-UNIT-MISMATCH",
        "high",
        "Ad unit ID does not match the MAX account",
        _AD_UNIT_MISMATCH,
        _AD_UNIT_MISMATCH,
    ),
    Rule(
        "MAX-ADMOB-APP-ID-MISMATCH",
        "high",
        "AdMob app ID differs from the MAX account's",
        RuleText(
            "The app's Info.plist sets GADApplicationIdentifier to another value than the AdMob "
            "app ID the MAX account has for this app (Google's sample app ID included).",
            f"{_NO_ACCOUNT}, or the account has no AdMob app ID for the app, or the Info.plist "
            "sets none (that is MAX-ADMOB-APP-ID-MISSING), or the values are equal.",
            "Info.plist path",
        ),
        RuleText(
            "An AndroidManifest.xml sets the com.google.android.gms.ads.APPLICATION_ID meta-data "
            "to another value than the AdMob app ID the MAX account has for this app (Google's "
            "sample app ID included).",
            f"{_NO_ACCOUNT}, or the account has no AdMob app ID for the app, or the value comes "
            "from a manifest placeholder the repository does not contain, or no manifest sets "
            "one (that is MAX-ADMOB-APP-ID-MISSING), or the values are equal.",
            "AndroidManifest.xml path",
        ),
    ),
    Rule(
        "MAX-SDK-KEY-MISMATCH",
        "high",
        "SDK key is not the MAX account's",
        _SDK_KEY_MISMATCH,
        _SDK_KEY_MISMATCH,
    ),
    Rule(
        "MAX-NETWORK-NOT-INTEGRATED",
        "medium",
        "Network enabled in the MAX account has no adapter",
        _NETWORK_NOT_INTEGRATED,
        _NETWORK_NOT_INTEGRATED,
    ),
    Rule(
        "MAX-NETWORK-NOT-ENABLED",
        "medium",
        "Adapter for a network the MAX account does not enable",
        _NETWORK_NOT_ENABLED,
        _NETWORK_NOT_ENABLED,
    ),
    # --- Anything else ---
    Rule("MAX-OTHER", "low", "Other MAX defect", _OTHER, _OTHER),
)


def render_rule_catalog(platforms: tuple[Platform, ...]) -> str:
    """
    The catalog for one platform, or for several with each rule's wording per platform.
    """
    if len(platforms) == 1:
        [platform] = platforms
        return "\n".join(
            _render_text(f"- {rule.rule_id} (default severity {rule.severity})", text, "  ")
            for rule in RULES
            if (text := rule.text(platform)) is not None
        )
    entries = []
    for rule in RULES:
        texts = [(p, t) for p in platforms if (t := rule.text(p)) is not None]
        if not texts:
            continue
        header = f"- {rule.rule_id} (default severity {rule.severity})"
        if len(texts) == 1:
            platform, text = texts[0]
            entries.append(_render_text(f"{header}, {PLATFORM_NAMES[platform]} only", text, "  "))
        elif all(t == texts[0][1] for _, t in texts):
            entries.append(_render_text(header, texts[0][1], "  "))
        else:
            parts = [header] + [
                _render_text(f"  {PLATFORM_NAMES[p]}:", t, "    ") for p, t in texts
            ]
            entries.append("\n".join(parts))
    return "\n".join(entries)


def render_rule_policies(ios_sdk: str, android_sdk: str) -> str:
    """
    Each rule's policy, for auditors given no rule descriptions.
    """
    return "\n".join(
        f"- {rule.rule_id}: {rule.policy.format(ios_sdk=ios_sdk, android_sdk=android_sdk)}"
        for rule in RULES
        if rule.policy is not None
    )


def render_rule_ids(platforms: tuple[Platform, ...], *, titles: bool = True) -> str:
    """
    Each rule id with its subject format (which the grader matches) and, with `titles`, its
    title; never when to report it.
    """
    lines = []
    for rule in RULES:
        texts = [(p, t) for p in platforms if (t := rule.text(p)) is not None]
        if not texts:
            continue
        # Without examples, which name platform APIs (e.g. 'interstitial:didHide')
        subjects = {p: t.subject.split(", e.g.")[0] for p, t in texts}
        if len(set(subjects.values())) == 1:
            subject = next(iter(subjects.values()))
        else:
            subject = " or ".join(f"{s} ({PLATFORM_NAMES[p]})" for p, s in subjects.items())
        only = f", {PLATFORM_NAMES[texts[0][0]]} only" if len(texts) < len(platforms) else ""
        title = f"{rule.title}{only}. " if titles else (f"{only[2:]}. " if only else "")
        lines.append(f"- {rule.rule_id}: {title}subject: {subject}")
    return "\n".join(lines)


def _render_text(header: str, text: RuleText, indent: str) -> str:
    return (
        f"{header}\n"
        f"{indent}Report when: {text.report_when}\n"
        f"{indent}Do not report when: {text.do_not_report_when}\n"
        f"{indent}subject: {text.subject}"
    )
