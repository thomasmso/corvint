"""
Project inspection for Android apps: the `com.applovin` dependencies of the Gradle build, the
AppLovin-relevant meta-data of each `AndroidManifest.xml`, and the `buildConfigField`s whose values
are computed when Gradle runs.

Gradle is never run (it would execute the repository's build scripts). Versions are read as
written; one declared through a variable is looked up by name in the build files,
`gradle.properties` and version catalogs, and left unresolved when that finds no single value.
"""

from __future__ import annotations

import re
import tomllib
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath
from typing import Any

from adtech_agents.reference_data import version_key
from adtech_agents.schemas import (
    AndroidManifest,
    AndroidProjectInfo,
    BuildConfigField,
    GradleDependency,
)
from adtech_agents.tools.code_search import read_text

SDK_ARTIFACT = "com.applovin:applovin-sdk"
APPLOVIN_GROUP = "com.applovin"

BUILD_FILE_NAMES = frozenset({"build.gradle", "build.gradle.kts"})
_GRADLE_FILE_NAMES = BUILD_FILE_NAMES | {"settings.gradle", "settings.gradle.kts"}
MANIFEST_NAME = "AndroidManifest.xml"

_ANDROID_NS = "{http://schemas.android.com/apk/res/android}"
_ADMOB_APP_ID = "com.google.android.gms.ads.APPLICATION_ID"
_SDK_KEY = "applovin.sdk.key"

# A dependency configuration at the start of a line or of a block: `dependencies { api ... }`
_CONFIGURATION = r"(?:^|[{;])\s*\w*(?:[iI]mplementation|[aA]pi|[cC]ompileOnly|[rR]untimeOnly)"
# implementation "com.applovin:applovin-sdk:$applovinSdkVersion", implementation("g:a:1.0")
_STRING_DEP_RE = re.compile(
    rf"""{_CONFIGURATION}\s*\(?\s*(['"])(com\.applovin[\w.-]*):([\w.-]+)(?::([^'"@]*))?"""
    r"""(?:@\w+)?\1"""
)
# implementation group: 'com.applovin', name: 'applovin-sdk', version: '13.7.1'
_MAP_DEP_RE = re.compile(
    rf"""{_CONFIGURATION}\s*\(?\s*group\s*[:=]\s*['"](com\.applovin[\w.-]*)['"]\s*,\s*"""
    r"""name\s*[:=]\s*['"]([\w.-]+)['"](?:\s*,\s*version\s*[:=]\s*['"]([^'"]*)['"])?"""
)
# implementation(libs.applovin.sdk), implementation libs.bundles.ads
_CATALOG_DEP_RE = re.compile(rf"""{_CONFIGURATION}\s*\(?\s*libs\.([\w.]+)""")
# A version that is one variable: $name, ${name}, ${rootProject.ext.name}, $versions.name
_VARIABLE_RE = re.compile(r"""^\$\{?(?:\w+\.)*(\w+)\}?$""")
# buildConfigField "String", "APPLOVIN_SDK_KEY", <value>, possibly with <value> on the next line
_BUILD_CONFIG_RE = re.compile(
    r"""^\s*buildConfigField\s*\(?\s*['"][\w.<>]+['"]\s*,\s*['"](\w+)['"]\s*,?\s*(.*)$"""
)
# '"literal"', "\"literal\"", "true", '42'
_LITERAL_VALUE_RE = re.compile(r"""^(?:'[^'$]*'|"[^"$]*")\s*\)?\s*$""")
_RANGE_RE = re.compile(r"^([\[(])\s*([\d.]*)\s*,\s*([\d.]*)\s*([\])])$")
_TOKEN_RE = re.compile(r"""'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*"|//[^\n]*|/\*.*?\*/""", re.S)


def is_android_project(files: list[str]) -> bool:
    names = {PurePosixPath(file).name for file in files}
    return MANIFEST_NAME in names and bool(names & BUILD_FILE_NAMES)


