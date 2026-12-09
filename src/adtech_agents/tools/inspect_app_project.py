"""
Project inspection, run by our code before the auditor starts: which platforms the repository
is (iOS, Android or both), and per platform the facts the auditor gets from `inspect_app_project`.

iOS: Podfiles and their AppLovin MAX CocoaPods dependencies, and the AppLovin-relevant keys of each
`Info.plist`; for Java apps built with RoboVM, see `robovm_project`. Android: see
`android_project`. Versions are the constraints exactly as written and
never inferred. The newest SDK versions and AppLovin's SKAdNetwork IDs come from `ReferenceData`,
not from the repository.
"""

from __future__ import annotations

import json
import plistlib
import re
from pathlib import Path, PurePosixPath
from typing import Any

from agents import FunctionTool, RunContextWrapper, function_tool

from adtech_agents.config import Config
from adtech_agents.reference_data import ReferenceData, version_key
from adtech_agents.rules import Platform
from adtech_agents.schemas import Dependency, InfoPlist, IosProjectInfo, ProjectInfo
from adtech_agents.tools.android_project import inspect_android_project, is_android_project
from adtech_agents.tools.code_search import iter_files, read_text
from adtech_agents.tools.common import AuditContext, tool_error
from adtech_agents.tools.robovm_project import inspect_robovm_module, robovm_modules

UNITY_PROJECT_MARKER = "ProjectSettings/ProjectVersion.txt"
SDK_POD = "AppLovinSDK"

POD_RE = re.compile(r"""^\s*pod\s+['"]([^'"]+)['"](.*)$""")
POD_VERSION_RE = re.compile(r""",\s*['"]([^'"]+)['"]""")
_CONSTRAINT_RE = re.compile(r"^(~>|>=|<=|!=|=|>|<)?\s*(\d+(?:\.\d+)*)$")

TOOL_DESCRIPTIONS: dict[Platform, str] = {
    "ios": (
        "Detected platform; Podfile paths and AppLovin pods (version constraints exactly as "
        "written, and for AppLovinSDK whether the constraint allows latest_sdk_version), or for "
        "RoboVM apps (robovm true) the robopods-applovinsdk-ios binding and any native "
        "AppLovinSDK download in the Gradle build and the AppLovin frameworks robovm.xml links; "
        "and per "
        "Info.plist whether AppLovinSdkKey, NSUserTrackingUsageDescription and "
        "GADApplicationIdentifier are set, how many SKAdNetwork IDs it lists and which of "
        "AppLovin's are missing. Call this first."
    ),
    "android": (
        "Detected platform; Gradle files and com.applovin dependencies (versions exactly as "
        "written, resolved_version when declared through a variable or version catalog, and for "
        "com.applovin:applovin-sdk whether it allows latest_sdk_version); per AndroidManifest.xml "
        "whether the AdMob APPLICATION_ID and applovin.sdk.key meta-data are set; and the "
        "buildConfigFields whose values are computed when Gradle runs, so the repository does not "
        "contain them. Call this first."
    ),
}


class UnsupportedProjectError(Exception):
    """
    The project cannot be audited reliably, so the run stops before the model is called.
    """


def build_inspect_app_project_tool(platforms: tuple[Platform, ...]) -> FunctionTool:
    """
    The `inspect_app_project` tool, described for `platforms`. With one project it returns that
    project's info, with several a JSON list of them.
    """

    def inspect_app_project_tool(ctx: RunContextWrapper[AuditContext]) -> str:
        projects = ctx.context.projects
        if len(projects) == 1:
            return projects[0].model_dump_json()
        return json.dumps([project.model_dump(mode="json") for project in projects])

    description = (
        TOOL_DESCRIPTIONS[platforms[0]]
        if len(platforms) == 1
        else " ".join(f"{p}: {TOOL_DESCRIPTIONS[p]}" for p in platforms)
    )
    return function_tool(
        inspect_app_project_tool,
        name_override="inspect_app_project",
        description_override=description,
        failure_error_function=tool_error,
    )


def inspect_app_project(root: Path, config: Config, reference: ReferenceData) -> list[ProjectInfo]:
    """
    One `ProjectInfo` per platform the repository is, iOS first.
    """
    files: list[str] = []
    for file in iter_files(root):  # iter_files filters out Pods/ and build output, etc
        if len(files) == config.MAX_FILES:
            raise UnsupportedProjectError(
                f"{root} has more than {config.MAX_FILES} files (excluding build output)"
            )
        files.append(file)

    # Cross-platform engines and frameworks use their own MAX plugins: not supported in V1
    if UNITY_PROJECT_MARKER in files:
        raise UnsupportedProjectError(
            f"{root} is a Unity project; only native iOS and Android apps are supported"
        )
    if "pubspec.yaml" in files:
        raise UnsupportedProjectError(
            f"{root} is a Flutter project; only native iOS and Android apps are supported"
        )
    if "package.json" in files and '"react-native"' in (read_text(root / "package.json") or ""):
        raise UnsupportedProjectError(
            f"{root} is a React Native project; only native iOS and Android apps are supported"
        )

    projects: list[ProjectInfo] = []
    if any(PurePosixPath(f).name == "Podfile" or ".xcodeproj/" in f for f in files):
        projects.append(inspect_ios_project(root, files, reference))
    elif modules := robovm_modules(root, files):
        projects.append(inspect_robovm_project(root, files, modules, reference))
    if is_android_project(files):
        projects.append(inspect_android_project(root, files, reference.latest_android_sdk_version))
    if not projects:
        raise UnsupportedProjectError(f"{root} is not an iOS or Android project")
    return projects


