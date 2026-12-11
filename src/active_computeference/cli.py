"""Thin command line entry point over the shared operation registry."""

import argparse
import json
from pathlib import Path

from . import __version__
from .files import read_regular
from .json_codec import loads
from .operations import REGISTRY, Client

MAX_CLI_JSON_BYTES = 4 * 1024 * 1024


def _main(argv=None):
    import sys

    selected = list(sys.argv[1:] if argv is None else argv)
    if selected[:1] == ["cohort"]:
        from .campaigns.cohort_runner import cli as cohort_cli

        return cohort_cli(selected[1:])
    parser = argparse.ArgumentParser(prog="computeference")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.add_argument("--state", type=Path)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("profiles")
    sub.add_parser("run-suite")
    validate = sub.add_parser("validate")
    validate.add_argument("model")
    infer = sub.add_parser("infer")
    infer.add_argument("model")
    infer.add_argument(
        "--data", required=True, type=Path, help="UTF-8 JSON data file (regular file, at most 4 MiB)"
    )
    infer.add_argument("--backend", default="analytic", choices=["analytic", "rxinfer", "numpyro"])
    infer.add_argument("--seed", type=int, default=0)
    call = sub.add_parser("call")
    call.add_argument("operation", choices=list(REGISTRY))
    call.add_argument(
        "--request", required=True, type=Path, help="UTF-8 JSON request file (regular file, at most 4 MiB)"
    )
    inspect = sub.add_parser("inspect")
    inspect.add_argument("run_id")
    cancel = sub.add_parser("cancel")
    cancel.add_argument("run_id")
    lab_parser = sub.add_parser("lab")
    lab_parser.add_argument("action", choices=["doctor", "create", "sync", "stop"])
    serve = sub.add_parser("serve")
    serve.add_argument("--port", type=int, default=8765)
    sub.add_parser("report")
    sub.add_parser("cohort", help="typed cohort runner: plan, combine-coverage, plan-retention, bind-coverage, classify-export")
    args = parser.parse_args(argv)
    if args.command == "lab":
        from . import lab

        result = getattr(lab, args.action)()
    elif args.command == "serve":
        import uvicorn

        from .api import create_app

        uvicorn.run(create_app(args.state), host="127.0.0.1", port=args.port)
        return 0
    else:
        with Client(args.state) as client:
            if args.command == "run-suite":
                result = client.call("run-suite")
            elif args.command == "profiles":
                result = client.call("profiles")
            elif args.command == "validate":
                result = client.call("validate-model", {"model": args.model})
            elif args.command == "infer":
                result = client.call(
                    "infer",
                    {
                        "model": args.model,
                        "data": loads(read_regular(args.data, MAX_CLI_JSON_BYTES)),
                        "backend": args.backend,
                        "seed": args.seed,
                    },
                )
            elif args.command == "call":
                result = client.call(args.operation, loads(read_regular(args.request, MAX_CLI_JSON_BYTES)))
            elif args.command == "inspect":
                result = client.inspect(args.run_id)
            elif args.command == "cancel":
                result = client.cancel(args.run_id)
            else:
                from .reporting import build_report

                result = build_report(client.store)
    print(json.dumps(result, indent=2, allow_nan=False))
    return (
        1
        if result.get("status")
        in (
            "failed",
            "unavailable",
            "timed-out",
            "unsupported",
            "invalid",
            "inconclusive",
            "stale",
            "impossible_evidence",
            "interrupted",
        )
        or result.get("outcome") == "failed"
        or ("numerical_agreement" in result and result["numerical_agreement"] != "passed")
        else 0
    )


def main(argv=None):
    try:
        return _main(argv)
    except (ValueError, KeyError, OSError) as error:
        from pydantic import ValidationError

        details = (
            error.errors(include_input=False, include_url=False)
            if isinstance(error, ValidationError)
            else None
        )
        result = {
            "status": "invalid" if isinstance(error, ValueError) else "failed",
            "error": {
                "type": type(error).__name__,
                "message": "request validation failed" if details else str(error),
            },
        }
        if details:
            result["error"]["details"] = details
        print(json.dumps(result, indent=2, default=str, allow_nan=False))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
