"""Domain-separated custody references for stored records, operation replies and raw CAS bodies.

The Store keeps three different byte domains in one SHA-256 namespace:

* a stored phase/assessment record body is the canonical CAS payload named by ``records.digest``;
* an operation reply artifact is the payload ``Store.finish``/``fail_queued`` publishes; the run row
  then overwrites the result's own ``artifact`` field with the reply digest, so that field is a
  reply identity and never a raw collection identity;
* a raw CAS body is only what a producer explicitly declares (``raw_collection_artifact``).

Typed references never compare equal across domains, parse only their own exact JSON form, carry
a domain-separated key, and are admitted only after the referenced bytes are recomputed.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, fields
from pathlib import PurePosixPath
from typing import ClassVar

from .json_codec import digest, loads

SCHEMA = "active-computeference.custody-ref.v1"
SHARD_SCHEMA = "active-computeference.custody-shards.v1"
DOMAINS = ("record-body", "reply-artifact", "raw-cas")
MAX_SHARDS = 4096
MAX_COVERAGE_INPUTS = 64
COVERAGE_TOTALS = (
    "num_statements",
    "covered_lines",
    "missing_lines",
    "num_branches",
    "covered_branches",
    "missing_branches",
)
_HEX = re.compile("[0-9a-f]{64}")


def sha256_identity(value) -> str:
    if type(value) is not str or not _HEX.fullmatch(value):
        raise ValueError("custody references require an exact lowercase SHA-256 digest")
    return value


def _text(value, name):
    if type(value) is not str or not value.strip():
        raise ValueError("custody reference " + name + " must be a substantive string")
    return value


@dataclass(frozen=True)
class _Ref:
    sha256: str
    DOMAIN: ClassVar[str] = ""

    def __post_init__(self):
        sha256_identity(self.sha256)
        for item in fields(self)[1:]:
            _text(getattr(self, item.name), item.name)

    @property
    def key(self) -> str:
        """Domain-separated identity; one digest in two domains yields two keys."""
        return digest({"domain": self.DOMAIN, "sha256": self.sha256})

    def to_json(self) -> dict:
        return {
            "schema_version": SCHEMA,
            "domain": self.DOMAIN,
            **{item.name: getattr(self, item.name) for item in fields(self)},
        }

    @classmethod
    def parse(cls, value):
        names = {item.name for item in fields(cls)}
        if not isinstance(value, dict) or set(value) != names | {"schema_version", "domain"}:
            raise ValueError("custody reference JSON must contain exactly its typed fields")
        if value["schema_version"] != SCHEMA:
            raise ValueError("unsupported custody reference schema")
        if value["domain"] != cls.DOMAIN:
            raise ValueError("cross-domain custody reference refused: " + str(value["domain"]))
        return cls(**{name: value[name] for name in names})


@dataclass(frozen=True)
class RecordBodyRef(_Ref):
    record_id: str
    kind: str
    DOMAIN: ClassVar[str] = "record-body"


@dataclass(frozen=True)
class ReplyArtifactRef(_Ref):
    run_id: str
    DOMAIN: ClassVar[str] = "reply-artifact"


@dataclass(frozen=True)
class RawCasRef(_Ref):
    DOMAIN: ClassVar[str] = "raw-cas"


def expect(reference, cls):
    """Runtime guard: a reference from another custody domain is never substitutable."""
    if type(reference) is not cls:
        raise TypeError("expected " + cls.__name__ + ", got " + type(reference).__name__)
    return reference


def record_body_ref(store, record_id: str, *, kind: str):
    """Read a stored record back and recompute its canonical body digest."""
    row = store.record(record_id)
    if row["kind"] != kind:
        raise ValueError("stored record kind differs from the expected custody domain")
    if digest(row["record"]) != row["digest"]:
        raise ValueError("stored record body does not recompute to its records.digest")
    return RecordBodyRef(row["digest"], record_id, kind), row["record"]


def _reply_fields(value):
    return {key: item for key, item in value.items() if key != "artifact"}


def reply_artifact_ref(store, run_id: str):
    """Admit a run's terminal reply artifact; it is not a stored record or a raw body."""
    result = store.run(run_id)["result"]
    if not isinstance(result, dict) or "artifact" not in result:
        raise ValueError("run has no terminal reply artifact")
    key = sha256_identity(result["artifact"])
    payload = store.artifact(key)
    if not isinstance(payload, dict) or _reply_fields(payload) != _reply_fields(result):
        raise ValueError("reply artifact differs from the run's stored terminal result")
    with store.connection() as conn:
        aliased = conn.execute("SELECT 1 FROM records WHERE digest=? LIMIT 1", (key,)).fetchone()
    if aliased is not None:
        raise ValueError("reply artifact is also registered as a stored record body")
    return ReplyArtifactRef(key, run_id), payload


