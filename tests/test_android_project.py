from __future__ import annotations

from pathlib import Path

import pytest

from adtech_agents.config import Config
from adtech_agents.reference_data import load_reference_data
from adtech_agents.schemas import AndroidProjectInfo, IosProjectInfo
from adtech_agents.tools.android_project import SDK_ARTIFACT, allows_version, strip_comments
from adtech_agents.tools.inspect_app_project import UnsupportedProjectError, inspect_app_project
from tests.conftest import FIXTURES, REFERENCE_DATA, MakeRepo
from tests.real_world.cases import find_case
from tests.real_world.gh_game_source_utils import checkout_case, is_cached

SNAPSHOT = load_reference_data(REFERENCE_DATA)
LATEST = SNAPSHOT.latest_android_sdk_version
MANIFEST = """\
<manifest xmlns:android="http://schemas.android.com/apk/res/android">
  <application>
    {meta}
  </application>
</manifest>
"""
ADMOB_META = (
    '<meta-data android:name="com.google.android.gms.ads.APPLICATION_ID" '
    'android:value="ca-app-pub-3940256099942544~3347511713"/>'
)


def _android(root: Path) -> AndroidProjectInfo:
    [project] = inspect_app_project(root, Config(), SNAPSHOT)
    assert isinstance(project, AndroidProjectInfo)
    return project


def _app(build_gradle: str, **files: str) -> dict[str, str]:
    return {
        "app/build.gradle": build_gradle,
        "app/src/main/AndroidManifest.xml": MANIFEST.format(meta=ADMOB_META),
        **files,
    }


def _versions(info: AndroidProjectInfo) -> dict[str, tuple[str | None, str | None]]:
    return {d.name: (d.version, d.resolved_version) for d in info.dependencies}


def test_literal_and_ext_versions(make_repo: MakeRepo) -> None:
    root = make_repo(
        _app(
            "dependencies {\n"
            f"    implementation 'com.applovin:applovin-sdk:{LATEST}'\n"
            '    implementation "com.applovin.mediation:google-adapter:$googleVersion"\n'
            "    // implementation 'com.applovin.mediation:unityads-adapter:4.0.0.0'\n"
            "    implementation 'com.google.android.ump:user-messaging-platform:4.0.0'\n"
            "}\n",
            **{"build.gradle": "ext {\n    googleVersion = '25.5.0.0'\n}\n"},
        )
    )
    info = _android(root)
    assert _versions(info) == {
        SDK_ARTIFACT: (LATEST, LATEST),
        "com.applovin.mediation:google-adapter": ("$googleVersion", "25.5.0.0"),
    }
    assert [d.allows_latest_version for d in info.dependencies] == [True, None]
    assert info.manifests[0].admob_app_id_present
    assert not info.manifests[0].sdk_key_present


def test_kotlin_dsl_gradle_properties_and_map_notation(make_repo: MakeRepo) -> None:
    root = make_repo(
        {
            "app/build.gradle.kts": (
                'val unityVersion = "4.22.0.0"\n'
                "dependencies {\n"
                '    implementation("com.applovin:applovin-sdk:${property("x")}")\n'
                '    implementation("com.applovin:applovin-sdk:${applovinVersion}")\n'
                '    implementation("com.applovin.mediation:unityads-adapter:$unityVersion")\n'
                "}\n"
            ),
            "gradle.properties": "applovinVersion=13.6.4\norg.gradle.jvmargs=-Xmx2g\n",
            "legacy/build.gradle": (
                "dependencies {\n"
                "    debugImplementation group: 'com.applovin.mediation', "
                "name: 'google-adapter', version: '25.5.0.0'\n"
                "}\n"
            ),
            "app/src/main/AndroidManifest.xml": MANIFEST.format(meta=""),
        }
    )
    info = _android(root)
    sdk_unparsed, sdk, unity, google = info.dependencies
    assert (sdk_unparsed.resolved_version, sdk_unparsed.allows_latest_version) == (None, None)
    assert (sdk.version, sdk.resolved_version, sdk.allows_latest_version) == (
        "${applovinVersion}",
        "13.6.4",
        False,
    )
    assert unity.resolved_version == "4.22.0.0"
    assert (google.name, google.version, google.source_file) == (
        "com.applovin.mediation:google-adapter",
        "25.5.0.0",
        "legacy/build.gradle",
    )
    assert not info.manifests[0].admob_app_id_present


def test_version_catalog_libraries_and_bundles(make_repo: MakeRepo) -> None:
    catalog = (
        "[versions]\n"
        'applovin = "13.6.4"\n'
        "[libraries]\n"
        'applovin-sdk = { module = "com.applovin:applovin-sdk", version.ref = "applovin" }\n'
        'google-adapter = { group = "com.applovin.mediation", name = "google-adapter", '
        'version = "25.5.0.0" }\n'
        'unity_adapter = "com.applovin.mediation:unityads-adapter:4.22.0.0"\n'
        'gdx = "com.badlogicgames.gdx:gdx:1.13.0"\n'
        "[bundles]\n"
        'mediation = ["google-adapter", "unity_adapter", "gdx"]\n'
    )
    root = make_repo(
        _app(
            "dependencies {\n"
            "    implementation(libs.applovin.sdk)\n"
            "    implementation libs.bundles.mediation\n"
            "}\n",
            **{"gradle/libs.versions.toml": catalog},
        )
    )
    info = _android(root)
    assert _versions(info) == {
        SDK_ARTIFACT: (None, "13.6.4"),
        "com.applovin.mediation:google-adapter": (None, "25.5.0.0"),
        "com.applovin.mediation:unityads-adapter": (None, "4.22.0.0"),
    }
    assert info.dependencies[0].allows_latest_version is False
    assert "gradle/libs.versions.toml" in info.dependency_files


