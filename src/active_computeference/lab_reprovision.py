"""Reviewed, reversible in-place reprovisioning of the fixed root network helper (host-side).

Lima reruns ``mode: system`` provision scripts from the instance's *stored* configuration on
every start, so the root-owned network helper and launcher change only when that stored copy
changes.  This module replaces exactly one stored provision entry (the network helper script,
``provision[2]``) with the reviewed entry from ``lab/lima.yaml`` and restarts the same instance:
disk, guest state and every other instance setting are preserved; nothing is deleted or
recreated.

Bounded, predefined operations only; no caller-supplied shell, argv, path or expression:

* ``plan``     read-only: binds the stored-config bytes, candidate config, helper/launcher bytes
               and the exact planned stored bytes into one content-addressed plan with an exact
               confirmation phrase.
* ``apply``    under that phrase, an explicit no-active-VM-job confirmation, an exclusive host lock
               and a guest probe showing no execution or source publication: back up the original
               and stage the planned bytes (exclusive, verified, short Lima-valid names),
               ``limactl validate --fill`` both and require Lima's filled views to differ only in
               ``provision[2].script``, write a pre-stop record, capture the boot and installed
               identities, ``limactl stop`` -> atomically replace the stored file -> ``limactl
               start`` -> verify the installed helper/launcher/pin digests and a new boot.  Any
               failure or error after the stop restores the original bytes and restarts (automatic
               rollback); the outcome is then a failed setup, never a result.
* ``rollback`` manual recovery bound to an apply record (its plan_id phrase, backup and planned
               digests), under the same idle confirmation, host lock and guest probe: require the
               backup to carry the reviewed v1 entry and to differ from the stored planned bytes only
               in that entry, validate it, restore it only over the exact planned bytes, restart, and
               verify the v1 helper/launcher on a new boot.  Automatic rollback reports
               ``rolled-back`` only when it observes the same.

The planned stored bytes are the original bytes with only the one ``script`` scalar replaced
(located by YAML node marks).  The plan proves every byte outside that scalar is unchanged and
that the parsed result equals the original with exactly ``provision[2].script`` replaced.
``limactl edit --set`` is not used: on Lima 2.3.0 it fails closed on this instance's stored
configuration for any expression ("Retain Line Breaks ... bufio.Scanner: token too long").

Applying invalidates every qualification bound to the previous boot; requalification is a
separate, explicit step.  The VM is driven only by its sole executor (Orchestrator); this module
never runs on the guest and never changes S06 runtime admission.
"""
from __future__ import annotations

import argparse
import base64
import contextlib
import fcntl
import hashlib
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path

import yaml

from .lab import INSTANCE, command, is_guest
from .paths import project_root

SCHEMA_VERSION = "active-computeference.lab-reprovision-network-helper.v1"
PROVISION_INDEX = 2
HELPER_GUEST = "/opt/computeference/network-experiment.py"
LAUNCHER_GUEST = "/usr/local/sbin/computeference-network-action"
PIN_GUEST = "/opt/computeference/network-experiment.sha256"
BOOT_GUEST = "/proc/sys/kernel/random/boot_id"
# Every guest execution holds a shared flock on this file and source publication holds it
# exclusively (execution.run, worker, lab.publish_source); a non-blocking exclusive attempt from a
# read-only descriptor therefore observes any of them without creating or changing anything.
GUEST_SOURCE_LOCK = "/tmp/active-computeference-source.lock"
IDLE_PROBE = ("import fcntl, os, sys\n"
              f"path = {GUEST_SOURCE_LOCK!r}\n"
              "try:\n    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)\n"
              "except FileNotFoundError:\n    print('idle'); sys.exit(0)\n"
              "try:\n    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
              "except BlockingIOError:\n    print('busy'); sys.exit(0)\n"
              "print('idle')\n")
