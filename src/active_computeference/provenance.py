"""Bounded actual-source fingerprints and retained import verification."""

import io
import re
import zipfile
from hashlib import sha256
from pathlib import Path, PurePosixPath

from .files import read_project_regular
from .json_codec import loads
from .paths import project_root
from .store import digest

CONTROL_BYTES = 1024 * 1024
SOURCE_FILE_BYTES = 16_000_000
ARCHIVE_TOTAL_BYTES = 64_000_000
ORIGINAL_ATTACHMENTS = {
    "GNN_Compute_Stack_v2_2026-10-17.zip",
    "gnn_revision_hardware.csv",
    "GNN_Compute_Stack_Specification_v2.html",
    "gnn_revision_software.csv",
    "GNN_Compute_Stack_Specification_v2.md",
}


def source_identity(root: Path | None = None) -> dict:
    root = (root or project_root()).resolve()
    files = {}
    total = 0
    for name in (
        "src",
        "models",
        "profiles",
        "backends",
        "lab",
        "provenance",
        "schemas",
        "data",
        "pyproject.toml",
        "uv.lock",
        "experiment_plan.yaml",
        "domain_profile.yaml",
    ):
        target = root / name
        if target.is_symlink():
            raise ValueError("source identity refuses symlinked execution inputs")
        candidates = target.rglob("*") if target.is_dir() else [target]
        for path in candidates:
            if "__pycache__" in path.parts or path.suffix in (".pyc", ".pyo") or path.name.startswith("."):
                continue
            if path.is_symlink():
                raise ValueError("source identity refuses symlinked execution inputs")
            if not path.is_file():
                continue
            size = path.stat().st_size
            if size > 16_000_000 or total + size > 64_000_000 or len(files) >= 4096:
                raise ValueError("execution source identity exceeds bounded limits")
            payload = read_project_regular(root, path.relative_to(root), min(16_000_000, 64_000_000 - total))
            total += len(payload)
            files[str(path.relative_to(root))] = sha256(payload).hexdigest()
    return {"sha256": digest(files), "files": files}



def _basename(value):
    if (
        not isinstance(value, str) or not value or value in (".", "..")
        or "/" in value or "\\" in value or "\x00" in value or len(value.encode()) > 4096
    ):
        raise ValueError("source manifest must contain safe basenames")
    return value


def _sha(value):
    if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
        raise ValueError("source integrity requires an exact SHA-256 digest")
    return value


def _upstream_path(value, package):
    if not isinstance(value, str) or "\\" in value:
        raise ValueError("upstream provenance cannot escape its package")
    path = PurePosixPath(value)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("upstream provenance cannot escape its package")
    try:
        relative = path.relative_to("src/active_computeference")
    except ValueError as error:
        raise ValueError("upstream provenance cannot escape its package") from error
    if relative.parts[:2] != ("_vendor", package) or len(relative.parts) < 3:
        raise ValueError("upstream provenance cannot escape its vendored package")
    return Path(*relative.parts)


def _upstream_manifest(root, manifest_name, package, license_name, notices=()):
    upstream = loads(read_project_regular(root, f"provenance/{manifest_name}", CONTROL_BYTES))
    if not isinstance(upstream, dict) or not isinstance(upstream.get("files"), list):
        raise ValueError("upstream provenance must declare bounded file identities")
    if not 1 <= len(upstream["files"]) <= 256:
        raise ValueError("upstream provenance file count exceeds its bounded scope")
    selected = []
    for item in upstream["files"]:
        if not isinstance(item, dict):
            raise ValueError("upstream provenance file metadata must be an object")
        selected.append((_upstream_path(item.get("local_path"), package), _sha(item.get("local_sha256"))))
    if len({path for path, _ in selected}) != len(selected):
        raise ValueError("upstream provenance duplicates a selected file")
    license_path = f"src/active_computeference/_vendor/{package}/{license_name}"
    if upstream.get("license_path") != license_path:
        raise ValueError("upstream license must resolve to the retained vendored record")
    selected.append((_upstream_path(license_path, package), _sha(upstream.get("license_sha256"))))
    notice_metadata = upstream.get("notices", [])
    if not isinstance(notice_metadata, list) or len(notice_metadata) != len(notices):
        raise ValueError("upstream provenance must declare its exact notice inventory")
    for entry, name in zip(notice_metadata, notices, strict=True):
        path = f"src/active_computeference/_vendor/{package}/{name}"
        if not isinstance(entry, dict) or entry.get("local_path") != path or entry.get("upstream_path") != name:
            raise ValueError("upstream notice must resolve to the retained vendored record")
        selected.append((_upstream_path(path, package), _sha(entry.get("local_sha256"))))
    revision = upstream.get("commit")
    if not isinstance(revision, str) or re.fullmatch(r"[0-9a-f]{40}", revision) is None:
        raise ValueError("upstream revision is unavailable")
    return revision, selected


