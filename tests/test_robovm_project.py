from __future__ import annotations

from pathlib import Path

import pytest

from adtech_agents.config import Config
from adtech_agents.reference_data import load_reference_data
from adtech_agents.schemas import AndroidProjectInfo, GradleDependency, IosProjectInfo
from adtech_agents.tools.inspect_app_project import UnsupportedProjectError, inspect_app_project
from adtech_agents.tools.robovm_project import NATIVE_SDK, SDK_BINDING
from tests.conftest import REFERENCE_DATA, MakeRepo

SNAPSHOT = load_reference_data(REFERENCE_DATA)
ROBOVM_XML = """\
<config>
    <iosInfoPList>Info.plist.xml</iosInfoPList>
    <frameworkPaths>
        <path>libs</path>
    </frameworkPaths>
    <frameworks>
        <framework>UIKit</framework>
{frameworks}
    </frameworks>
</config>
"""
INFO_PLIST = """\
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0">
<dict>
    <key>CFBundleIdentifier</key>
    <string>${{app.id}}</string>
{keys}
</dict>
</plist>
"""
FRAMEWORKS = """\
        <framework>AppLovinSDK</framework>
        <framework>AppLovinMediationGoogleAdapter</framework>"""
SDK_KEY = "    <key>AppLovinSdkKey</key>\n    <string>${applovin.sdk.key}</string>"


def _module(dependency: str, frameworks: str = FRAMEWORKS, keys: str = SDK_KEY) -> dict[str, str]:
    return {
        "ios/build.gradle": f"dependencies {{\n    implementation {dependency}\n}}\n",
        "ios/robovm.xml": ROBOVM_XML.format(frameworks=frameworks),
        "ios/Info.plist.xml": INFO_PLIST.format(keys=keys),
        "ios/src/Launcher.java": "class Launcher {}\n",
    }


def _ios(root: Path) -> IosProjectInfo:
    [project] = inspect_app_project(root, Config(), SNAPSHOT)
    assert isinstance(project, IosProjectInfo)
    return project


def test_module_with_binding(make_repo: MakeRepo) -> None:
    info = _ios(make_repo(_module(f'"{SDK_BINDING}:{SNAPSHOT.latest_sdk_version}.0"')))
    assert info.robovm
    assert info.dependency_files == ["ios/build.gradle", "ios/robovm.xml"]
    binding, *frameworks = info.dependencies
    assert isinstance(binding, GradleDependency)
    assert (binding.name, binding.source_file, binding.line) == (SDK_BINDING, "ios/build.gradle", 2)
    assert binding.allows_latest_version is True
    assert [(d.name, d.version, d.line) for d in frameworks] == [
        ("AppLovinSDK", None, 8),
        ("AppLovinMediationGoogleAdapter", None, 9),
    ]
    [plist] = info.info_plists
    assert plist.path == "ios/Info.plist.xml"
    assert plist.sdk_key_present  # a RoboVM property, filled in at build time
    assert not plist.admob_app_id_present
    assert plist.missing_applovin_skadnetwork_ids == SNAPSHOT.skadnetwork_ids


@pytest.mark.parametrize(
    ("version", "properties", "allows"),
    [
        ("13.6.4.0", "", False),
        ("$altpodsVersion", "altpodsVersion=13.6.4.0\n", False),
        ("${altpodsVersion}", "", None),  # unresolved
        ("1.56.0", "", None),  # older bindings do not encode the SDK version
    ],
)
def test_binding_version(
    make_repo: MakeRepo, version: str, properties: str, allows: bool | None
) -> None:
    files = _module(f'"{SDK_BINDING}:{version}"')
    if properties:
        files["gradle.properties"] = properties
    [binding] = [d for d in _ios(make_repo(files)).dependencies if d.name == SDK_BINDING]
    assert binding.version == version
    assert binding.allows_latest_version is allows


NATIVE_URL = "https://artifacts.applovin.com/ios/com/applovin/applovin-sdk/applovin-ios-sdk-{}.zip"


@pytest.mark.parametrize(
    ("native", "allows"), [(SNAPSHOT.latest_sdk_version, True), ("13.6.4", False)]
)
def test_native_download_decides_sdk_version(
    make_repo: MakeRepo, native: str, allows: bool
) -> None:
    files = _module(f'"{SDK_BINDING}:13.6.4.0"')
    files["ios/build.gradle"] += f'def maxFrameworks = [\n    "{NATIVE_URL.format(native)}",\n]\n'
    dependencies = _ios(make_repo(files)).dependencies
    [binding] = [d for d in dependencies if d.name == SDK_BINDING]
    assert binding.allows_latest_version is None
    [download] = [
        d for d in dependencies if d.source_file == "ios/build.gradle" and d is not binding
    ]
    assert (download.name, download.version, download.line) == (NATIVE_SDK, native, 5)
    assert download.allows_latest_version is allows


def test_framework_without_binding_counts(make_repo: MakeRepo) -> None:
    info = _ios(make_repo(_module('"com.example:other:1.0"')))
    assert [d.name for d in info.dependencies] == ["AppLovinSDK", "AppLovinMediationGoogleAdapter"]


def test_module_without_max_is_not_ios(make_repo: MakeRepo) -> None:
    files = _module('"com.example:other:1.0"', frameworks="", keys="")
    with pytest.raises(UnsupportedProjectError, match="not an iOS or Android project"):
        inspect_app_project(make_repo(files), Config(), SNAPSHOT)


def test_commented_out_binding_does_not_count(make_repo: MakeRepo) -> None:
    files = _module(f'"com.example:other:1.0"\n    // implementation "{SDK_BINDING}:13.7.0.0"', "")
    with pytest.raises(UnsupportedProjectError):
        inspect_app_project(make_repo(files), Config(), SNAPSHOT)


def test_with_android_module(make_repo: MakeRepo) -> None:
    files = {
        **_module(f'"{SDK_BINDING}:13.7.0.0"'),
        "android/build.gradle": "dependencies {}\n",
        "android/AndroidManifest.xml": "<manifest><application/></manifest>\n",
    }
    ios, android = inspect_app_project(make_repo(files), Config(), SNAPSHOT)
    assert isinstance(ios, IosProjectInfo) and ios.robovm
    assert isinstance(android, AndroidProjectInfo) and android.dependencies == []
