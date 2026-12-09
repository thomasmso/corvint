"""
Typed data shared by the tools, the agent, the audit and the evals.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from adtech_agents.rules import RuleId, Severity

VerificationStatus = Literal["evidence_verified", "requires_manual_review"]


class Dependency(BaseModel):
    name: str
    """
    CocoaPods pod, or Maven `group:artifact` for Gradle.
    """
    version: str | None
    """
    Exactly as written in the file; `None` when the file does not state one.
    """
    source_file: str
    line: int | None
    allows_latest_version: bool | None = None
    """
    Whether the declared version admits the project info's `latest_sdk_version`. Only checked
    for the AppLovin SDK itself; `None` when not checked or the version cannot be parsed.
    """


class GradleDependency(Dependency):
    resolved_version: str | None
    """
    The version after looking up a variable (`$applovinSdkVersion` from an `ext` block or
    `gradle.properties`, or a version catalog entry); the declared version when it is a literal;
    `None` if it could not be resolved.
    """


class InfoPlist(BaseModel):
    path: str
    sdk_key_present: bool
    """
    Non-empty `AppLovinSdkKey`.
    """
    tracking_usage_description_present: bool
    """
    Non-empty `NSUserTrackingUsageDescription`.
    """
    admob_app_id_present: bool
    """
    Non-empty `GADApplicationIdentifier`.
    """
    skadnetwork_id_count: int
    missing_applovin_skadnetwork_ids: list[str]


class IosProjectInfo(BaseModel):
    platform: Literal["ios"] = "ios"
    dependency_files: list[str]
    """
    `Podfile` paths, or for RoboVM the module's Gradle build and `robovm.xml`.
    """
    dependencies: list[GradleDependency | Dependency]
    """
    Pods; for RoboVM the robopods-applovinsdk-ios binding (a Gradle dependency), the native
    AppLovinSDK download in the Gradle build if there is one, and the AppLovin frameworks
    `robovm.xml` links, which have no version. The download's `allows_latest_version` compares
    the native version; without a download, the binding's compares the AppLovinSDK version it
    wraps.
    """
    info_plists: list[InfoPlist]
    latest_sdk_version: str
    """
    Newest published `AppLovinSDK` (reference data fetched by our code, not from the repo).
    """
    robovm: bool = False
    """
    A Java app built with RoboVM, calling MAX through the robopods-applovinsdk-ios bindings.
    """


class AndroidManifest(BaseModel):
    path: str
    admob_app_id_present: bool
    """
    Non-empty `com.google.android.gms.ads.APPLICATION_ID` meta-data (a placeholder counts).
    """
    sdk_key_present: bool
    """
    Non-empty `applovin.sdk.key` meta-data.
    """


class BuildConfigField(BaseModel):
    """
    A `buildConfigField` whose value is computed when Gradle runs (e.g. read from a Gradle
    property in `~/.gradle/gradle.properties` or passed with `-P`), so the repository does not
    contain it.
    """

    name: str
    source_file: str
    line: int


class AndroidProjectInfo(BaseModel):
    platform: Literal["android"] = "android"
    dependency_files: list[str]
    """
    Gradle build files, `gradle.properties` and version catalogs.
    """
    dependencies: list[GradleDependency]
    """
    `com.applovin` dependencies (the SDK and mediation adapters).
    """
    manifests: list[AndroidManifest]
    computed_build_config_fields: list[BuildConfigField]
    latest_sdk_version: str
    """
    Newest published `com.applovin:applovin-sdk` (reference data fetched by our code).
    """


ProjectInfo = IosProjectInfo | AndroidProjectInfo


# Finding and Evidence double as the agent's structured output, so every field is required
# (nullable where optional) to stay compatible with strict JSON schemas.


class Evidence(BaseModel):
    file_path: str
    line_start: int | None
    line_end: int | None
    description: str


class Finding(BaseModel):
    rule_id: RuleId
    subject: str | None
    title: str
    severity: Severity
    description: str
    evidence: list[Evidence]
    recommendation: str
    verification_status: VerificationStatus


class AgentOutput(BaseModel):
    summary: str
    findings: list[Finding]


class RejectedFinding(BaseModel):
    rule_id: str
    title: str
    reasons: list[str]


class AuditReport(BaseModel):
    summary: str
    findings: list[Finding]
    rejected_findings: list[RejectedFinding]


class FixedFinding(BaseModel):
    rule_id: str
    change: str
    """
    What was changed, e.g. "set the mediation provider to MAX in AndroidAds.java".
    """


class FixReport(BaseModel):
    """
    The integration agent's account of its edits.
    """

    summary: str
    fixed: list[FixedFinding]
    not_fixed: list[str]
    """
    Each finding left alone, with why (e.g. "MAX-NETWORK-NOT-ENABLED: an account change").
    """


class AccountFact(BaseModel):
    tool: str
    """
    The AdMon tool that returned it, e.g. `get_ad_unit`.
    """
    object_id: str | None
    """
    The app or ad unit ID it is about, or `None` for the account itself.
    """
    fact: str


class AdMonAnswer(BaseModel):
    answer: str
    verdict: Literal["true", "false", "unknown"] | None
    """
    Set when asked to check a claim; `None` for a plain question.
    """
    facts: list[AccountFact]