def raw_cas_ref(result, *, distinct_from=()):
    """Require an explicitly declared raw collection identity; never fall back to a reply digest."""
    if not isinstance(result, dict) or "raw_collection_artifact" not in result:
        raise ValueError(
            "raw collection identity must be declared explicitly; a reply artifact is not a raw body"
        )
    sha = sha256_identity(result["raw_collection_artifact"])
    others = {item.sha256 if isinstance(item, _Ref) else item for item in distinct_from}
    if sha == digest(result) or sha in others:
        raise ValueError("raw collection identity aliases a reply or record digest")
    return RawCasRef(sha)


@dataclass(frozen=True)
class AttemptBinding:
    """One retry attempt of one original intent and the reply that attempt produced."""

    intent: RecordBodyRef
    attempt: int
    reply: ReplyArtifactRef

    def __post_init__(self):
        expect(self.intent, RecordBodyRef)
        expect(self.reply, ReplyArtifactRef)
        if type(self.attempt) is not int or self.attempt < 0:
            raise ValueError("attempt ordinal must be a nonnegative integer")
        if self.reply.sha256 == self.intent.sha256:
            raise ValueError("a reply artifact cannot alias its intent record body")

    def to_json(self) -> dict:
        return {
            "schema_version": SCHEMA,
            "domain": "attempt-binding",
            "intent": self.intent.to_json(),
            "attempt": self.attempt,
            "reply": self.reply.to_json(),
        }

    @classmethod
    def parse(cls, value):
        if not isinstance(value, dict) or set(value) != {
            "schema_version",
            "domain",
            "intent",
            "attempt",
            "reply",
        }:
            raise ValueError("attempt binding JSON must contain exactly its typed fields")
        if value["schema_version"] != SCHEMA or value["domain"] != "attempt-binding":
            raise ValueError("cross-domain attempt binding refused")
        return cls(
            RecordBodyRef.parse(value["intent"]), value["attempt"], ReplyArtifactRef.parse(value["reply"])
        )


def admit_attempts(intent: RecordBodyRef, bindings) -> AttemptBinding:
    """Return the single original attempt; refuse confused, replayed or reordered retries."""
    expect(intent, RecordBodyRef)
    bindings = list(bindings)
    if not bindings:
        raise ValueError("no attempt is bound to the original intent")
    for binding in bindings:
        if expect(binding, AttemptBinding).intent != intent:
            raise ValueError("attempt is bound to a different original intent")
    if sorted(b.attempt for b in bindings) != list(range(len(bindings))):
        raise ValueError("attempts must be unique and contiguous from one original")
    if len({b.reply.sha256 for b in bindings}) != len(bindings) or len(
        {b.reply.run_id for b in bindings}
    ) != len(bindings):
        raise ValueError("a reply artifact or run was replayed across attempts")
    return next(b for b in bindings if b.attempt == 0)


