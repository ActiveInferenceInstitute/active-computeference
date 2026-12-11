"""Actual bounded HTTP, OpenAPI/property, load and gRPC observations."""

from __future__ import annotations

import json
import random
from pathlib import Path

from .oracles import history_reference


def collect(fixture, path: Path, run, seed: int, trials: int = 128, *, tools: dict) -> dict:
    rng, observations, operations = random.Random(seed), [], []
    for index in range(trials):
        key, amount = "http-" + str(seed) + "-" + str(index), rng.randrange(-20, 21)
        negative = rng.random() < 0.25
        body = {"key": key, "amount": 1001 if negative else amount}
        response = fixture.request("POST", "/change", body)
        response.update(
            {
                "index": index,
                "context": "expected-invalid-amount" if negative else "valid-change",
                "reference_http_status": 422 if negative else 200,
            }
        )
        observations.append(response)
        if not negative:
            operations.append({"key": key, "amount": amount})
    duplicate_key = "idempotency-" + str(seed)
    cases = [
        fixture.request("POST", "/change", {"key": duplicate_key, "amount": amount}) for amount in (7, 7, 8)
    ]
    invalid = [
        fixture.request("POST", "/change", b"{bad-json", raw=True),
        fixture.request("GET", "/missing"),
        fixture.request("POST", "/change", {"amount": 1}),
    ]
    commands = []

    def command(argv, timeout=30):
        receipt = run(argv, cwd=path, timeout=timeout)
        commands.append(receipt)
        (path / ("command-" + str(len(commands)) + ".json")).write_text(json.dumps(receipt, sort_keys=True))
        return receipt

    # These are executed native tools. A nonzero or missing tool remains a
    # failure/unavailable result; no local model impersonates their output.
    schema = path / "openapi.json"
    schema.write_text(json.dumps(fixture.request("GET", "/openapi.json")["body"], sort_keys=True))
    report_dir = path / "schemathesis"
    schema_result = command(
        [
            tools["paths"]["schemathesis"],
            "run",
            str(schema),
            "--url",
            "http://127.0.0.1:" + str(fixture.ready["http_port"]),
            "--phases",
            "fuzzing",
            "--mode",
            "all",
            "--max-examples",
            "12",
            "--workers",
            "1",
            "--seed",
            str(seed),
            "--generation-database",
            "none",
            "--request-timeout",
            "2",
            "--request-retries",
            "0",
            "--no-shrink",
            "--checks",
            "not_a_server_error,status_code_conformance,content_type_conformance,response_schema_conformance,negative_data_rejection",
            "--report",
            "json",
            "--report-dir",
            str(report_dir),
            "--max-time",
            "12",
        ],
        timeout=25,
    )
    script = path / "load.js"
    # Request IDs/keys include the frozen seed and VU/iteration. No external
    # endpoint, executable caller input or unbounded load is admitted.
    script.write_text(
        "import http from 'k6/http'; import {check} from 'k6';\n"
        + "export const options={vus:2,iterations:24,maxDuration:'10s',thresholds:{checks:['rate==1']}};\n"
        + "export default function(){const r=http.post('http://127.0.0.1:"
        + str(fixture.ready["http_port"])
        + "/change',JSON.stringify({key:'k6-"
        + str(seed)
        + "-'+__VU+'-'+__ITER,amount:1}),{headers:{'Content-Type':'application/json'}});"
        + "check(r,{'declared200':v=>v.status===200,'typedCounter':v=>Number.isInteger(v.json('value'))});}\n"
    )
    load_result = command(
        [
            tools["paths"]["k6"],
            "run",
            "--quiet",
            "--summary-export",
            str(path / "k6-summary.json"),
            str(script),
        ],
        timeout=20,
    )
    rpc_file = path / "grpc-result.json"
    rpc_command = command(
        [
            tools["paths"]["python"],
            "-m",
            "active_computeference.native.service_trials.grpc_client",
            str(fixture.ready["grpc_port"]),
            str(seed),
            str(rpc_file),
        ],
        timeout=20,
    )
    grpc = json.loads(rpc_file.read_text()) if rpc_file.is_file() else None
    return {
        "schema_version": "active-computeference.native-service.v1",
        "observations": observations,
        "reference_selected_history": history_reference(operations),
        "idempotency": cases,
        "negative_requests": invalid,
        "commands": commands,
        "schemathesis": {
            "command": schema_result,
            "reports": {p.name: json.loads(p.read_text()) for p in report_dir.glob("*.json")},
        },
        "k6": {
            "command": load_result,
            "summary": json.loads((path / "k6-summary.json").read_text())
            if (path / "k6-summary.json").is_file()
            else None,
        },
        "grpc": {"command": rpc_command, "result": grpc},
        "native_measurement_complete": len(observations) == trials,
        "selection_conformance": all(r["http_status"] == r["reference_http_status"] for r in observations),
        "limitations": [
            "Expected negative response mixture is a workload parameter, not a production reliability estimate",
            "gRPC insecure loopback transport is distinct from the separately exercised TLS1.3 socket policy",
        ],
    }


def assess_history(events: list[dict]) -> dict:
    operations = [row for row in events if row["kind"] == "operation"]
    reference = history_reference([{"key": r["key"], "amount": r["amount"]} for r in operations])
    actual = [{"status": r["status"], "result": r["value"]} for r in operations]
    commits = [row for row in events if row["kind"] == "commit"]
    cancelled = [row["key"] for row in events if row["kind"] == "grpc.cancel-observed"]
    committed_keys = {r["key"] for r in commits}
    expected_commits, seen = [], set()
    for operation, result in zip(operations, reference["results"], strict=True):
        if operation["key"] not in seen:
            expected_commits.append(
                {"key": operation["key"], "amount": operation["amount"], "value": result["result"]}
            )
            seen.add(operation["key"])
    actual_commits = [{k: r.get(k) for k in ("key", "amount", "value")} for r in commits]
    stopped = [r for r in events if r["kind"] == "service.stopped"]
    return {
        "commit_payloads_equal": actual_commits == expected_commits,
        "final_state_equal": len(stopped) == 1 and stopped[0].get("final_value") == reference["state"],
        "reference": reference,
        "operation_count": len(operations),
        "native_commits": len(commits),
        "response_history_equal": actual == reference["results"],
        "commit_conservation": len(commits) == reference["commits"],
        "cancel_observed_keys": cancelled,
        "cancelled_committed_keys": sorted(set(cancelled) & committed_keys),
        "event_sequence_contiguous": [r["sequence"] for r in events] == list(range(len(events))),
        "oracle_role": "independent finite idempotent-map replay over actual native linearization history",
        "independence_limits": "Server history is the observation plane; independent client response and tool checks also required; no unbounded concurrency proof",
    }
