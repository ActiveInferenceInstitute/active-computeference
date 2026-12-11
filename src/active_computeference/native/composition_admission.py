"""Validate a retained original cohort intent before native composition work."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from active_computeference.store import digest
from active_computeference.trial_evidence.contracts import instant

BOOT_ID_PATH = Path("/proc/sys/kernel/random/boot_id")
MAX_BOOT_ID_BYTES = 128


class BootIdentityUnavailable(ValueError):
    """The Linux boot identity is missing, unreadable or malformed; never a raw OS error."""


def read_boot_id(path=None) -> str:
    """Read the Linux boot identity, converting every OS/decoding failure into a typed refusal."""
    source = BOOT_ID_PATH if path is None else Path(path)
    try:
        value = source.read_text(encoding="ascii")
    except (OSError, UnicodeDecodeError) as error:
        raise BootIdentityUnavailable(
            f"Linux boot identity is unreadable ({type(error).__name__}): {source}"
        ) from error
    if len(value) > MAX_BOOT_ID_BYTES:
        raise BootIdentityUnavailable("Linux boot identity exceeds its bounded size")
    value = value.strip()
    if not value or any(character.isspace() for character in value):
        raise BootIdentityUnavailable("Linux boot identity must be one non-empty token")
    return value


def boot_identity_failure(error: BootIdentityUnavailable, **context) -> dict:
    """Deterministic failed composition result for an unavailable boot identity."""
    return {
        "status": "failed",
        "executed": False,
        "outcome": "failed",
        **context,
        "reason": "native composition requires a readable Linux boot identity",
        "error": {"type": type(error).__name__, "message": str(error)},
    }


def admit_original_intent(store, identity, *, campaign, group, protocol, source_sha256, boot_id):
    retained = store.record(identity)
    if retained["kind"] != "NativeCohortCompositionIntent":
        raise ValueError("original retained native composition intent required")
    intent = retained["record"]
    admission_record = store.record(intent["admission_record_id"])
    if admission_record["kind"] != "NativeCohortAdmission":
        raise ValueError("original retained native cohort admission required")
    admission = admission_record["record"]
    for key, expected in (
        ("campaign", campaign),
        ("group", group),
        ("source_sha256", source_sha256),
        ("boot_id", boot_id),
    ):
        if intent.get(key) != expected:
            raise ValueError("native composition differs from original intent: " + key)
    if admission.get("source_sha256") != source_sha256 or admission.get("boot_id") != boot_id:
        raise ValueError("native composition source/boot differs from original cohort admission")
    if intent.get("protocol") != protocol or intent.get("protocol_sha256") != digest(protocol):
        raise ValueError("native composition protocol differs from original retained intent")
    started = datetime.now(timezone.utc).isoformat()
    if (
        not instant(admission["admitted_at"])
        <= instant(intent["started_at"])
        <= instant(retained["created"])
        <= instant(started)
    ):
        raise ValueError("native composition admission/intent/collection chronology differs")
    return {
        "intent_record_id": identity,
        "admission_record_id": intent["admission_record_id"],
        "intent_created_at": retained["created"],
        "validated_at": started,
        "protocol_sha256": digest(protocol),
    }