def verify_coverage_binding(store, reply: dict, audit_bytes: bytes, *, audit_sha256: str) -> dict:
    """MED-1: bind a coverage reply to its stored SourceCoverage record and the remerge audit."""
    from .campaigns.cohort_coverage import verify_input_selection

    if hashlib.sha256(audit_bytes).hexdigest() != sha256_identity(audit_sha256):
        raise ValueError("coverage audit bytes differ from their admitted digest")
    audit = loads(audit_bytes)
    reference, body = record_body_ref(store, reply["record_id"], kind="SourceCoverage")
    bound = body.get("coverage_audit_sha256")
    if bound is not None and bound != sha256_identity(audit_sha256):
        raise ValueError("coverage record binds a different audit digest")
    source = body.get("source_sha256")
    if reply.get("source_sha256") != source or audit.get("source_sha256") != source:
        raise ValueError("coverage source identity differs across reply, stored record and audit")
    if reply.get("evidence_references") != body.get("evidence_references"):
        raise ValueError("coverage reply references differ from its stored record")
    inputs, audited = body.get("input_receipt_artifacts"), audit.get("input_receipts")
    if not isinstance(inputs, list) or not 1 <= len(inputs) <= MAX_COVERAGE_INPUTS:
        raise ValueError(f"coverage input receipts must number 1 to {MAX_COVERAGE_INPUTS}")
    if not isinstance(audited, list) or len(inputs) != len(audited):
        raise ValueError("coverage input receipt count differs from the audit")
    verify_input_selection(store, inputs, audited)
    totals = store.artifact(body["coverage_json_artifact"]).get("totals", {})
    expected = {name: audit["totals"].get(name) for name in COVERAGE_TOTALS}
    if {name: totals.get(name) for name in COVERAGE_TOTALS} != expected:
        raise ValueError("coverage totals differ from the audit")
    return {
        "record": reference.to_json(),
        "audit_sha256": audit_sha256,
        "inputs": len(inputs),
        "totals": expected,
    }


def _member_name(name):
    if type(name) is not str or not name or "\\" in name or "\x00" in name:
        raise ValueError("unsafe shard member name")
    path = PurePosixPath(name)
    if (
        str(path) != name
        or not path.parts
        or path.is_absolute()
        or any(part.startswith(".") for part in path.parts)
    ):
        raise ValueError("unsafe shard member name")
    return name


def create_shard_manifest(domain: str, members: dict) -> tuple[dict, str]:
    """Describe one custody domain's export shards; identical bodies are refused as replays."""
    if domain not in DOMAINS:
        raise ValueError("unknown custody domain")
    if not isinstance(members, dict) or not 1 <= len(members) <= MAX_SHARDS:
        raise ValueError("shard set must be a bounded nonempty mapping")
    rows = []
    for name in sorted(members):
        body = members[_member_name(name)]
        if type(body) is not bytes:
            raise ValueError("shard bodies must be bytes")
        rows.append({"name": name, "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()})
    if len({row["sha256"] for row in rows}) != len(rows):
        raise ValueError("duplicate shard body")
    manifest = {
        "schema_version": SHARD_SCHEMA,
        "domain": domain,
        "count": len(rows),
        "total_bytes": sum(row["bytes"] for row in rows),
        "members": rows,
    }
    return manifest, digest(manifest)


def verify_shards(manifest: dict, manifest_sha256: str, members: dict, *, domain: str) -> list:
    """Fail closed on tampered manifests and on missing, unlisted, truncated or altered shards."""
    if digest(manifest) != sha256_identity(manifest_sha256):
        raise ValueError("shard manifest digest differs")
    if manifest.get("schema_version") != SHARD_SCHEMA or manifest.get("domain") != domain:
        raise ValueError("shard manifest schema or custody domain differs")
    rows = manifest.get("members")
    if (
        not isinstance(rows, list)
        or not 1 <= len(rows) <= MAX_SHARDS
        or manifest.get("count") != len(rows)
        or manifest.get("total_bytes") != sum(row["bytes"] for row in rows)
    ):
        raise ValueError("shard manifest count or size is inconsistent")
    names = [_member_name(row["name"]) for row in rows]
    if names != sorted(set(names)) or len({row["sha256"] for row in rows}) != len(rows):
        raise ValueError("duplicate or unordered shard member")
    if set(members) != set(names):
        raise ValueError("shard set is missing a listed member or contains an unlisted one")
    admitted = []
    for row in rows:
        body = members[row["name"]]
        if type(body) is not bytes or len(body) != row["bytes"]:
            raise ValueError("shard member is truncated or extended: " + row["name"])
        if hashlib.sha256(body).hexdigest() != row["sha256"]:
            raise ValueError("shard member is tampered: " + row["name"])
        admitted.append((row["name"], row["sha256"]))
    return admitted