def inspect_android_project(
    root: Path, files: list[str], latest_sdk_version: str
) -> AndroidProjectInfo:
    gradle_files = [f for f in files if PurePosixPath(f).name in _GRADLE_FILE_NAMES]
    property_files = [f for f in files if PurePosixPath(f).name == "gradle.properties"]
    catalog_files = [f for f in files if f.endswith(".versions.toml")]
    contents = {f: strip_comments(read_text(root / f) or "") for f in gradle_files}
    properties = {f: read_text(root / f) or "" for f in property_files}
    catalog = _VersionCatalog.load(root, catalog_files)

    def resolve(version: str | None) -> str | None:
        if version is None or "$" not in version:
            return version
        match = _VARIABLE_RE.match(version)
        return lookup_variable(match.group(1), contents, properties) if match else None

    dependencies: list[GradleDependency] = []
    build_config_fields: list[BuildConfigField] = []
    for file in gradle_files:
        lines = contents[file].splitlines()
        for number, line in enumerate(lines, start=1):
            for name, version, resolved in _declared(line, catalog):
                resolved = resolved if version is None else resolve(version)
                dependencies.append(
                    GradleDependency(
                        name=name,
                        version=version,
                        source_file=file,
                        line=number,
                        resolved_version=resolved,
                        allows_latest_version=(
                            allows_version(resolved, latest_sdk_version)
                            if name == SDK_ARTIFACT and resolved is not None
                            else None
                        ),
                    )
                )
            field = _BUILD_CONFIG_RE.match(line)
            if field:
                value = field.group(2).strip() or _next_line(lines, number)
                if not _LITERAL_VALUE_RE.match(value):
                    build_config_fields.append(
                        BuildConfigField(name=field.group(1), source_file=file, line=number)
                    )

    manifests = [
        manifest
        for f in files
        if PurePosixPath(f).name == MANIFEST_NAME
        and (manifest := _parse_manifest(root, f)) is not None
    ]
    return AndroidProjectInfo(
        dependency_files=gradle_files + property_files + catalog_files,
        dependencies=dependencies,
        manifests=manifests,
        computed_build_config_fields=build_config_fields,
        latest_sdk_version=latest_sdk_version,
    )


def allows_version(declared: str, latest: str) -> bool | None:
    """
    Whether a Gradle version (`13.7.1`, `13.+`, `+`, `[13.0,14.0)`) admits `latest`; `None` if it
    cannot be parsed. A fixed version is Gradle's minimum, so a newer one also admits it.
    """
    declared = declared.strip()
    if declared in ("+", "latest.release", "latest.integration"):
        return True
    if declared.endswith(".+"):
        prefix = declared[:-1]
        if not _is_numeric(prefix.rstrip(".")):
            return None
        return latest.startswith(prefix)
    if _is_numeric(declared):
        return version_key(declared) >= version_key(latest)
    match = _RANGE_RE.match(declared)
    if not match or not all(_is_numeric(b) for b in match.group(2, 3) if b):
        return None
    opening, low, high, closing = match.groups()
    target = version_key(latest)
    if low and (target < version_key(low) or (opening == "(" and target == version_key(low))):
        return False
    return not (
        high and (target > version_key(high) or (closing == ")" and target == version_key(high)))
    )


def _declared(line: str, catalog: _VersionCatalog) -> list[tuple[str, str | None, str | None]]:
    """
    `(group:artifact, version as written, version from a catalog)` per AppLovin dependency
    declared on `line`.
    """
    if match := _STRING_DEP_RE.search(line):
        return [(f"{match.group(2)}:{match.group(3)}", match.group(4) or None, None)]
    if match := _MAP_DEP_RE.search(line):
        return [(f"{match.group(1)}:{match.group(2)}", match.group(3) or None, None)]
    if match := _CATALOG_DEP_RE.search(line):
        return [(module, None, version) for module, version in catalog.resolve(match.group(1))]
    return []


def lookup_variable(name: str, contents: dict[str, str], properties: dict[str, str]) -> str | None:
    """
    The single value assigned to `name` anywhere in the build: `name = '13.7.1'` in an `ext`
    block, `ext.name = ...`, `def`/`val name = ...`, `extra["name"] = ...`, `name: '13.7.1'` in
    a Groovy map, or `name=13.7.1` in `gradle.properties`.
    """
    assignment = re.compile(
        rf"""(?:^|[\s.(\[,])['"]?{re.escape(name)}['"]?\]?\s*[=:]\s*['"]([^'"$]+)['"]""",
        re.MULTILINE,
    )
    property_line = re.compile(rf"""^\s*{re.escape(name)}\s*[=:]\s*(\S.*?)\s*$""")
    values = {m.group(1) for text in contents.values() for m in assignment.finditer(text)}
    values |= {
        m.group(1)
        for text in properties.values()
        for line in text.splitlines()
        if (m := property_line.match(line))
    }
    return values.pop() if len(values) == 1 else None


