"""
Fixture data: the edits that turn a base app into a test case. Used by `generate_fixtures.py`
(synthetic apps) and `tests/real_world` (open-source apps pinned to a commit).

Edits are anchored by text, not line numbers: `Edit.old` must occur exactly once, so a change
that no longer fits its base fails instead of landing somewhere else.
"""

from __future__ import annotations

import plistlib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Edit:
    """
    Replace `old` (which must occur exactly once) with `new`.
    """

    file: str
    old: str
    new: str = ""


@dataclass(frozen=True)
class WriteFile:
    file: str
    content: str


@dataclass(frozen=True)
class DeleteFile:
    file: str


@dataclass(frozen=True)
class DeletePlistKey:
    file: str
    key: str


Change = Edit | WriteFile | DeleteFile | DeletePlistKey


class ChangeFailed(Exception):
    pass


def apply_change(root: Path, change: Change) -> None:
    match change:
        case Edit(file, old, new):
            path = root / file
            text = path.read_text(encoding="utf-8")
            count = text.count(old)
            if count != 1:
                raise ChangeFailed(f"{root.name}/{file}: expected one {old!r}, found {count}")
            path.write_text(text.replace(old, new), encoding="utf-8")
        case WriteFile(file, content):
            (root / file).parent.mkdir(parents=True, exist_ok=True)
            (root / file).write_text(content, encoding="utf-8")
        case DeleteFile(file):
            (root / file).unlink()
        case DeletePlistKey(file, key):
            path = root / file
            data = plistlib.loads(path.read_bytes())
            if key not in data:
                raise ChangeFailed(f"{root.name}/{file}: no key {key!r}")
            del data[key]
            path.write_bytes(plistlib.dumps(data))