def test_ambiguous_variable_is_unresolved(make_repo: MakeRepo) -> None:
    root = make_repo(
        _app(
            "ext { sdkVersion = '13.6.4' }\n"
            'dependencies { implementation "com.applovin:applovin-sdk:$sdkVersion" }\n',
            **{"other/build.gradle": "ext { sdkVersion = '13.7.1' }\n"},
        )
    )
    [sdk] = _android(root).dependencies
    assert (sdk.resolved_version, sdk.allows_latest_version) == (None, None)


def test_computed_build_config_fields(make_repo: MakeRepo) -> None:
    root = make_repo(
        _app(
            "android {\n"
            "    defaultConfig {\n"
            '        buildConfigField "String", "SDK_KEY", "\\"${project.findProperty(\'k\')}\\""\n'
            '        buildConfigField "String", "AD_UNIT",\n'
            "                keyFrom('adUnit')\n"
            "        buildConfigField 'String', 'LITERAL', '\"abc\"'\n"
            '        buildConfigField "boolean", "FLAG", "true"\n'
            "    }\n"
            "}\n"
        )
    )
    fields = _android(root).computed_build_config_fields
    assert [(f.name, f.line) for f in fields] == [("SDK_KEY", 3), ("AD_UNIT", 4)]


@pytest.mark.parametrize(
    ("declared", "expected"),
    [
        (LATEST, True),
        ("13.6.4", False),
        ("99.0.0", True),
        ("+", True),
        ("13.+", LATEST.startswith("13.")),
        ("12.+", False),
        ("[13.0,)", True),
        ("[13.0,13.6.4]", False),
        (f"[13.0,{LATEST})", False),
        (f"(13.0,{LATEST}]", True),
        ("latest.release", True),
        ("13.7.1-beta", None),
    ],
)
def test_allows_version(declared: str, expected: bool | None) -> None:
    assert allows_version(declared, LATEST) is expected


def test_both_platforms_are_detected(make_repo: MakeRepo) -> None:
    root = make_repo(_app("dependencies {}\n", **{"ios/Podfile": "pod 'AppLovinSDK', '13.7.0'\n"}))
    projects = inspect_app_project(root, Config(), SNAPSHOT)
    assert [type(p) for p in projects] == [IosProjectInfo, AndroidProjectInfo]


@pytest.mark.parametrize(
    ("files", "framework"),
    [
        ({"pubspec.yaml": "flutter:\n"}, "Flutter"),
        ({"package.json": '{"dependencies": {"react-native": "0.76.0"}}'}, "React Native"),
    ],
)
def test_cross_platform_frameworks_are_unsupported(
    make_repo: MakeRepo, files: dict[str, str], framework: str
) -> None:
    root = make_repo(_app("dependencies {}\n", **files))
    with pytest.raises(UnsupportedProjectError, match=framework):
        inspect_app_project(root, Config(), SNAPSHOT)


def test_strip_comments_keeps_strings() -> None:
    source = (
        'include "*.xcframework/**"  // copied\n'
        "/* a\n   block */ def url = 'https://example.com/a.zip'\n"
        'include "**/*.xcframework/**"\n'
    )
    assert strip_comments(source).splitlines() == [
        'include "*.xcframework/**"' + " " * 11,
        "    ",
        " " * 12 + "def url = 'https://example.com/a.zip'",
        'include "**/*.xcframework/**"',
    ]


def test_ios_fixture_is_not_android() -> None:
    projects = inspect_app_project(FIXTURES / "ios_swift_max_clean", Config(), SNAPSHOT)
    assert [p.platform for p in projects] == ["ios"]


@pytest.mark.parametrize(
    ("case_id", "check"),
    [
        ("clean", lambda info: info.dependencies[0].allows_latest_version is True),
        ("sdk_outdated", lambda info: info.dependencies[0].allows_latest_version is False),
        ("admob_app_id_missing", lambda info: not info.manifests[0].admob_app_id_present),
    ],
)
def test_shattered_pixel_dungeon_cases(case_id: str, check: object) -> None:
    case = find_case(f"spd_android_max_{case_id}")
    if not is_cached(case.upstream):
        pytest.skip(f"{case.upstream.url} is not cached; `python -m tests.real_world verify`")
    with checkout_case(case) as root:
        projects = inspect_app_project(root, Config(), SNAPSHOT)
    # The game's RoboVM iOS module does not use MAX, so it is not an iOS project to audit
    [info] = projects
    assert isinstance(info, AndroidProjectInfo)
    assert {d.name for d in info.dependencies} == {
        SDK_ARTIFACT,
        "com.applovin.mediation:google-adapter",
        "com.applovin.mediation:unityads-adapter",
    }
    assert {f.name for f in info.computed_build_config_fields} >= {
        "APPLOVIN_SDK_KEY",
        "APPLOVIN_INTERSTITIAL_AD_UNIT_ID",
    }
    assert callable(check) and check(info)