class _VersionCatalog:
    """
    The `[versions]`, `[libraries]` and `[bundles]` of every `*.versions.toml`, enough to resolve
    `libs.<alias>` to AppLovin modules and their versions.
    """

    def __init__(self) -> None:
        self.versions: dict[str, Any] = {}
        self.libraries: dict[str, tuple[str, str | None]] = {}
        self.bundles: dict[str, list[str]] = {}

    @classmethod
    def load(cls, root: Path, files: list[str]) -> _VersionCatalog:
        catalog = cls()
        for file in files:
            try:
                data = tomllib.loads(read_text(root / file) or "")
            except tomllib.TOMLDecodeError:
                continue
            catalog.versions.update(data.get("versions") or {})
            for alias, entry in (data.get("libraries") or {}).items():
                library = catalog._library(entry)
                if library is not None and library[0].startswith(APPLOVIN_GROUP):
                    catalog.libraries[_accessor(alias)] = library
            for alias, members in (data.get("bundles") or {}).items():
                if isinstance(members, list):
                    catalog.bundles[_accessor(alias)] = [_accessor(m) for m in members]
        return catalog

    def resolve(self, accessor: str) -> list[tuple[str, str | None]]:
        if accessor.startswith("bundles."):
            members = self.bundles.get(accessor.removeprefix("bundles."), [])
            return [self.libraries[m] for m in members if m in self.libraries]
        library = self.libraries.get(accessor)
        return [library] if library else []

    def _library(self, entry: Any) -> tuple[str, str | None] | None:
        if isinstance(entry, str):
            parts = entry.split(":")
            return (":".join(parts[:2]), parts[2] if len(parts) > 2 else None)
        if not isinstance(entry, dict):
            return None
        module = entry.get("module") or (
            f"{entry['group']}:{entry['name']}" if "group" in entry and "name" in entry else None
        )
        if not isinstance(module, str):
            return None
        return (module, self._version(entry.get("version")))

    def _version(self, version: Any) -> str | None:
        if isinstance(version, str):
            return version
        if isinstance(version, dict):
            if "ref" in version:
                return self._version(self.versions.get(version["ref"]))
            for key in ("strictly", "require", "prefer"):
                if isinstance(version.get(key), str):
                    return str(version[key])
        return None


def _accessor(alias: str) -> str:
    """
    `applovin-sdk` -> `applovin.sdk`, as Gradle generates `libs.applovin.sdk`.
    """
    return re.sub(r"[-_]", ".", alias)


def _parse_manifest(root: Path, file: str) -> AndroidManifest | None:
    """
    `None` for unreadable manifests.
    """
    try:
        manifest = ET.fromstring(read_text(root / file) or "")
    except ET.ParseError:
        return None
    meta_data = {
        element.get(f"{_ANDROID_NS}name"): element.get(f"{_ANDROID_NS}value")
        for element in manifest.iter("meta-data")
    }
    return AndroidManifest(
        path=file,
        admob_app_id_present=bool(meta_data.get(_ADMOB_APP_ID)),
        sdk_key_present=bool(meta_data.get(_SDK_KEY)),
    )


def strip_comments(text: str) -> str:
    """
    Gradle source with `//` and `/* */` comments blanked, keeping line numbers. Strings are kept,
    so `"https://..."` and `"**/*.framework"` are not taken for comments.
    """
    return _TOKEN_RE.sub(
        lambda m: m.group(0) if m.group(0)[0] in "'\"" else re.sub(r"[^\n]", " ", m.group(0)),
        text,
    )


def _next_line(lines: list[str], number: int) -> str:
    for line in lines[number:]:
        if line.strip():
            return line.strip()
    return ""


def _is_numeric(version: str) -> bool:
    return bool(version) and all(part.isdigit() for part in version.split("."))