# Exact previously reviewed helper and launcher pairs eligible for in-place replacement.
EXPECTED_STORED_HELPER_SHA256 = "375905a43811c84c607f9ae6ede72def74bc3b1358b84e71942d7a587b53a150"
EXPECTED_STORED_LAUNCHER_SHA256 = "b551d913e58334e789d066908abd422bea72ac6e0f3cb804a356052ad17aa381"
PRE_PHASE_GATE_HELPER_SHA256 = "5d5c04c04ae43c868e00b6e556471c7fbbd20cdd2c8646547e7a868fa5ba08ba"
PRE_PHASE_GATE_LAUNCHER_SHA256 = "efd36a9302fc46f0db698c76c34586d988778e4479258791518ae409b96b31df"
SIGNED_PHASE_GATE_LAUNCHER_SHA256 = "9599dfae801994f7f807307e02dab561bb0c5ed2f611df69a5d05ffa50e70279"
ARGV = {"stop": ["limactl", "stop", INSTANCE], "start": ["limactl", "start", "--tty=false", INSTANCE]}
TIMEOUTS = {"stop": 180, "validate": 60, "start": 1800, "shell": 60, "list": 15}
BASE64 = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=")

Runner = Callable[[list[str], int], dict]


class ReprovisionRefused(ValueError):
    """A precondition or negative admission control refused the operation."""


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def stored_config_path() -> Path:
    return Path.home() / ".lima" / INSTANCE / "lima.yaml"


def _regular_bytes(path: Path) -> bytes:
    if path.is_symlink() or not path.is_file():
        raise ReprovisionRefused(f"{path.name} must be a regular, non-symlink file")
    return path.read_bytes()


def _payload_digests(script: str) -> dict:
    """Helper/launcher bytes the provision script installs (its two base64 literals, in order)."""
    blobs = [base64.b64decode(token, validate=True) for token in script.split("'")
             if len(token) > 64 and set(token) <= BASE64]
    if len(blobs) != 2:
        raise ReprovisionRefused("provision entry must embed exactly the helper and launcher payloads")
    return {"helper_sha256": _sha(blobs[0]), "launcher_sha256": _sha(blobs[1])}


def _approved_previous(payload: dict) -> bool:
    return (payload["helper_sha256"], payload["launcher_sha256"]) in {
        (EXPECTED_STORED_HELPER_SHA256, EXPECTED_STORED_LAUNCHER_SHA256),
        (PRE_PHASE_GATE_HELPER_SHA256, PRE_PHASE_GATE_LAUNCHER_SHA256),
        (PRE_PHASE_GATE_HELPER_SHA256, SIGNED_PHASE_GATE_LAUNCHER_SHA256),
    }


def _script_span(text: str, *, index: int) -> tuple[int, int]:
    root = yaml.compose(text)
    provision = next(value for key, value in root.value if key.value == "provision")
    node = next(value for key, value in provision.value[index].value if key.value == "script")
    if not isinstance(node, yaml.ScalarNode):
        raise ReprovisionRefused("provision script must be one scalar")
    return node.start_mark.index, node.end_mark.index


def planned_stored_text(stored_text: str, script: str) -> str:
    """Original stored text with only ``provision[2].script`` replaced (deterministic, verified)."""
    start, end = _script_span(stored_text, index=PROVISION_INDEX)
    fragment = yaml.safe_dump({"provision": [{"mode": "system", "script": script}]}, sort_keys=False, width=4096)
    inner_start, inner_end = _script_span(fragment, index=0)
    scalar = fragment[inner_start:inner_end]
    text = stored_text[:start] + scalar + stored_text[end:]
    original = yaml.safe_load(stored_text)
    expected = {**original, "provision": list(original["provision"])}
    expected["provision"][PROVISION_INDEX] = {**original["provision"][PROVISION_INDEX], "script": script}
    if yaml.safe_load(text) != expected or text[:start] != stored_text[:start] \
            or text[start + len(scalar):] != stored_text[end:]:
        raise ReprovisionRefused("planned stored configuration is not exactly the single reviewed entry change")
    return text


