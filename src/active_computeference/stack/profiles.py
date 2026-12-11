"""Thirty source-backed profiles and deliberately strict qualification gates."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from active_computeference.paths import project_root


def list_profiles() -> list[dict[str, Any]]:
    path = project_root() / "profiles" / "layers.json"
    if path.stat().st_size > 2 * 1024 * 1024:
        raise ValueError("profile registry exceeds bounded size")
    document = json.loads(path.read_text())
    profiles = document["profiles"]
    expected = {f"H{x:02}" for x in range(1, 15)} | {f"S{x:02}" for x in range(1, 17)}
    if (
        document.get("schema_version") != "1.0"
        or {p["profile_id"] for p in profiles} != expected
        or len(profiles) != 30
    ):
        raise ValueError("the entire-stack registry must preserve all 30 source profiles")
    return profiles


def get_profile(profile_id: str) -> dict[str, Any]:
    for profile in list_profiles():
        if profile["profile_id"] == profile_id:
            return profile
    raise ValueError(f"unknown profile identity: {profile_id!r}")


def qualify(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Assess receipts without treating native probe passes as layer qualification.

    Source registry admission is mandatory. A caller-supplied boolean or amended
    receipt cannot grant qualification to a currently unqualified profile.
    """
    if not isinstance(results, list) or len(results) > 300:
        raise ValueError("qualification requires a bounded receipt list")
    profiles = {p["profile_id"]: p for p in list_profiles()}
    by_profile: dict[str, dict[str, Any]] = {}
    for result in results:
        if not isinstance(result, dict) or result.get("profile_id") not in profiles:
            raise ValueError("qualification record must identify a registered profile")
        identity = result["profile_id"]
        if identity in by_profile:
            raise ValueError("ambiguous duplicate profile receipt")
        by_profile[identity] = result
    assessments = []
    for identity, profile in profiles.items():
        result = by_profile.get(identity)
        reasons = []
        if result is None:
            reasons.append("required profile has no receipt")
        else:
            bound = hashlib.sha256(
                json.dumps(profile, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()
            if result.get("profile_sha256") != bound:
                reasons.append("receipt is not bound to current profile")
            from .harness import adapter_source_digest

            if result.get("adapter_source_sha256") != adapter_source_digest():
                reasons.append("receipt is not bound to current adapter source")
            receipt = {
                key: value for key, value in result.items() if key not in ("receipt_sha256", "artifact_path")
            }
            if (
                result.get("receipt_sha256")
                != hashlib.sha256(
                    json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode()
                ).hexdigest()
            ):
                reasons.append("receipt integrity check failed")
            if result.get("outcome") != "passed":
                reasons.append(f"native probe outcome is {result.get('outcome', 'unknown')}")
            for dimension in ("native_conformance", "empirical_calibration", "composition"):
                if result.get("qualification", {}).get(dimension) != "passed":
                    reasons.append(f"{dimension} remains unqualified")
        if profile["status"] != "qualified-for-scope":
            reasons.append("profile/source admission remains implemented-unqualified")
        assessments.append(
            {
                "profile_id": identity,
                "qualified": not reasons,
                "probe_outcome": result.get("outcome") if result else "not-run",
                "reasons": reasons,
            }
        )
    qualified = all(row["qualified"] for row in assessments)
    return {
        "schema_version": "1.0",
        "status": "completed",
        "outcome": "passed" if qualified else "failed",
        "full_stack_qualified": qualified,
        "required_profiles": 30,
        "received_profiles": len(by_profile),
        "qualified_profiles": sum(row["qualified"] for row in assessments),
        "profiles": assessments,
        "scope": "30 required declared inventory profiles; dedicated unimplemented coverage gaps remain explicit",
        "limitations": [
            "Native bridge/fixture success alone never qualifies a layer.",
            "Virtual/emulated observations do not qualify physical target behavior.",
            "Composition evidence and physical coverage gaps cannot be discharged by adding local pass counts.",
        ],
    }
