"""
What the mock MAX API knows about one account. Loaded from a JSON file; always correct.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from adtech_agents.rules import Platform

AdFormat = Literal["interstitial", "rewarded", "banner", "mrec", "app_open", "native"]


class Network(BaseModel):
    name: str
    """
    Integration Manager network name, e.g. `ADMOB_NETWORK` (the keys of `ADAPTER_ARTIFACTS`).
    """
    display_name: str
    enabled: bool


class App(BaseModel):
    id: str
    name: str
    platform: Platform
    package_name: str
    """
    Android application ID or iOS bundle ID.
    """
    admob_app_id: str | None = None
    """
    Set when Google AdMob is a mediation network; the app's manifest or Info.plist must match.
    """
    networks: list[Network] = Field(default_factory=list)


class AdUnit(BaseModel):
    id: str
    name: str
    app_id: str
    platform: Platform
    format: AdFormat
    enabled: bool = True


class MaxAccount(BaseModel):
    sdk_key: str
    """
    One per account, shared by its apps.
    """
    apps: list[App]
    ad_units: list[AdUnit]

    @classmethod
    def load(cls, path: Path) -> MaxAccount:
        return cls.model_validate_json(path.read_text())
