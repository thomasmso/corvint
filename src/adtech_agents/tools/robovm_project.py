"""
Project inspection for iOS apps written in Java and built with RoboVM (e.g. libGDX games), which
call the MAX SDK through the robopods-applovinsdk-ios Java bindings: the binding dependency and any
download of the native AppLovinSDK in the module's Gradle build, the AppLovin frameworks linked in
`robovm.xml`, and the Info.plist that `robovm.xml` names.

A RoboVM module only counts when it uses MAX: cross-platform games often keep one that nobody
ships, which is not an iOS app to audit.
"""

from __future__ import annotations

import re
from pathlib import Path, PurePosixPath

from adtech_agents.schemas import Dependency, GradleDependency
from adtech_agents.tools.android_project import (
    BUILD_FILE_NAMES,
    allows_version,
    lookup_variable,
    strip_comments,
)
from adtech_agents.tools.code_search import read_text

ROBOVM_CONFIG = "robovm.xml"
SDK_BINDING = "io.github.dkimitsa.robovm:robopods-applovinsdk-ios"

_BINDING_RE = re.compile(rf"""(['"]){re.escape(SDK_BINDING)}(?::([^'"@]*))?\1""")
_VARIABLE_RE = re.compile(r"""^\$\{?(?:\w+\.)*(\w+)\}?$""")
_FRAMEWORK_RE = re.compile(r"<framework>\s*(AppLovin[\w-]*)\s*</framework>")
_INFO_PLIST_RE = re.compile(r"<iosInfoPList>\s*([^<]+?)\s*</iosInfoPList>")
# Binding 13.7.0.0 wraps AppLovinSDK 13.7.0; older bindings (1.46.0-1.56.0) have no such rule
_BINDING_VERSION_RE = re.compile(r"^(1[3-9]|[2-9]\d)\.(\d+)\.(\d+)\.\d+$")
# AppLovin's download of the native framework, for apps that fetch it in the build instead of
# through CocoaPods; the binding can lag it by a patch release
_NATIVE_SDK_RE = re.compile(r"applovin-ios-sdk-(\d+(?:\.\d+)+)\.zip")
NATIVE_SDK = "AppLovinSDK"


def robovm_modules(root: Path, files: list[str]) -> list[str]:
    """
    Directories (repo-relative, "" for the root) holding a `robovm.xml` whose module uses MAX:
    its Gradle build declares the binding or `robovm.xml` links an AppLovin framework.
    """
    modules = []
    for file in files:
        path = PurePosixPath(file)
        if path.name != ROBOVM_CONFIG:
            continue
        directory = "" if str(path.parent) == "." else str(path.parent)
        config = read_text(root / file) or ""
        build_files = [root / directory / name for name in sorted(BUILD_FILE_NAMES)]
        if _FRAMEWORK_RE.search(config) or any(
            _BINDING_RE.search(strip_comments(read_text(f) or "")) for f in build_files
        ):
            modules.append(directory)
    return modules


def inspect_robovm_module(
    root: Path, files: list[str], directory: str, latest_sdk_version: str
) -> tuple[list[str], list[Dependency], list[str]]:
    """
    `(dependency files, dependencies, Info.plist paths)` of the RoboVM module in `directory`.
    The binding's version is resolved like an Android dependency's. When the build downloads the
    native AppLovinSDK, that download is listed with its version and decides
    `allows_latest_version`; otherwise the binding's does, from the AppLovinSDK version it wraps.
    """
    prefix = f"{directory}/" if directory else ""
    build_files = [
        f"{prefix}{name}" for name in sorted(BUILD_FILE_NAMES) if f"{prefix}{name}" in files
    ]
    gradle_files = [f for f in files if PurePosixPath(f).name in BUILD_FILE_NAMES]
    property_files = [f for f in files if PurePosixPath(f).name == "gradle.properties"]
    contents = {f: strip_comments(read_text(root / f) or "") for f in gradle_files}
    properties = {f: read_text(root / f) or "" for f in property_files}

    native: list[Dependency] = [
        Dependency(
            name=NATIVE_SDK,
            version=match.group(1),
            source_file=file,
            line=number,
            allows_latest_version=allows_version(match.group(1), latest_sdk_version),
        )
        for file in build_files
        for number, line in enumerate(contents[file].splitlines(), start=1)
        if (match := _NATIVE_SDK_RE.search(line))
    ]
    dependencies: list[Dependency] = []
    for file in build_files:
        for number, line in enumerate(contents[file].splitlines(), start=1):
            match = _BINDING_RE.search(line)
            if not match:
                continue
            version = match.group(2) or None
            resolved = version
            if version is not None and "$" in version:
                variable = _VARIABLE_RE.match(version)
                resolved = (
                    lookup_variable(variable.group(1), contents, properties) if variable else None
                )
            sdk_version = _wrapped_sdk_version(resolved)
            dependencies.append(
                GradleDependency(
                    name=SDK_BINDING,
                    version=version,
                    source_file=file,
                    line=number,
                    resolved_version=resolved,
                    allows_latest_version=(
                        allows_version(sdk_version, latest_sdk_version)
                        if sdk_version and not native
                        else None
                    ),
                )
            )
    dependencies.extend(native)

    config_file = f"{prefix}{ROBOVM_CONFIG}"
    info_plists: list[str] = []
    for number, line in enumerate((read_text(root / config_file) or "").splitlines(), start=1):
        if framework := _FRAMEWORK_RE.search(line):
            dependencies.append(
                Dependency(
                    name=framework.group(1), version=None, source_file=config_file, line=number
                )
            )
        if plist := _INFO_PLIST_RE.search(line):
            info_plists.append(f"{prefix}{plist.group(1)}")
    return [*build_files, config_file], dependencies, info_plists


def _wrapped_sdk_version(binding_version: str | None) -> str | None:
    match = _BINDING_VERSION_RE.match(binding_version or "")
    return ".".join(match.groups()) if match else None