def plan(*, stored_path: Path | None = None, root: Path | None = None) -> dict:
    """Read-only, content-addressed plan for the one reviewed provision-entry replacement."""
    if is_guest():
        raise ReprovisionRefused("reprovisioning runs on the host only")
    root = Path(root or project_root())
    stored_path = Path(stored_path or stored_config_path())
    stored_raw = _regular_bytes(stored_path)
    candidate_raw = _regular_bytes(root / "lab/lima.yaml")
    helper, launcher = (_regular_bytes(root / "lab" / name) for name in ("network_experiment.py", "network-action.py"))
    stored, candidate = yaml.safe_load(stored_raw), yaml.safe_load(candidate_raw)
    if not all(isinstance(doc, dict) and isinstance(doc.get("provision"), list) for doc in (stored, candidate)):
        raise ReprovisionRefused("stored and candidate configurations must declare provision lists")
    if len(stored["provision"]) != len(candidate["provision"]) or len(stored["provision"]) <= PROVISION_INDEX:
        raise ReprovisionRefused("provision entry count differs; only one entry may change in place")
    differing = [i for i, (a, b) in enumerate(zip(stored["provision"], candidate["provision"])) if a != b]
    old_entry, new_entry = stored["provision"][PROVISION_INDEX], candidate["provision"][PROVISION_INDEX]
    if any(not isinstance(entry, dict) or entry.get("mode") != "system" or set(entry) != {"mode", "script"}
           for entry in (old_entry, new_entry)):
        raise ReprovisionRefused("the replaced entry must be the system network-helper provision script")
    old_payload, new_payload = _payload_digests(old_entry["script"]), _payload_digests(new_entry["script"])
    expected_new = {"helper_sha256": _sha(helper), "launcher_sha256": _sha(launcher)}
    if new_payload != expected_new or expected_new["helper_sha256"] not in new_entry["script"]:
        raise ReprovisionRefused("candidate provision entry does not embed the reviewed helper, launcher and pin")
    if not differing:
        raise ReprovisionRefused("stored configuration already holds the candidate entry; nothing to apply")
    if differing != [PROVISION_INDEX]:
        raise ReprovisionRefused(f"provision entries {differing} differ; only entry {PROVISION_INDEX} may change")
    if not _approved_previous(old_payload):
        raise ReprovisionRefused("stored helper/launcher is not a reviewed source; refusing an unknown transition")
    planned = planned_stored_text(stored_raw.decode(), new_entry["script"]).encode()
    body = {"schema_version": SCHEMA_VERSION, "instance": INSTANCE, "provision_index": PROVISION_INDEX,
            "stored_config": {"path": str(stored_path), "sha256": _sha(stored_raw), "bytes": len(stored_raw)},
            "planned_stored_config": {"sha256": _sha(planned), "bytes": len(planned)},
            "candidate_config_sha256": _sha(candidate_raw),
            "old": {**old_payload, "entry_sha256": _sha(old_entry["script"].encode())},
            "new": {**new_payload, "entry_sha256": _sha(new_entry["script"].encode())},
            "preserved_settings": sorted(k for k in stored if k != "provision"),
            "instance_overrides_kept": sorted(k for k in set(stored) | set(candidate)
                                              if k != "provision" and stored.get(k) != candidate.get(k))}
    body["plan_id"] = _sha(json.dumps(body, sort_keys=True).encode())
    body["confirmation"] = f"reprovision {INSTANCE} network helper {body['plan_id'][:16]}"
    body["argv"] = ARGV
    return body


def _probe(run: Runner) -> dict:
    """Installed helper/launcher digests, pin and boot identity (fixed read-only guest argv)."""
    sums = run(["limactl", "shell", INSTANCE, "sha256sum", HELPER_GUEST, LAUNCHER_GUEST], TIMEOUTS["shell"])
    pin = run(["limactl", "shell", INSTANCE, "cat", PIN_GUEST], TIMEOUTS["shell"])
    boot = run(["limactl", "shell", INSTANCE, "cat", BOOT_GUEST], TIMEOUTS["shell"])
    digests = dict(reversed(line.split()) for line in sums.get("stdout", "").splitlines() if len(line.split()) == 2)
    return {"status": "completed" if all(r.get("status") == "completed" for r in (sums, pin, boot)) else "failed",
            "helper_sha256": digests.get(HELPER_GUEST), "launcher_sha256": digests.get(LAUNCHER_GUEST),
            "pin": pin.get("stdout", "").strip() or None, "boot_id": boot.get("stdout", "").strip() or None}


