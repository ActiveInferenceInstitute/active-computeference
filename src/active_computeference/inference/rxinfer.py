"""One bounded Julia launch for independently executed contextual Beta factors."""

from __future__ import annotations

import json
import os

from .json_protocol import loads as native_json
from .models import AdmissionError, bounded_integer, prepare

BATCH_PROTOCOL = "active-computeference.inference.contextual-batch.v1"


def execute_contextual(model, seed, configuration):
    from ..lab import is_guest
    from . import PROTOCOL_VERSION, _decode_response, _digest, _failure, _rxinfer_command, _wrap_result
    from .contextual import context_seed
    from .custody import launch

    options = dict(configuration)
    timeout = options.pop("timeout", 600)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 1 <= timeout <= 1800:
        raise AdmissionError("contextual RxInfer total timeout must be between 1 and 1800 seconds")
    if set(options) - {"iterations"}:
        raise AdmissionError("contextual RxInfer accepts only iterations and total timeout")
    options = {"iterations": bounded_integer(options.get("iterations", 1), "iterations", 1, 100)}
    p = model["parameters"]
    factors = [
        prepare(
            "beta_bernoulli",
            {"alpha": a, "beta": b},
            [row["value"] for row in model["observations"] if row["context"] == index],
        )
        for index, (a, b) in enumerate(zip(p["alpha"], p["beta"], strict=True))
    ]

    def failures(body):
        return [
            _wrap_result(factor, "rxinfer", context_seed(seed, index), dict(body))
            for index, factor in enumerate(factors)
        ]

    if not is_guest():
        return failures(
            _failure(
                "unavailable",
                "native_guest_required",
                "Native inference requires the admitted dedicated lab VM",
            )
        ), {"completed": False, "status": "unavailable", "total_timeout_seconds": timeout}
    command = _rxinfer_command()
    if isinstance(command, dict):
        return failures(command), {
            "completed": False,
            "status": command["status"],
            "total_timeout_seconds": timeout,
        }
    request = {
        "protocol_version": BATCH_PROTOCOL,
        **model,
        "seed": seed,
        "config": options,
        "parent_model_sha256": _digest({"family": model["family"], "parameters": p}),
        "parent_input_sha256": _digest(model["observations"]),
    }
    transport = launch(command, request, {**os.environ, "LOG_USING_RXINFER": "false", "CI": "true"}, timeout)
    metadata = {
        **transport["custody"],
        "process": transport["process"],
        "total_timeout_seconds": timeout,
        "protocol_version": BATCH_PROTOCOL,
        "completed": False,
        "status": "failed",
    }
    body, error = None, None
    try:
        body = native_json(transport["stdout"])
        if (
            isinstance(body, dict)
            and body.get("protocol_version") == PROTOCOL_VERSION
            and body.get("status") == "unavailable"
            and body.get("executed") is False
        ):
            native = _decode_response(
                transport["stdout"].decode("utf-8"),
                transport["stderr"].decode(errors="replace"),
                transport["returncode"],
                "rxinfer",
            )
            metadata["status"] = native["status"]
            return failures(native), metadata
        if (
            not isinstance(body, dict)
            or body.get("protocol_version") != BATCH_PROTOCOL
            or body.get("family") != model["family"]
            or body.get("attempt_id") != transport["custody"]["attempt_id"]
            or body.get("parent_model_sha256") != request["parent_model_sha256"]
            or body.get("parent_input_sha256") != request["parent_input_sha256"]
            or not isinstance(body.get("context_results"), list)
            or len(body["context_results"]) != len(factors)
        ):
            raise ValueError("native contextual batch identity or context inventory mismatch")
        entries = body["context_results"]
        for index, entry in enumerate(entries):
            if (
                not isinstance(entry, dict)
                or type(entry.get("context_index")) is not int
                or entry["context_index"] != index
                or type(entry.get("seed")) is not int
                or entry["seed"] != context_seed(seed, index)
                or not isinstance(entry.get("result"), dict)
            ):
                raise ValueError("native contextual factor order/seed/response mismatch")
        journal_results = {
            event["context_index"]: event["result"]
            for event in transport["events"]
            if event["event"] == "factor_result"
        }
        if set(journal_results) != set(range(len(factors))) or any(
            journal_results[index] != entry["result"] for index, entry in enumerate(entries)
        ):
            raise ValueError("native batch final responses differ from the retained factor journal")
    except (ValueError, TypeError, UnicodeDecodeError) as exc:
        error = str(exc)
        entries = [
            {"context_index": event["context_index"], "seed": event["seed"], "result": event["result"]}
            for event in transport["events"]
            if event["event"] == "factor_result"
        ]
    by_index = {entry["context_index"]: entry for entry in entries}
    results = []
    for index, factor in enumerate(factors):
        entry = by_index.get(index)
        if entry is None:
            native = {
                **_failure(
                    "failed",
                    "context_result_unavailable",
                    "No completed native scalar response observed; inspect surviving journal",
                    executed=False,
                ),
                "executed": None,
            }
        else:
            raw = entry["result"]
            native = _decode_response(
                json.dumps(raw, allow_nan=False),
                transport["stderr"].decode(errors="replace"),
                transport["returncode"],
                "rxinfer",
            )
            if native.get("status") != raw.get("status"):
                native["observed_backend_result_json"] = json.dumps(raw, sort_keys=True, allow_nan=True)
                native["observed_backend_result_encoding"] = (
                    "decoded native scalar response; exact transport bytes are separately retained"
                )
            native["diagnostics"]["batch_process"] = transport["process"]
        native["evidence_references"] = metadata["evidence_references"]
        results.append(_wrap_result(factor, "rxinfer", context_seed(seed, index), native))
    complete = (
        error is None
        and transport["reason"] is None
        and transport["returncode"] == 0
        and body.get("status") == "completed"
        and all(row["status"] == "completed" for row in results)
    )
    metadata.update(
        completed=complete,
        status="completed" if complete else "failed",
        reason=transport["reason"] or error,
        worker_diagnostics=body.get("diagnostics", {}) if isinstance(body, dict) else {},
    )
    return results, metadata
