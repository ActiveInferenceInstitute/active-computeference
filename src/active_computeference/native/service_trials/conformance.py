"""Exact selected native service capability predicates over retained raw outputs."""

from __future__ import annotations

from .http import assess_history
from .oracles import authorization, history_reference
from .tls_evidence import negative_client_evidence, replay_evidence


def _assess_native(profile, raw):
    from active_computeference.stack.capabilities import required_capabilities

    witnesses = {}

    def witness(capability, passed, observed, reference, limits):
        witnesses[capability] = {
            "passed": bool(passed),
            "observed": observed,
            "reference": reference,
            "independence_limitations": limits,
        }

    if profile == "S09":
        positive, trials = raw.get("positive_control", {}), raw.get("trials", [])
        witness(
            "S09:tls13-test-pki",
            positive.get("outcome") == "accepted"
            and positive.get("version") == "TLSv1.3"
            and {"ca.crt", "untrusted.crt", "server.crt", "expired.crt", "writer.crt", "reader.crt"}
            <= set(raw.get("pki", {}).get("public_certificates", {})),
            {"native_version": positive.get("version"), "cipher": positive.get("cipher")},
            "TLS1.3 accepted under the fixed trusted test CA",
            [
                "Native crypto implementation is OpenSSL; test policy and invalidity classes are independent fixed inputs"
            ],
        )
        consumed, policy_ok, references = set(), True, []
        for row in raw.get("live_policy", []):
            native = row["native"]
            expected, commit = authorization(
                native["subject"], native["input"]["action"], native["input"]["nonce"], consumed
            )
            if commit:
                consumed.add(native["input"]["nonce"])
            references.append(expected)
            policy_ok &= native["http_status"] == expected
        witness(
            "S09:authorization-policy",
            len(references) == 4 and references == [403, 403, 200, 409] and policy_ok,
            [r["native"]["http_status"] for r in raw.get("live_policy", [])],
            references,
            [
                "Separate Python finite policy reference; live server derives subject from native mTLS peer certificate"
            ],
        )
        expired = [t for t in trials if t["invalid_credential_class"] == "expired"]
        witness(
            "S09:expiration",
            bool(expired)
            and all(
                t["native"]["outcome"] == "rejected"
                and type(t["native"]["error"].get("verify_code")) is int
                and t["native"]["error"]["verify_code"] == 10
                for t in expired
            ),
            [t["native"].get("error", {}).get("verify_code") for t in expired],
            "Fixed leaf validity Jan1–2 2020; actual guest verification returns X509_V_ERR_CERT_HAS_EXPIRED10",
            [
                "System wall time and explicit generated validity dates retained; no general NTP or revocation claim"
            ],
        )
        replay = raw.get("record_replay", {})
        witness(
            "S09:replay",
            replay_evidence(replay)["passed"] and references == [403, 403, 200, 409] and policy_ok,
            {
                "native_tls_error": replay.get("replay_error"),
                "second_plaintext": replay.get("second_plaintext_b64"),
                "policy_statuses": references,
            },
            "Exact duplicate authenticated record is rejected under next sequence; same one-use application nonce is409 without new authorization",
            [
                "Authenticated TLS record replay and application nonce replay only; no TLS early-data anti-replay claim"
            ],
        )
        classes = {t["invalid_credential_class"] for t in trials}
        codes = {"expired": {10}, "hostname": {62}, "untrusted": {18, 19, 20, 21}}
        client_negatives = raw.get("live_negative_client_credentials", [])
        negative_clients = negative_client_evidence(raw)
        negative_clients_ok = negative_clients["passed"]
        witness(
            "S09:negative-credentials",
            len(trials) == 128
            and classes == set(codes)
            and negative_clients_ok
            and all(
                t["native"]["outcome"] == "rejected"
                and type(t["native"]["error"].get("verify_code")) is int
                and t["native"]["error"]["verify_code"] in codes[t["invalid_credential_class"]]
                for t in trials
            ),
            {
                "trials": len(trials),
                "classes": sorted(classes),
                "live_invalid_client_credentials": client_negatives,
                "correlated_server_refusals": negative_clients,
            },
            "All independently constructed invalid classes refused with admitted native verification code",
            ["Controlled credentials, test CA and native TLS1.3 only; no external identities"],
        )
    elif profile == "S10":
        observations = raw.get("observations", [])
        operations = [r["input"] for r in observations if r.get("context") == "valid-change"]
        expected = history_reference(operations)
        valid = [r for r in observations if r.get("context") == "valid-change"]
        exact = len(valid) == len(expected["results"]) and all(
            r["body"].get("value") == e["result"] and r["http_status"] == e["status"]
            for r, e in zip(valid, expected["results"], strict=True)
        )
        schema = raw.get("schemathesis", {})
        witness(
            "S10:http-openapi-contracts",
            len(observations) == 128
            and exact
            and all(r["http_status"] == r["reference_http_status"] for r in observations)
            and bool(schema.get("reports"))
            and all(
                r.get("complete") is True
                and r.get("schemathesis_version") == "4.32.0"
                and r.get("exit_code") == 0
                and not r.get("errors")
                and not r.get("failures")
                and r.get("test_cases", {}).get("generated", 0) > 0
                and r.get("test_cases", {}).get("with_failures") == 0
                and r.get("test_cases", {}).get("errored") == 0
                for r in schema.get("reports", {}).values()
            ),
            {
                "selected_requests": len(observations),
                "exact_valid_counter_responses": exact,
                "openapi_reports": list(schema.get("reports", {})),
            },
            "Bounded OpenAPI integer/key contract with independent sequential exact counter; expected negative amount422",
            ["Selected HTTP1.1 test application, not every HTTP/OpenAPI feature"],
        )
        grpc = raw.get("grpc", {}).get("result") or {}
        calls = grpc.get("calls", [])
        witness(
            "S10:grpc-contracts",
            grpc.get("native_runtime") == "grpcio/C-core"
            and grpc.get("version") == "1.84.0"
            and len(calls) >= 4
            and [c["native_status"] if "native_status" in c else c["status"] for c in calls[:4]]
            == ["OK", "OK", "OK", "INVALID_ARGUMENT"]
            and [c.get("response", {}).get("status") for c in calls[:3]] == [200, 200, 409],
            {
                "runtime": grpc.get("native_runtime"),
                "version": grpc.get("version"),
                "statuses": [c.get("status") for c in calls],
            },
            "Native protobuf Struct exact bounded-integer Add, duplicate, conflict and noninteger rejection",
            [
                "Struct uses binary64 number wire values, restricted to exactly represented bounded integers; local insecure gRPC transport is separately scoped"
            ],
        )
        witness(
            "S10:schemathesis",
            schema.get("command", {}).get("returncode") == 0
            and schema.get("command", {}).get("output_truncated") is False
            and bool(schema.get("reports"))
            and all(
                r.get("complete") is True
                and r.get("schemathesis_version") == "4.32.0"
                and r.get("exit_code") == 0
                and not r.get("errors")
                and not r.get("failures")
                and r.get("test_cases", {}).get("generated", 0) > 0
                and r.get("test_cases", {}).get("with_failures") == 0
                and r.get("test_cases", {}).get("errored") == 0
                for r in schema.get("reports", {}).values()
            ),
            {
                "returncode": schema.get("command", {}).get("returncode"),
                "report_names": list(schema.get("reports", {})),
            },
            "Actual Schemathesis4.32.0 property checks and retained machine-readable report",
            ["Bounded seeded generated cases; not exhaustive schema-state coverage"],
        )
        load = raw.get("k6", {})
        witness(
            "S10:k6",
            load.get("command", {}).get("returncode") == 0
            and load.get("command", {}).get("output_truncated") is False
            and load.get("summary", {}).get("metrics", {}).get("checks", {}).get("fails") == 0
            and load.get("summary", {}).get("metrics", {}).get("checks", {}).get("passes") == 48,
            {"returncode": load.get("command", {}).get("returncode"), "summary": load.get("summary")},
            "Actual k6 two-VU24-iteration fixed load with all response checks passing",
            ["Workload/guest-specific observations; no unmeasured throughput qualification"],
        )
        cases = raw.get("idempotency", [])
        history = assess_history(raw.get("service", {}).get("events", []))
        witness(
            "S10:idempotency",
            len(cases) == 3
            and [r["http_status"] for r in cases] == [200, 200, 409]
            and cases[0]["body"]["value"] == cases[1]["body"]["value"]
            and history.get("response_history_equal")
            and history.get("commit_conservation")
            and history.get("commit_payloads_equal")
            and history.get("final_state_equal"),
            {
                "duplicate_statuses": [r["http_status"] for r in cases],
                "history_operations": history.get("operation_count"),
                "commits": history.get("native_commits"),
            },
            "Exactly one effect for equal-key/equal-body retries; conflicting amount409; all native linearization rows independently replayed",
            [
                "Native server log is the observation plane, checked against separate client outputs; finite schedule only"
            ],
        )
        committed = {r["key"] for r in raw.get("service", {}).get("events", []) if r["kind"] == "commit"}
        cancellation = grpc.get("cancel", {})
        cancelled_keys = {cancellation.get("key"), grpc.get("deadline_key")}
        witness(
            "S10:cancellation",
            cancellation.get("native_status") == "CANCELLED"
            and cancellation.get("client_cancel_returned") is True
            and any(c.get("status") == "DEADLINE_EXCEEDED" for c in calls)
            and cancelled_keys <= set(history.get("cancel_observed_keys", []))
            and not (cancelled_keys & committed),
            {
                "client_cancel": cancellation,
                "server_cancel_keys": history.get("cancel_observed_keys"),
                "cancel_commits": sorted(cancelled_keys & committed),
            },
            "Native C-core cancellation/deadline observed before linearization and no cancelled key committed",
            [
                "Cancellation after commit may lose only the response; that race is outside this prespecified precommit case"
            ],
        )
    else:
        raise ValueError("declared service profile required")
    required = required_capabilities(profile)
    missing = sorted(set(required) - set(witnesses))
    failed = [key for key, value in witnesses.items() if not value["passed"]]
    return {
        "profile_id": profile,
        "outcome": "passed" if not missing and not failed else "failed",
        "capabilities": witnesses,
        "missing_capabilities": missing,
        "failed_capabilities": failed,
        "qualification": "native predicates only; independent calibration/negative controls/compositions remain required",
    }


def assess_native(profile, raw):
    """Missing/corrupt raw observations produce explicit failed witnesses."""
    from active_computeference.stack.capabilities import required_capabilities

    if profile not in ("S09", "S10"):
        raise ValueError("declared service profile required")
    try:
        return _assess_native(profile, raw)
    except (KeyError, ValueError, TypeError, AttributeError, OverflowError) as error:
        reason = "native/reference schema rejected: " + type(error).__name__ + ": " + str(error)
        return {
            "profile_id": profile,
            "outcome": "failed",
            "capabilities": {
                capability: {"passed": False, "observed": None, "reference": None, "reasons": [reason]}
                for capability in required_capabilities(profile)
            },
            "reasons": [reason],
            "profile_qualified": False,
        }
