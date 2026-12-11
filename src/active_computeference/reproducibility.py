"""Bounded, inspectable exports of retained results and exact local sources."""

from __future__ import annotations

import hashlib
import io
import os
import tempfile
import zipfile
from pathlib import Path

from .evidence_references import (
    MAX_FILE_BYTES,
    ArtifactReference,
    evidence_closure,
    read_referenced_file,
)
from .files import read_project_regular, read_regular
from .json_codec import loads
from .paths import project_root
from .provenance import source_identity
from .store import Store, canonical, digest, now

MAX_BUNDLE_BYTES = 256 * 1024 * 1024


def export_bundle(
    store: Store,
    destination: str | Path,
    run_ids: list[str],
    *,
    include_source: bool = True,
    record_ids: list[str] | None = None,
) -> dict:
    if len(run_ids) > 1000 or len(set(run_ids)) != len(run_ids):
        raise ValueError("run selections must be unique and bounded")
    if record_ids is not None and (len(record_ids) > 1000 or len(set(record_ids)) != len(record_ids)):
        raise ValueError("record selections must be unique and bounded")
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    root = project_root()
    before = source_identity()
    payloads: dict[str, bytes] = {}
    total = 0

    def add(name, payload):
        nonlocal total
        if name in payloads or len(payloads) >= 8192 or len(payload) > 32 * 1024 * 1024:
            raise ValueError("bundle entry collision or size/count limit")
        total += len(payload)
        if total > MAX_BUNDLE_BYTES:
            raise ValueError("bundle exceeds256MiB limit")
        payloads[name] = payload

    runs = []
    for run_id in run_ids:
        run = store.run(run_id, maximum_bytes=MAX_FILE_BYTES)
        add(f"results/runs/{run['id']}.json", canonical(run))
        runs.append(run)
    if record_ids is None:
        # Select lightweight IDs only; do not hydrate a thousand CAS bodies at once.
        with store.connection() as conn:
            selected_records = [
                row["id"]
                for row in conn.execute("SELECT id FROM records ORDER BY created DESC LIMIT 1000")
            ]
    else:
        selected_records = record_ids
    records = []
    for identity in selected_records:
        record = store.record(identity, maximum_bytes=MAX_FILE_BYTES)
        add(f"results/records/{record['id']}.json", canonical(record))
        records.append(record)
    closure = evidence_closure(
        runs,
        records,
        lambda key: store.artifact(key, maximum_bytes=MAX_FILE_BYTES),
        lambda reference: read_referenced_file(root, reference),
        maximum_bytes=MAX_BUNDLE_BYTES - total,
        maximum_artifact_bytes=MAX_FILE_BYTES,
    )
    for key, value in sorted(closure["artifacts"].items()):
        add(f"results/artifacts/{key}.json", canonical(value))
    for key, payload in sorted(closure["files"].items()):
        add(f"results/files/{key}", payload)
    if include_source:
        paths = set(before["files"])
        for folder in ("provenance", "schemas", "data"):
            base = root / folder
            if base.is_symlink():
                raise ValueError("source export refuses symlinks")
            paths.update(str(p.relative_to(root)) for p in base.rglob("*") if p.is_file())
        paths.update(
            name
            for name in ("README.md", "NOTICE.md", "experiment_plan.yaml", "domain_profile.yaml")
            if (root / name).is_file()
        )
        for relative in sorted(paths):
            path = root / relative
            if path.is_symlink() or any(
                parent.is_symlink() for parent in path.parents if parent != root.parent
            ):
                raise ValueError("source export refuses symlinks")
            add("source/" + relative, read_project_regular(root, relative, 32 * 1024 * 1024))
    after = source_identity()
    captured_matches = not include_source or all(
        hashlib.sha256(payloads["source/" + name]).hexdigest() == expected
        for name, expected in before["files"].items()
    )
    stable = before == after and captured_matches
    manifest = {
        "schema_version": "1.1.0",
        "created_at": now(),
        "source_before": before,
        "source_after": after,
        "source_stable": stable,
        "include_source": include_source,
        "captured_source_matches_before": captured_matches,
        "run_ids": run_ids,
        "run_source_bindings": {
            run["id"]: {
                "execution_source_sha256": (run.get("result") or {})
                .get("target", {})
                .get("execution_source", {})
                .get("sha256"),
                "captured_execution_source": bool(
                    include_source
                    and stable
                    and (run.get("result") or {}).get("target", {}).get("source_stable_during_run") is True
                    and (run.get("result") or {}).get("target", {}).get("execution_source", {}).get("sha256")
                    == before["sha256"]
                ),
            }
            for run in runs
        },
        "retained_records": len(records),
        "record_selection": "latest-up-to-1000" if record_ids is None else "explicit",
        "record_ids": [record["id"] for record in records],
        "artifact_closure": closure["audit"],
        "entries": {
            name: {"sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload)}
            for name, payload in sorted(payloads.items())
        },
        "limitations": [
            "Retained outputs are evidence, not an assertion that a replay has run.",
            "Current exported sources do not replace different or unavailable historical execution sources.",
            "External VM disk images and root-only forensic state are not included.",
            "Physical hardware coverage remains unqualified.",
        ],
    }
    add("MANIFEST.json", canonical(manifest))
    descriptor, temporary = tempfile.mkstemp(prefix=".computeference-bundle-", dir=destination)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
                for name, payload in sorted(payloads.items()):
                    entry = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                    entry.compress_type = zipfile.ZIP_DEFLATED
                    entry.external_attr = 0o100600 << 16
                    bundle.writestr(entry, payload)
            stream.flush()
            os.fsync(stream.fileno())
        sha = hashlib.sha256(read_regular(temporary, 300 * 1024 * 1024)).hexdigest()
        target = destination / (sha + ".zip")
        try:
            os.link(temporary, target)
        except FileExistsError:
            if (
                target.is_symlink()
                or hashlib.sha256(read_regular(target, 300 * 1024 * 1024)).hexdigest() != sha
            ):
                raise ValueError("bundle publication collision")
    finally:
        Path(temporary).unlink(missing_ok=True)
    receipt = {
        "status": "completed" if stable else "inconclusive",
        "sha256": sha,
        "path": str(target.resolve()),
        "source_stable": stable,
        "entries": len(payloads),
        "uncompressed_bytes": total,
        "manifest": manifest,
    }
    receipt["artifact"] = store.publish(receipt)
    return receipt


def verify_bundle(path: str | Path) -> dict:
    """Verify the manifest without extracting or executing any archive contents."""
    path = Path(path)
    archive_bytes = read_regular(path, 300 * 1024 * 1024)
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as bundle:
        names = bundle.namelist()
        if len(names) > 8193 or len(set(names)) != len(names):
            raise ValueError("duplicate or excessive archive members")
        if any(name.startswith("/") or ".." in Path(name).parts or "\\" in name for name in names):
            raise ValueError("unsafe archive member")
        if sum(item.file_size for item in bundle.infolist()) > 256 * 1024 * 1024:
            raise ValueError("uncompressed archive exceeds256MiB")
        if any(item.file_size > 32 * 1024 * 1024 for item in bundle.infolist()):
            raise ValueError("archive member exceeds32MiB")
        manifest = loads(bundle.read("MANIFEST.json"))
        version = manifest.get("schema_version", "1.0.0")
        if version not in ("1.0.0", "1.1.0"):
            raise ValueError("unsupported bundle schema version")
        if type(manifest.get("include_source")) is not bool:
            raise ValueError("include_source must be an explicit boolean")
        if type(manifest.get("source_stable")) is not bool:
            raise ValueError("source_stable must be an explicit boolean")
        if type(manifest.get("captured_source_matches_before")) is not bool:
            raise ValueError("captured source binding must be an explicit boolean")
        if not manifest["include_source"] and any(name.startswith("source/") for name in names):
            raise ValueError("source members conflict with include_source=false")
        if set(names) != set(manifest["entries"]) | {"MANIFEST.json"}:
            raise ValueError("manifest member set differs")
        for name, expected in manifest["entries"].items():
            ArtifactReference(sha256=expected["sha256"], role="manifest-entry")
            if type(expected["bytes"]) is not int or expected["bytes"] < 0:
                raise ValueError("manifest entry bytes must be a nonnegative integer")
            payload = bundle.read(name)
            if len(payload) != expected["bytes"] or hashlib.sha256(payload).hexdigest() != expected["sha256"]:
                raise ValueError("bundle entry integrity failure")
        for key in ("source_before", "source_after"):
            if digest(manifest[key]["files"]) != manifest[key]["sha256"]:
                raise ValueError("source fingerprint integrity failure")
        if manifest["source_stable"] and manifest["source_before"] != manifest["source_after"]:
            raise ValueError("stable source claim has differing fingerprints")
        if manifest["include_source"]:
            captured_matches = all(
                name in manifest["entries"] and manifest["entries"][name]["sha256"] == expected
                for relative, expected in manifest["source_before"]["files"].items()
                for name in ("source/" + relative,)
            )
            if captured_matches != manifest["captured_source_matches_before"]:
                raise ValueError("captured source binding differs from declared fingerprint")
            if manifest["source_stable"] and not captured_matches:
                raise ValueError("stable bundle contains different execution source bytes")
        if version == "1.1.0":
            _verify_closure(bundle, manifest)
    return {
        "status": "completed",
        "verified": True,
        "sha256": hashlib.sha256(archive_bytes).hexdigest(),
        "entries": len(names),
        "source_stable": manifest["source_stable"],
        "artifact_closure_verified": True if version == "1.1.0" else None,
    }


def _verify_closure(bundle, manifest):
    """Recompute selected reference closure using archive bytes only."""

    def selected(name, maximum):
        values = manifest.get(name)
        if not isinstance(values, list) or len(values) > maximum:
            raise ValueError("bundle selections must be unique and bounded")
        if any(not isinstance(value, str) or not value or Path(value).name != value for value in values):
            raise ValueError("invalid bundle selection identity")
        if len(set(values)) != len(values):
            raise ValueError("bundle selections must be unique and bounded")
        return values

    def load(name):
        try:
            return loads(bundle.read(name))
        except KeyError as error:
            raise ValueError("missing selected evidence reference") from error

    def load_selection(field, folder):
        values = []
        for identity in selected(field, 1000):
            value = load(f"results/{folder}/{identity}.json")
            if value["id"] != identity:
                raise ValueError("selected evidence identity differs from its filename")
            values.append(value)
        return values

    runs = load_selection("run_ids", "runs")
    records = load_selection("record_ids", "records")
    for kind, values in (("runs", runs), ("records", records)):
        expected = {f"results/{kind}/{value['id']}.json" for value in values}
        actual = {name for name in manifest["entries"] if name.startswith(f"results/{kind}/")}
        if expected != actual:
            raise ValueError("selected evidence identities differ from bundle members")
    if len(records) != manifest["retained_records"]:
        raise ValueError("retained record count differs from selected records")

    def load_file(reference):
        try:
            payload = bundle.read("results/files/" + reference.sha256)
        except KeyError as error:
            raise ValueError("missing selected file reference") from error
        if len(payload) != reference.bytes or hashlib.sha256(payload).hexdigest() != reference.sha256:
            raise ValueError("file reference integrity failure")
        return payload

    def load_artifact(key):
        name = f"results/artifacts/{key}.json"
        try:
            payload = bundle.read(name)
        except KeyError as error:
            raise ValueError("missing selected evidence reference") from error
        if hashlib.sha256(payload).hexdigest() != key:
            raise ValueError("artifact member bytes differ from CAS identity")
        return loads(payload)

    closure = evidence_closure(
        runs, records, load_artifact, load_file, maximum_artifact_bytes=MAX_FILE_BYTES
    )
    if closure["audit"] != manifest.get("artifact_closure"):
        raise ValueError("artifact closure audit differs from selected evidence")
    expected = {f"results/artifacts/{key}.json" for key in closure["artifacts"]} | {
        f"results/files/{key}" for key in closure["files"]
    }
    actual = {
        name for name in manifest["entries"] if name.startswith(("results/artifacts/", "results/files/"))
    }
    if expected != actual:
        raise ValueError("artifact/file member set differs from explicit closure")
    bindings = {
        run["id"]: {
            "execution_source_sha256": (run.get("result") or {})
            .get("target", {})
            .get("execution_source", {})
            .get("sha256"),
            "captured_execution_source": bool(
                manifest["include_source"]
                and manifest["source_stable"]
                and (run.get("result") or {}).get("target", {}).get("source_stable_during_run") is True
                and (run.get("result") or {}).get("target", {}).get("execution_source", {}).get("sha256")
                == manifest["source_before"]["sha256"]
            ),
        }
        for run in runs
    }
    if bindings != manifest["run_source_bindings"]:
        raise ValueError("historical run source bindings differ from retained results")
