"""Fixed native gRPC retry/cancellation/contention/reset client workloads."""

from __future__ import annotations

import json
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from active_computeference.lab import is_guest


def identity(seed, label):
    return str(uuid.uuid5(uuid.NAMESPACE_OID, "computeference-retry:" + str(seed) + ":" + label))


def collect(port: int, seed: int, phase: str, output: Path):
    if (
        not is_guest()
        or not 1024 <= port <= 65535
        or not 0 <= seed < 2**32
        or phase not in ("full", "reset", "recover")
    ):
        raise ValueError("fixed bounded native retry workload required")
    import grpc
    from google.protobuf.struct_pb2 import Struct

    def decode(raw):
        value = Struct()
        value.ParseFromString(raw)
        return value

    with grpc.insecure_channel("127.0.0.1:" + str(port)) as channel:
        grpc.channel_ready_future(channel).result(timeout=5)
        method = channel.unary_unary(
            "/computeference.Retry/Submit",
            request_serializer=lambda v: v.SerializeToString(),
            response_deserializer=decode,
        )

        def call(label, mode="normal", operation="work", timeout=3):
            payload = {
                "request_id": identity(seed, "request:" + label),
                "key": identity(seed, "key:" + label),
                "operation": operation,
                "mode": mode,
            }
            request = Struct()
            request.update(payload)
            begin = time.monotonic_ns()
            try:
                response = dict(method(request, timeout=timeout))
                result = {"native_status": "OK", "response": response}
            except grpc.RpcError as error:
                result = {"native_status": error.code().name, "details": error.details()}
            return {"input": payload, "begin_ns": str(begin), "end_ns": str(time.monotonic_ns()), **result}

        if phase == "full":
            rows = [
                call("retry", "retry"),
                call("retry", "retry"),
                call("retry", "retry"),
                call("gc", operation="gc"),
            ]
            rows.append(call("cancel", "cancel", timeout=0.2))
            time.sleep(0.2)
            with ThreadPoolExecutor(max_workers=2) as pool:
                rows.extend(list(pool.map(lambda n: call("skew-" + str(n), "skew-" + str(n)), (1, 2))))
            with ThreadPoolExecutor(max_workers=6) as pool:
                rows.extend(
                    list(
                        pool.map(
                            lambda n: call("load-" + str(n), operation="gc" if n == 0 else "work"), range(6)
                        )
                    )
                )
        elif phase == "reset":
            rows = [call("reset", "reset", timeout=3)]
        else:
            rows = [call("reset"), call("reset")]
    result = {
        "phase": phase,
        "seed": seed,
        "native_runtime": "grpcio/C-core",
        "version": grpc.__version__,
        "requests": rows,
    }
    output.write_text(json.dumps(result, sort_keys=True))
    return result


if __name__ == "__main__":
    if len(sys.argv) != 5:
        raise SystemExit("fixed port, seed, phase and result directory required")
    directory = Path(sys.argv[4])
    collect(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3], directory / (sys.argv[3] + "-client.json"))
