"""The selected plan's entire executable scope, separate from implementation status."""

from __future__ import annotations

import json
import re

from active_computeference.files import read_regular
from active_computeference.paths import project_root
from active_computeference.store import digest


def selected_capabilities() -> dict:
    document = json.loads(read_regular(project_root() / "profiles/selected_capabilities.json", 128 * 1024))
    profiles = {f"H{i:02}" for i in range(1, 15)} | {f"S{i:02}" for i in range(1, 17)}
    campaigns = {"storage", "request", "dma", "boot", "retry"}
    if (
        document.get("schema_version") != "1.0.0"
        or set(document.get("profiles", {})) != profiles
        or set(document.get("compositions", {})) != campaigns
    ):
        raise ValueError("selected capability registry must preserve all30 profiles and five compositions")
    for section in ("profiles", "compositions"):
        for identity, values in document[section].items():
            if (
                not isinstance(values, list)
                or not 1 <= len(values) <= 64
                or len(set(values)) != len(values)
                or any(
                    not isinstance(v, str)
                    or not re.fullmatch(re.escape(identity) + r":[a-z0-9][a-z0-9-]{0,127}", v)
                    for v in values
                )
            ):
                raise ValueError(
                    "capability IDs must be unique, bounded and namespaced by their profile/campaign"
                )
    return document


def required_capabilities(identity: str) -> list[str]:
    document = selected_capabilities()
    for section in ("profiles", "compositions"):
        if identity in document[section]:
            return document[section][identity]
    raise ValueError("unknown selected capability scope")


def scope_identity(identity: str) -> str:
    return digest(required_capabilities(identity))