def _instance_status(run: Runner) -> str | None:
    result = run(["limactl", "list", INSTANCE, "--format={{.Status}}"], TIMEOUTS["list"])
    if result.get("status") != "completed":
        return None
    return result.get("stdout", "").strip() or None


def _exclusive(path: Path, raw: bytes, mode: int) -> Path:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), mode)
    try:
        os.write(descriptor, raw)
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    return path


def _preserve(evidence_dir: Path, name: str, raw: bytes, mode: int = 0o400) -> Path:
    evidence_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        target = _exclusive(evidence_dir / name, raw, mode)
    except FileExistsError as error:
        raise ReprovisionRefused(f"{name} already exists; preserved evidence is never overwritten") from error
    if _sha(target.read_bytes()) != _sha(raw):
        raise ReprovisionRefused(f"{name} does not verify after writing")
    return target


def _record(evidence_dir: Path, name: str, receipt: dict) -> Path:
    return _preserve(evidence_dir, name, (json.dumps(receipt, sort_keys=True, indent=1) + "\n").encode(), 0o444)


def backup_name(digest: str) -> str:
    """Evidence names stay short: Lima derives an identifier (at most 76 characters) from them."""
    return f"stored-{digest[:16]}.yaml"


def staged_name(digest: str) -> str:
    return f"planned-{digest[:16]}.yaml"


def _temporary(stored_path: Path) -> Path:
    return stored_path.with_name(f".{stored_path.name}.reprovision.tmp")


def _require_no_leftover(stored_path: Path) -> None:
    temporary = _temporary(stored_path)
    if temporary.exists() or temporary.is_symlink():
        raise ReprovisionRefused(f"{temporary.name} is left over from an earlier run; inspect it before retrying")


