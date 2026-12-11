"""Pure selected etcdctl status decoding; absent leader is never an invented ID.

The pinned3.4 StatusResponse has an omitempty uint64 leader. Native errors and
field presence remain separate from the independently admitted leader projection.
No process, network operation, timeout or election policy is implemented here.
"""

from __future__ import annotations

import json
import re


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate native status JSON key")
        result[key] = value
    return result


def _constant(_text):
    raise ValueError("nonfinite native status JSON value")


def _u64(value, field, *, zero=False):
    if type(value) is not int or not (0 if zero else 1) <= value <= 2**64 - 1:
        raise ValueError("exact bounded native uint64 required: " + field)
    return value


def decode_endpoint_status(receipt, endpoints, *, cluster_id=None, members=None):
    """Validate one retained command and project only a unanimously reported leader.

    An absent or explicitzero leader, divergent reports, native status errors or
    an old leader outside the currently surviving members yields leader_id=None.
    The original receipt remains authoritative and unchanged. Malformed types,
    foreign endpoints/clusters or changed members raise ValueError, never success.
    """
    if (
        not isinstance(endpoints, (list, tuple))
        or not 2 <= len(endpoints) <= 3
        or any(type(endpoint) is not str or not endpoint for endpoint in endpoints)
        or len(set(endpoints)) != len(endpoints)
        or not isinstance(receipt, dict)
        or type(receipt.get("returncode")) is not int
        or receipt["returncode"] != 0
        or receipt.get("outcome") != "passed"
        or "termination_reason" not in receipt
        or receipt["termination_reason"] is not None
        or receipt.get("output_truncated") is not False
        or receipt.get("executable_unchanged") is not True
        or type(receipt.get("executable_sha256")) is not str
        or re.fullmatch("[0-9a-f]{64}", receipt["executable_sha256"]) is None
        or type(receipt.get("stdout")) is not str
        or len(receipt["stdout"].encode()) > 1_048_576
        or type(receipt.get("stdout_bytes")) is not int
        or receipt["stdout_bytes"] != len(receipt["stdout"].encode())
    ):
        raise ValueError("complete bounded native endpoint status receipt required")
    argv = receipt.get("argv")
    if (
        not isinstance(argv, list)
        or any(type(argument) is not str for argument in argv)
        or argv[-2:] != ["endpoint", "status"]
        or [item for item in argv if item.startswith("--endpoints=")]
        != ["--endpoints=" + ",".join(endpoints)]
        or argv.count("--write-out=json") != 1
    ):
        raise ValueError("native status command differs from the exact requested endpoints")
    if cluster_id is not None:
        _u64(cluster_id, "expected cluster_id")
    if members is not None:
        if not isinstance(members, dict) or set(members) != set(endpoints):
            raise ValueError("exact expected endpoint/member mapping required")
        for member in members.values():
            _u64(member, "expected member_id")
        if len(set(members.values())) != len(members):
            raise ValueError("expected native members must be distinct")
    try:
        raw = json.loads(receipt["stdout"], object_pairs_hook=_object, parse_constant=_constant)
        if not isinstance(raw, list) or len(raw) != len(endpoints):
            raise ValueError("complete native endpoint status row inventory required")
        rows, seen = [], set()
        for item in raw:
            endpoint, status = item["Endpoint"], item["Status"]
            if endpoint not in endpoints or endpoint in seen or not isinstance(status, dict):
                raise ValueError("native endpoint identity is foreign or duplicated")
            seen.add(endpoint)
            header = status["header"]
            current_cluster = _u64(header["cluster_id"], "cluster_id")
            member = _u64(header["member_id"], "member_id")
            present = "leader" in status
            leader = _u64(status["leader"], "leader", zero=True) if present else None
            errors_present = "errors" in status
            errors = status["errors"] if errors_present else []
            if not isinstance(errors, list) or any(type(error) is not str for error in errors):
                raise ValueError("native status errors must be a string list when present")
            if cluster_id is not None and current_cluster != cluster_id:
                raise ValueError("native endpoint belongs to a different original cluster")
            if members is not None and member != members[endpoint]:
                raise ValueError("native endpoint/member binding changed")
            rows.append(
                {
                    "endpoint": endpoint,
                    "cluster_id": current_cluster,
                    "member_id": member,
                    "leader_field_present": present,
                    "leader_wire_value": leader,
                    "leader_state": "absent"
                    if not present
                    else "explicit-zero"
                    if leader == 0
                    else "reported",
                    "errors_field_present": errors_present,
                    "native_errors": errors,
                }
            )
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("native endpoint status schema is incomplete or malformed") from error
    clusters = {row["cluster_id"] for row in rows}
    observed_members = {row["endpoint"]: row["member_id"] for row in rows}
    if len(clusters) != 1 or len(set(observed_members.values())) != len(rows):
        raise ValueError("native status must identify one cluster and distinct members")
    leaders = {row["leader_wire_value"] for row in rows}
    leader = next(iter(leaders)) if len(leaders) == 1 else None
    admitted = (
        type(leader) is int
        and leader != 0
        and leader in observed_members.values()
        and not any(row["native_errors"] for row in rows)
    )
    return {
        "schema_version": "active-computeference.etcd-status-projection.v1",
        "cluster_id": next(iter(clusters)),
        "members": observed_members,
        "rows": rows,
        "leader_id": leader if admitted else None,
        "leader_admitted": bool(admitted),
        "scope": "selected native status fields only; raw receipt retained; no leader inferred from member order",
    }