def inspect_ios_project(root: Path, files: list[str], reference: ReferenceData) -> IosProjectInfo:
    dependency_files: list[str] = []
    dependencies: list[Dependency] = []
    info_plists: list[InfoPlist] = []
    for file in files:
        name = PurePosixPath(file).name
        if name == "Podfile":  # Support Podfile for now, SPM later
            dependency_files.append(file)
            content = read_text(root / file) or ""
            dependencies.extend(_parse_podfile(file, content, reference.latest_sdk_version))
        elif name == "Info.plist":
            info_plist = _parse_info_plist(root, file, reference.skadnetwork_ids)
            if info_plist is not None:
                info_plists.append(info_plist)

    return IosProjectInfo(
        dependency_files=dependency_files,
        dependencies=dependencies,
        info_plists=info_plists,
        latest_sdk_version=reference.latest_sdk_version,
    )


def inspect_robovm_project(
    root: Path, files: list[str], modules: list[str], reference: ReferenceData
) -> IosProjectInfo:
    dependency_files: list[str] = []
    dependencies: list[Dependency] = []
    info_plists: list[InfoPlist] = []
    for module in modules:
        module_files, module_dependencies, plist_paths = inspect_robovm_module(
            root, files, module, reference.latest_sdk_version
        )
        dependency_files.extend(module_files)
        dependencies.extend(module_dependencies)
        for path in plist_paths:
            info_plist = _parse_info_plist(root, path, reference.skadnetwork_ids)
            if info_plist is not None:
                info_plists.append(info_plist)

    return IosProjectInfo(
        dependency_files=dependency_files,
        dependencies=dependencies,
        info_plists=info_plists,
        latest_sdk_version=reference.latest_sdk_version,
        robovm=True,
    )


def _parse_podfile(file: str, content: str, latest_sdk_version: str) -> list[Dependency]:
    deps = []
    for number, line in enumerate(content.splitlines(), start=1):
        match = POD_RE.match(line.split("#", 1)[0])
        if not match or not match.group(1).startswith("AppLovin"):
            continue

        # Parse out the AppLovin SDK or adapter version constraint
        # (e.g. '13.6.4', '~> 13.6', '>= 13.6.4', '')
        name = match.group(1)  # e.g. 'AppLovinSDK', 'AppLovinMediationUnityAdsAdapter'
        constraints = POD_VERSION_RE.findall(match.group(2))
        deps.append(
            Dependency(
                name=name,
                version=", ".join(constraints) or None,
                source_file=file,
                line=number,
                allows_latest_version=(
                    allows_version(constraints, latest_sdk_version) if name == SDK_POD else None
                ),
            )
        )

    return deps


def allows_version(constraints: list[str], version: str) -> bool | None:
    """
    Whether CocoaPods constraints such as `["~> 13.6"]` admit `version`; `None` if any
    constraint cannot be parsed. No constraint admits every version.
    """
    target = version_key(version)
    for constraint in constraints:
        match = _CONSTRAINT_RE.match(constraint.strip())
        if not match:
            return None
        operator, bound = match.group(1) or "=", version_key(match.group(2))
        if not _satisfies(target, operator, bound):
            return False
    return True


def _satisfies(version: tuple[int, ...], operator: str, bound: tuple[int, ...]) -> bool:
    # Pad with zeros so 13.6 == 13.6.0
    width = max(len(version), len(bound))
    v, b = version + (0,) * (width - len(version)), bound + (0,) * (width - len(bound))
    match operator:
        case "=":
            return v == b
        case "!=":
            return v != b
        case ">":
            return v > b
        case "<":
            return v < b
        case ">=":
            return v >= b
        case "<=":
            return v <= b
        case _:  # "~> 13.6" means >= 13.6 and < 14; "~> 13.6.4" means >= 13.6.4 and < 13.7
            upper = (*bound[:-2], bound[-2] + 1) if len(bound) > 1 else (bound[0] + 1,)
            upper += (0,) * (width - len(upper))
            return b <= v < upper


def _parse_info_plist(root: Path, file: str, applovin_ids: list[str]) -> InfoPlist | None:
    """
    `None` for unreadable or non-dictionary plists.
    """
    try:
        data: Any = plistlib.loads((root / file).read_bytes())
    except (OSError, plistlib.InvalidFileException, ValueError):
        return None
    if not isinstance(data, dict):
        return None

    listed: set[str] = set()
    for item in data.get("SKAdNetworkItems") or []:
        if isinstance(item, dict) and isinstance(item.get("SKAdNetworkIdentifier"), str):
            listed.add(item["SKAdNetworkIdentifier"].lower())

    return InfoPlist(
        path=file,
        sdk_key_present=bool(data.get("AppLovinSdkKey")),
        tracking_usage_description_present=bool(data.get("NSUserTrackingUsageDescription")),
        admob_app_id_present=bool(data.get("GADApplicationIdentifier")),
        skadnetwork_id_count=len(listed),
        missing_applovin_skadnetwork_ids=[i for i in applovin_ids if i not in listed],
    )