def verify_sources() -> dict:
    """Verify retained bytes without opening unchecked links or corrupt archives."""
    root = project_root()
    required = (
        "provenance/source-package.json",
        "provenance/research-package/MANIFEST.json",
    )
    missing = [name for name in required if not (root / name).is_file()]
    if missing:
        return {
            "status": "unavailable",
            "outcome": "unavailable",
            "error": {
                "type": "FileNotFoundError",
                "message": "retained provenance inputs are absent from this checkout",
                "paths": missing,
            },
            "scope": "retained source integrity; no upstream freshness or scientific qualification claim",
        }
    source = loads(read_project_regular(root, "provenance/source-package.json", CONTROL_BYTES))
    if not isinstance(source, dict) or not isinstance(source.get("attachments"), dict):
        raise ValueError("source package must declare bounded attachment identities")
    attachments = source["attachments"]
    if not 1 <= len(attachments) <= 64:
        raise ValueError("source attachment count exceeds its bounded scope")
    for name, expected in attachments.items():
        _basename(name)
        _sha(expected)
    if not ORIGINAL_ATTACHMENTS <= set(attachments):
        raise ValueError("source package must preserve the original attachment scope")
    template = source.get("template")
    if not isinstance(template, dict) or template.get("license_path") != "provenance/LICENSE.template":
        raise ValueError("template license must resolve to the retained provenance record")
    _sha(template.get("license_sha256"))
    if not isinstance(template.get("head"), str) or not template["head"]:
        raise ValueError("template revision is unavailable")
    manifest_raw = read_project_regular(root, "provenance/research-package/MANIFEST.json", CONTROL_BYTES)
    manifest = loads(manifest_raw)
    if not isinstance(manifest, dict) or len(manifest) != 10:
        raise ValueError("source manifest must retain the ten-file research package")
    for name, expected in manifest.items():
        _basename(name)
        if not isinstance(expected, dict):
            raise ValueError("source file metadata must be an object")
        _sha(expected.get("sha256"))
        size = expected.get("bytes")
        if type(size) is not int or not 0 <= size <= SOURCE_FILE_BYTES:
            raise ValueError("source file byte length must be a bounded integer")
    historical_revision, historical_files = _upstream_manifest(
        root, "upstream_gnn.json", "upstream_gnn", "LICENSE.upstream.md"
    )
    active_revision, active_files = _upstream_manifest(
        root, "upstream_gnn_v6.json", "upstream_gnn_v6", "LICENSE", ("NOTICE", "REUSE.toml")
    )
    checks = []

    def check(base, relative, expected, label, size=None):
        try:
            raw = read_project_regular(base, relative, SOURCE_FILE_BYTES if size is None else size)
            passed = sha256(raw).hexdigest() == expected and (size is None or len(raw) == size)
            checks.append({"source": label, "outcome": "passed" if passed else "failed"})
            return raw if passed else None
        except OSError:
            checks.append({"source": label, "outcome": "unavailable"})
        except ValueError:
            checks.append({"source": label, "outcome": "failed"})
        return None

    archive_payload = None
    for name, expected in attachments.items():
        payload = check(root, "provenance/attachments/" + name, expected, "attachment/" + name)
        if name == "GNN_Compute_Stack_v2_2026-10-17.zip":
            archive_payload = payload
        if (root / name).exists() or (root / name).is_symlink():
            check(root, name, expected, "original/" + name)
    check(root, template["license_path"], template["license_sha256"], "template/license")
    archive_outcome = "unavailable"
    if archive_payload is not None:
        try:
            with zipfile.ZipFile(io.BytesIO(archive_payload)) as archive:
                members = archive.infolist()
                if len(members) != 11 or {item.filename for item in members} != set(manifest) | {"MANIFEST.json"}:
                    raise ValueError("original ZIP member set differs from the eleven-file package")
                if sum(item.file_size for item in members) > ARCHIVE_TOTAL_BYTES:
                    raise ValueError("retained archive exceeds its uncompressed budget")
                for item in members:
                    _basename(item.filename)
                    maximum = CONTROL_BYTES if item.filename == "MANIFEST.json" else SOURCE_FILE_BYTES
                    if item.file_size > maximum or item.is_dir():
                        raise ValueError("retained archive member exceeds its bounded regular-file scope")
                archive_outcome = "passed" if archive.read("MANIFEST.json") == manifest_raw else "failed"
        except (OSError, ValueError, zipfile.BadZipFile, RuntimeError):
            archive_outcome = "failed"
    checks.append({"source": "research-package/MANIFEST.json", "outcome": archive_outcome})
    for name, expected in manifest.items():
        check(root, "provenance/research-package/" + name, expected["sha256"], "research-package/" + name, expected["bytes"])
    package = Path(__file__).resolve().parent
    for relative, expected in historical_files + active_files:
        label = (
            "upstream/license"
            if relative.as_posix() == "_vendor/upstream_gnn/LICENSE.upstream.md"
            else "upstream/" + relative.as_posix()
        )
        check(package, relative, expected, label)
    return {
        "status": "completed",
        "outcome": "passed" if all(item["outcome"] == "passed" for item in checks) else "failed",
        "checks": checks,
        "template_revision": template["head"],
        "upstream_revision": active_revision,
        "historical_upstream_revision": historical_revision,
        "scope": "retained source integrity; no upstream freshness or scientific qualification claim",
    }