@contextlib.contextmanager
def _host_lock(stored_path: Path):
    """Exclusive, non-blocking host lock: one reprovision or rollback per instance at a time.

    A separate lock file beside the stored configuration; never the instance directory itself,
    which Lima's own commands may lock while this operation runs ``limactl stop``/``start``.
    """
    lock = stored_path.with_name(f".{stored_path.name}.reprovision.lock")
    descriptor = os.open(lock, os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ReprovisionRefused("another reprovision or rollback holds this instance; nothing was changed") from error
        yield
    finally:
        os.close(descriptor)


def _require_guest_idle(run: Runner) -> str:
    """Refuse unless the guest shows no execution or source publication (fixed read-only probe)."""
    result = run(["limactl", "shell", INSTANCE, "python3", "-c", IDLE_PROBE], TIMEOUTS["shell"])
    observed = str(result.get("stdout", "")).strip()
    if result.get("status") != "completed" or observed != "idle":
        raise ReprovisionRefused("the guest reports an active VM job or source publication, or could not be checked "
                                 f"({observed or result.get('status')}); nothing was changed")
    return f"idle: no holder of {GUEST_SOURCE_LOCK}"


def _filled(run: Runner, path: Path, role: str) -> dict:
    result = run(["limactl", "validate", "--fill", str(path)], TIMEOUTS["validate"])
    if result.get("status") != "completed":
        raise ReprovisionRefused(f"limactl validate refused the {role} stored configuration; nothing was changed")
    try:
        document = yaml.safe_load(result.get("stdout", ""))
    except yaml.YAMLError as error:
        raise ReprovisionRefused(f"limactl validate --fill output for the {role} configuration is unreadable") from error
    if not isinstance(document, dict) or not isinstance(document.get("provision"), list) \
            or len(document["provision"]) <= PROVISION_INDEX or not isinstance(document["provision"][PROVISION_INDEX], dict):
        raise ReprovisionRefused(f"limactl validate --fill output for the {role} configuration has no provision entry")
    return document


def _validate_transition(run: Runner, original: Path, planned: Path, script: str) -> dict:
    """Lima's own validation of both files, and its filled view differing only in ``provision[2].script``.

    The original is the configuration the running instance was started from, so every setting the
    driver checks (vmType, mounts, networks, resources ...) is one it already accepted; the filled
    comparison proves the planned file leaves all of them unchanged.
    """
    before, after = _filled(run, original, "original"), _filled(run, planned, "planned")
    expected = {**before, "provision": list(before["provision"])}
    expected["provision"][PROVISION_INDEX] = {**before["provision"][PROVISION_INDEX], "script": script}
    if after != expected:
        raise ReprovisionRefused("Lima's filled view of the planned configuration differs beyond provision[2].script")
    return {"limactl_validate": "original and planned accepted", "filled_difference": f"provision[{PROVISION_INDEX}].script only",
            "original_filled_sha256": _sha(json.dumps(before, sort_keys=True).encode()),
            "planned_filled_sha256": _sha(json.dumps(after, sort_keys=True).encode())}


def _replace(stored_path: Path, raw: bytes, digest: str) -> bool:
    """Atomically replace the stored configuration (same directory and mode, fsynced)."""
    if _sha(raw) != digest:
        raise ReprovisionRefused("replacement bytes do not match their recorded digest")
    temporary = _temporary(stored_path)
    _exclusive(temporary, raw, 0o600)
    try:
        os.chmod(temporary, stored_path.stat().st_mode & 0o777)
        os.replace(temporary, stored_path)
    except BaseException:
        temporary.unlink(missing_ok=True)  # only this call's own staging copy; the stored file is untouched
        raise
    directory = os.open(stored_path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)
    return _sha(stored_path.read_bytes()) == digest


def _restore(stored_path: Path, backup: Path, digest: str) -> bool:
    return _replace(stored_path, _regular_bytes(backup), digest)


class _Run:
    """Records each fixed lifecycle step and its outcome in the receipt."""

    def __init__(self, run: Runner, receipt: dict):
        self.run, self.receipt = run, receipt

    def __call__(self, name: str) -> bool:
        result = self.run(ARGV[name], TIMEOUTS[name])
        self.receipt["steps"].append({"step": name, "argv": ARGV[name], "status": result.get("status"),
                                      "returncode": result.get("returncode"),
                                      "stderr": str(result.get("stderr", ""))[-4000:]})
        return result.get("status") == "completed"


def _stop(step: _Run, run: Runner) -> bool | str:
    """Stop the instance and confirm Stopped; any failure, including an error, is a reason string."""
    try:
        if step("stop") and _instance_status(run) == "Stopped":
            return True
        return "instance did not stop"
    except Exception as error:  # noqa: BLE001 - nothing was changed yet; recorded, never raised
        return f"stop interrupted ({type(error).__name__}: {error})"


def _require_reviewed_original(backup_raw: bytes, stored_raw: bytes) -> dict:
    """Verify the original payload and exact one-entry restoration."""
    try:
        backup_text, stored_text = backup_raw.decode(), stored_raw.decode()
        entry = yaml.safe_load(backup_text)["provision"][PROVISION_INDEX]["script"]
        current_script = yaml.safe_load(stored_text)["provision"][PROVISION_INDEX]["script"]
        payload = _payload_digests(entry)
        exact = _approved_previous(payload) and (
            _sha(planned_stored_text(backup_text, current_script).encode()) == _sha(stored_raw)
        )
    except (UnicodeDecodeError, yaml.YAMLError, KeyError, IndexError, TypeError, ValueError,
            StopIteration, AttributeError) as error:
        raise ReprovisionRefused(f"backup is not the reviewed original of the stored configuration ({error}); "
                                 "nothing was stopped or changed") from error
    if not exact:
        raise ReprovisionRefused("backup is not the reviewed v1 original of the stored configuration; nothing was "
                                 "stopped or changed")
    return payload


def _finish(evidence_dir: Path, prefix: str, receipt: dict, outcome: str, reasons: list[str]) -> dict:
    receipt.update(outcome=outcome, reasons=reasons)
    try:
        _record(evidence_dir, f"{prefix}-{receipt['plan_id'][:16]}-{outcome}.json", receipt)
    except (OSError, ReprovisionRefused) as error:  # the receipt is still returned and printed
        receipt["receipt_write_error"] = str(error)
    return receipt


def apply(frozen: dict, confirmation: str, evidence_dir: Path, *, idle: bool, run: Runner = command,
          stored_path: Path | None = None, root: Path | None = None) -> dict:
    """Apply one frozen plan under its exact phrase; roll back automatically on any failure after the stop."""
    if is_guest():
        raise ReprovisionRefused("reprovisioning runs on the host only")
    if idle is not True:
        raise ReprovisionRefused("the sole VM executor must confirm no active VM job before reprovisioning")
    stored_path = Path(stored_path or stored_config_path())
    with _host_lock(stored_path):
        current = plan(stored_path=stored_path, root=root)
        if current["plan_id"] != frozen.get("plan_id"):
            raise ReprovisionRefused("plan is stale: stored or candidate bytes changed since review")
        if confirmation != current["confirmation"]:
            raise ReprovisionRefused("confirmation phrase does not match the frozen plan")
        return _apply_locked(current, Path(evidence_dir), run, stored_path, Path(root or project_root()))


def _apply_locked(current: dict, evidence_dir: Path, run: Runner, stored_path: Path, root: Path) -> dict:
    if _instance_status(run) != "Running":
        raise ReprovisionRefused("instance must be running so pre-change identities can be captured")
    guest_idle = _require_guest_idle(run)
    _require_no_leftover(stored_path)
    original_raw = _regular_bytes(stored_path)
    original_digest = _sha(original_raw)
    if original_digest != current["stored_config"]["sha256"]:  # pragma: no cover - plan() just read it under the lock
        raise ReprovisionRefused("plan is stale: the stored configuration changed after planning")
    before = _probe(run)
    if before["status"] != "completed" or before["helper_sha256"] != current["old"]["helper_sha256"] \
            or before["launcher_sha256"] != current["old"]["launcher_sha256"]:
        raise ReprovisionRefused("installed helper/launcher do not match the stored reviewed entry; refusing")
    script = yaml.safe_load((root / "lab/lima.yaml").read_bytes())["provision"][PROVISION_INDEX]["script"]
    planned = planned_stored_text(original_raw.decode(), script).encode()
    planned_digest = _sha(planned)
    if planned_digest != current["planned_stored_config"]["sha256"]:  # pragma: no cover - plan() just bound it
        raise ReprovisionRefused("planned stored bytes changed since review")
    backup = _preserve(evidence_dir, backup_name(original_digest), original_raw)
    staged = _preserve(evidence_dir, staged_name(planned_digest), planned)
    validation = _validate_transition(run, backup, staged, script)
    receipt = {"schema_version": SCHEMA_VERSION, "kind": "reprovision", "plan_id": current["plan_id"],
               "instance": INSTANCE, "guest_idle": guest_idle, "validation": validation,
               "backup": {"path": str(backup), "sha256": original_digest},
               "planned": {"path": str(staged), "sha256": planned_digest}, "before": before, "steps": [],
               "rollback_confirmation": rollback_phrase(current["plan_id"]),
               "invalidates": {"boot_id": before["boot_id"],
                               "scope": "every qualification, parity and guest-test receipt bound to this boot is "
                                        "historical; requalify on the new boot before admitting new work"}}
    # Written before the stop so that a manual rollback has a bound record even if this process dies.
    _record(evidence_dir, f"reprovision-{current['plan_id'][:16]}-started.json", receipt)
    step = _Run(run, receipt)

    def finish(outcome, reasons):
        return _finish(evidence_dir, "reprovision", receipt, outcome, reasons)

    def rollback(reasons):
        state = receipt["rollback"] = {"restored": False, "started": False, "after": {"status": "failed"}}
        try:
            if _instance_status(run) == "Running":
                step("stop")
            if _instance_status(run) != "Stopped":
                reasons = [*reasons, "instance did not stop; the original configuration was not restored"]
            else:
                try:
                    state["restored"] = _restore(stored_path, backup, original_digest)
                except (OSError, ReprovisionRefused) as error:
                    reasons = [*reasons, f"restore failed: {error}"]
                if state["restored"]:  # never start a configuration that was not restored
                    state["started"] = step("start")
                if state["started"]:
                    state["after"] = _probe(run)
        except Exception as error:  # noqa: BLE001 - every failure is recorded, never raised past a stopped VM
            reasons = [*reasons, f"rollback interrupted: {type(error).__name__}: {error}"]
        after = state["after"]
        state["old_helper_restored"] = after.get("helper_sha256") == current["old"]["helper_sha256"]
        state["old_launcher_restored"] = after.get("launcher_sha256") == current["old"]["launcher_sha256"]
        seen = {before["boot_id"], (receipt.get("after") or {}).get("boot_id")}
        state["new_boot"] = bool(after.get("boot_id")) and after.get("boot_id") not in seen
        if state["restored"] and state["started"] and after.get("status") == "completed" \
                and state["old_helper_restored"] and state["old_launcher_restored"] and state["new_boot"]:
            return finish("rolled-back", reasons)
        if state["started"]:
            reasons = [*reasons, "restored configuration started, but the v1 helper/launcher on a new boot was "
                                 "not observed"]
        return finish("rollback-failed", reasons)

    stopped = _stop(step, run)
    if stopped is not True:
        return finish("failed-setup", [f"{stopped}; the stored configuration was not changed"])
    try:
        try:
            unchanged = _sha(_regular_bytes(stored_path)) == original_digest
        except (OSError, ReprovisionRefused) as error:
            return finish("failed-setup", [f"stored configuration unreadable after stop ({error}); it was not "
                                           "changed; instance left stopped"])
        if not unchanged:
            return finish("failed-setup", ["stored configuration changed while stopping; it was not overwritten; "
                                           "instance left stopped"])
        try:
            verified = _replace(stored_path, planned, planned_digest)
        except OSError as error:
            receipt["steps"].append({"step": "replace-stored-config", "sha256": planned_digest, "error": str(error)})
            return rollback([f"stored configuration replacement failed: {error}"])
        receipt["steps"].append({"step": "replace-stored-config", "sha256": planned_digest, "verified": verified})
        if not verified:  # pragma: no cover - os.replace of verified bytes
            return rollback(["stored configuration replacement did not verify"])
        if not step("start"):
            return rollback(["limactl start failed with the planned configuration"])
        after = receipt["after"] = _probe(run)
        new = current["new"]
        if after["status"] != "completed" or after["helper_sha256"] != new["helper_sha256"] \
                or after["launcher_sha256"] != new["launcher_sha256"] or after["pin"] != new["helper_sha256"]:
            return rollback(["installed helper, launcher or pin differs from the reviewed candidate after start"])
        if not after["boot_id"] or after["boot_id"] == before["boot_id"]:
            return rollback(["no new boot identity after restart"])
    except Exception as error:  # noqa: BLE001 - after the stop every failure rolls back with a receipt
        return rollback([f"unexpected error after stop: {type(error).__name__}: {error}"])
    return finish("applied", ["requalification required before any new S06 v2 empirical work"])


def rollback_phrase(plan_id: str) -> str:
    return f"roll back {INSTANCE} network helper {plan_id[:16]}"


def rollback(record: dict, confirmation: str, evidence_dir: Path, *, idle: bool, run: Runner = command,
             stored_path: Path | None = None) -> dict:
    """Manual recovery bound to an apply record: restore its verified backup and restart."""
    if is_guest():
        raise ReprovisionRefused("reprovisioning runs on the host only")
    try:
        if record["schema_version"] != SCHEMA_VERSION or record["kind"] != "reprovision" \
                or record["instance"] != INSTANCE:
            raise KeyError("kind")
        plan_id, backup = str(record["plan_id"]), Path(record["backup"]["path"])
        original_digest, planned_digest = str(record["backup"]["sha256"]), str(record["planned"]["sha256"])
    except (KeyError, TypeError) as error:
        raise ReprovisionRefused("not a reprovision record for this instance") from error
    if confirmation != rollback_phrase(plan_id):
        raise ReprovisionRefused("confirmation phrase does not match the reprovision record")
    if idle is not True:
        raise ReprovisionRefused("the sole VM executor must confirm no active VM job before rolling back")
    stored_path = Path(stored_path or stored_config_path())
    with _host_lock(stored_path):
        backup_raw = _regular_bytes(backup)
        if _sha(backup_raw) != original_digest:
            raise ReprovisionRefused("backup does not match its reprovision record; nothing was stopped or changed")
        _require_no_leftover(stored_path)
        stored_raw = _regular_bytes(stored_path)
        current_digest = _sha(stored_raw)
        if current_digest == original_digest:
            raise ReprovisionRefused("stored configuration already holds the original bytes; nothing to roll back")
        if current_digest != planned_digest:
            raise ReprovisionRefused("stored configuration is neither the planned nor the original bytes; refusing")
        previous_payload = _require_reviewed_original(backup_raw, stored_raw)
        running = _instance_status(run) == "Running"
        guest_idle = _require_guest_idle(run) if running else "instance not running"
        if run(["limactl", "validate", str(backup)], TIMEOUTS["validate"]).get("status") != "completed":
            raise ReprovisionRefused("limactl validate refused the backup; nothing was stopped or changed")
        receipt = {"schema_version": SCHEMA_VERSION, "kind": "rollback", "plan_id": plan_id, "instance": INSTANCE,
                   "guest_idle": guest_idle, "backup": {"path": str(backup), "sha256": original_digest},
                   "from_sha256": current_digest, "before": _probe(run) if running else None, "steps": []}
        evidence_dir = Path(evidence_dir)
        _record(evidence_dir, f"rollback-{plan_id[:16]}-started.json", receipt)
        step = _Run(run, receipt)

        def finish(outcome, reasons):
            return _finish(evidence_dir, "rollback", receipt, outcome, reasons)

        stopped = _stop(step, run) if running else _instance_status(run) == "Stopped" or "instance is not stopped"
        if stopped is not True:
            return finish("failed-setup", [f"{stopped}; the stored configuration was not changed"])
        try:
            if _sha(_regular_bytes(stored_path)) != current_digest:
                return finish("failed-setup", ["stored configuration changed while stopping; instance left stopped"])
            restored = _restore(stored_path, backup, original_digest)
            receipt["steps"].append({"step": "restore-stored-config", "sha256": original_digest, "verified": restored})
            if not restored:  # pragma: no cover - os.replace of verified bytes
                return finish("restore-failed", ["restored bytes did not verify; instance left stopped"])
            if not step("start"):
                return finish("restore-failed", ["limactl start failed with the restored configuration"])
            after = receipt["after"] = _probe(run)
        except Exception as error:  # noqa: BLE001 - recorded, never raised past a stopped VM
            return finish("restore-failed", [f"rollback interrupted: {type(error).__name__}: {error}"])
        previous_boot = (receipt["before"] or {}).get("boot_id")
        if after["status"] != "completed" or any(after[key] != value for key, value in previous_payload.items()) \
                or not after["boot_id"] \
                or after["boot_id"] == previous_boot:
            return finish("restore-failed", ["restored configuration started, but the reviewed helper/launcher or a new "
                                             "boot was not observed"])
        return finish("restored", ["reviewed helper restored on a new boot; requalify before admitting new work"])


def main(argv: list[str] | None = None, *, run: Runner = command) -> int:
    parser = argparse.ArgumentParser(prog="python -m active_computeference.lab_reprovision")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("plan")
    for name, record in (("apply", "--plan"), ("rollback", "--receipt")):
        action = sub.add_parser(name)
        action.add_argument(record, type=Path, required=True)
        action.add_argument("--confirm", required=True)
        action.add_argument("--evidence-dir", type=Path, required=True)
        action.add_argument("--confirm-no-active-vm-job", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.action == "plan":
            result, ok = plan(), True
        elif args.action == "apply":
            result = apply(json.loads(args.plan.read_text()), args.confirm, args.evidence_dir,
                           idle=args.confirm_no_active_vm_job, run=run)
            ok = result["outcome"] == "applied"
        else:
            result = rollback(json.loads(args.receipt.read_text()), args.confirm, args.evidence_dir,
                              idle=args.confirm_no_active_vm_job, run=run)
            ok = result["outcome"] == "restored"
    except ReprovisionRefused as error:
        print(json.dumps({"status": "refused", "reason": str(error)}))
        return 2
    except (OSError, ValueError) as error:  # unreadable/malformed plan, record or evidence location
        print(json.dumps({"status": "error", "reason": f"{type(error).__name__}: {error}"}))
        return 3
    print(json.dumps(result, sort_keys=True, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
