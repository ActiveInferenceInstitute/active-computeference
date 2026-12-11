"""Fixed native C-core gRPC scenarios, executed with the pinned guest worker."""

from __future__ import annotations

import json
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from active_computeference.lab import is_guest


def collect(port: int, seed: int) -> dict:
    if not is_guest() or not 1024 <= port <= 65535 or not 0 <= seed < 2**32:
        raise ValueError("fixed bounded guest gRPC fixture required")
    import grpc
    from google.protobuf.struct_pb2 import Struct

    def request(key, amount=1):
        result = Struct()
        result.update({"key": key, "amount": amount, "request_id": str(uuid.uuid5(uuid.NAMESPACE_OID, key))})
        return result

    def decode(raw):
        value = Struct()
        value.ParseFromString(raw)
        return value

    rows = []
    with grpc.insecure_channel(
        "127.0.0.1:" + str(port), options=(("grpc.max_receive_message_length", 4096),)
    ) as channel:
        grpc.channel_ready_future(channel).result(timeout=5)
        methods = {
            name: channel.unary_unary(
                "/computeference.Counter/" + name,
                request_serializer=lambda v: v.SerializeToString(),
                response_deserializer=decode,
            )
            for name in ("Add", "SlowAdd")
        }

        def call(method, value, timeout=2):
            begin = time.monotonic_ns()
            try:
                response = dict(methods[method](value, timeout=timeout))
                row = {"method": method, "input": dict(value), "status": "OK", "response": response}
            except grpc.RpcError as error:
                row = {
                    "method": method,
                    "input": dict(value),
                    "status": error.code().name,
                    "detail": error.details(),
                }
            row.update({"begin_ns": str(begin), "end_ns": str(time.monotonic_ns())})
            return row

        key = "grpc-" + str(seed)
        for amount in (3, 3, 4):
            rows.append(call("Add", request(key, amount)))
        rows.append(call("Add", request("invalid-" + key, 0.5)))
        cancel_key = "cancel-" + key
        future = methods["SlowAdd"].future(request(cancel_key), timeout=2)
        time.sleep(0.08)
        cancelled = future.cancel()
        try:
            future.result(timeout=2)
            cancel_status = "UNEXPECTED_OK"
        except grpc.FutureCancelledError:
            cancel_status = "CANCELLED"
        except grpc.RpcError as error:
            cancel_status = error.code().name
        # The server has time to observe cancellation before the following phase.
        time.sleep(0.1)
        deadline_key = "deadline-" + key
        rows.append(call("SlowAdd", request(deadline_key), timeout=0.04))
        time.sleep(0.1)
        with ThreadPoolExecutor(max_workers=6) as pool:
            overload = list(
                pool.map(lambda index: call("SlowAdd", request("load-" + key + "-" + str(index))), range(6))
            )
        rows.extend(overload)
    return {
        "native_runtime": "grpcio/C-core",
        "version": grpc.__version__,
        "wire_type": "google.protobuf.Struct",
        "amount_contract": "exact integers -1000..1000 (within binary64 exactness)",
        "calls": rows,
        "cancel": {"key": cancel_key, "client_cancel_returned": cancelled, "native_status": cancel_status},
        "deadline_key": deadline_key,
        "backpressure_native_count": sum(r["status"] == "RESOURCE_EXHAUSTED" for r in overload),
    }


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("fixed port, seed and output required")
    Path(sys.argv[3]).write_text(json.dumps(collect(int(sys.argv[1]), int(sys.argv[2])), sort_keys=True))
