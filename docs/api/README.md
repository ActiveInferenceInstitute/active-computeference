# Typed Python, CLI and loopback HTTP API

The public software provides a Python client, a typed CLI and a loopback
HTTP API. Use `computeference --help` for the installed command list and
`computeference call --help` for typed requests. The cohort command offers
planning, coverage and retained-evidence helpers. Empirical operations
require an admitted dedicated VM and the matching lab configuration.
[Compatibility and execution scope](../compatibility.md)

`active_computeference.operations.REGISTRY` is the source of operation names, strict argument schemas, empirical-execution classification and explicit execution budgets. [operations.json](operations.json) is a documentation snapshot with its generating source hash; the live `/v1/operations` endpoint is authoritative for the running process. A process can hold older imported code, so record its actual source identity.

## Python and CLI

From the project root, install the locked environment with `uv sync --locked`. Then:

```python
from active_computeference.operations import Client

with Client() as client:
    description = client.call("describe", {"profile_id": "H09"})
    admission = client.call("validate-model", {"model": "models/examples/hmm.gnn.md"})
```

`Client.close()` and context-manager exit stop new call/submission admission and
drain already accepted asynchronous jobs. They do not request cancellation;
direct retained inspection remains available after closing. The HTTP application
closes its client during shutdown, and finite CLI calls close theirs on exit.

Requests must contain finite JSON values, string object keys and at most 64
nested levels. Invalid requests are rejected before creating a durable run or
acquiring queue capacity. A worker begins only after the executor confirms submission, even if a failed
submission has already placed its task in the queue. An executor submission
or queued-job startup failure
retains an unexecuted failed job and releases its permit. This queued-only
transition preserves a cancellation or terminal state that wins first. A failure
to persist that outcome propagates; it is not reported as a durable failed job.

These examples inspect and validate source on the host, where pure library
inference also runs. Registered operations marked empirical, including the
typed `infer`, native workload, calibration and planning operations, enter
VM admission through the host API. For an empirical inference request, run:

```sh
uv run computeference infer models/examples/beta_bernoulli.gnn.md \
  --data data/example-observations.json --backend rxinfer
```

An unavailable RxInfer returns unavailable; it does not select analytic or NumPyro automatically. A `run-native-composition` request executes a new bounded native experiment
and retains a run. Prepare the typed request in the admitted lab with the
registered argument schema. To inspect a retained job, call `inspect` with its durable `run_id`. An inner `operation_run_id` is an experiment identifier and must not replace the durable job ID.

## HTTP

Start the local service with `uv run computeference serve --port 8765`. It binds to loopback and applies bounded JSON admission and same-origin/host checks. It is a local research interface, with no remote multi-tenant authentication claim.

| Endpoint | Meaning |
| --- | --- |
| `GET /v1/operations` | Operation names, empirical flag, JSON schemas and execution budgets |
| `POST /v1/operations/{operation}` | Synchronous typed call with `{"parameters": {...}}` |
| `POST /v1/runs` | Durable asynchronous submission with `{"operation": "...", "parameters": {...}}` |
| `GET /v1/runs/{run_id}` | Retained job state and result |
| `POST /v1/runs/{run_id}/cancel` | Request bounded cancellation; inspect the returned cancellation/cleanup facts |
| `GET /v1/artifacts/{artifact_id}` | Retained immutable JSON artifact by admitted digest |

Example source validation:

```sh
curl --fail --silent http://127.0.0.1:8765/v1/operations/validate-model \
  -H 'Content-Type: application/json' \
  --data '{"parameters":{"model":"models/examples/hmm.gnn.md"}}'
```

Unexpected fields and incorrect types are rejected. HTTP 422 schema errors use
`detail={"message":"request validation failed","details":[{"type":...,"loc":...,"msg":...}]}`;
supplied input/context values are omitted. CLI JSON request/data files and HTTP
JSON operation submissions use the shared strict UTF-8 decoder: duplicate keys,
NaN/Infinity, floating overflow, nonzero-token underflow and escaped unpaired
surrogates are rejected before run admission. Exact zero numeric tokens and valid
Unicode scalar text remain supported, including escaped supplementary characters.
JSON files and HTTP bodies have a 4 MiB byte limit; file inputs must be regular
files, with links and FIFOs refused before parsing. Empty/default HTTP bodies
and existing non-JSON route behavior keep the framework's normal handling.
The curated snapshot includes the operation inventory and exported contracts.
Regenerate them from the full development checkout.
[Operation inventory](operations.json) · [Schema guide](../../schemas/AGENTS.md)

A successful transport response does not imply scientific qualification. Keep the operation's structured outcome, controller return code, output truncation, source stability, target identity and cleanup separately. Outcomes include completed, failed, timed-out, unavailable, unsupported and inconclusive.

## Operation families

Models use `validate-model`, `admit` and `describe`. Bounded RV32I lifecycle uses `initialize`, `step`, `observe`, `checkpoint`, `restore` and `replay`; these are not whole-OS snapshots. Native execution uses `run-profile`, `run-suite`, `run-language-trials` and `run-native-composition`. Research uses `infer`, `compare`, `diagnose`, `plan`, `control`, `calibrate` and the `trial-*` workflow. Assurance uses `record`, `inspect-record`, `inspect-evidence`, `review-discrepancy`, `qualify` and `qualify-evidence`. Custody uses `export-bundle`, `verify-bundle` and `verify-provenance`.

`run` is the registered profile-run alias. Do not infer operation behavior from a prose category: consult the registered schema and empirical flag. New profiling operations must use the same registry and record actual Python runtime and measurement scope; a documentation entry alone is not profiling evidence.

## Python 3.15 profiling

`profile-runtime` is an empirical operation with a 600-second VM budget. Its fixed workloads are `gnn_compile`, `layer_gnn_compile`, `hmm_smoothing`, `active_policy`, `rv32i_transition` and `causal_replay`; it admits 1–1000 iterations, 3–15 unprofiled repetitions, 1–5 sampling seconds and 250 or 1000 Hz sampling. `sampling_consistency` admits `blocking` (default) or `nonblocking` for wall/flamegraph probes. `cpu_sampling_consistency` separately defaults to `nonblocking`. Both modes remain part of the measurement context. The returned receipt separates baseline timing, tracing, memory, wall/CPU sampling and flamegraph probes. It records the actual runtime and source identities. Consult the registered schema for defaults.

```json
{
  "workload": "gnn_compile",
  "iterations": 100,
  "repetitions": 5,
  "sample_seconds": 2,
  "sampling_rate": 1000,
  "sampling_consistency": "blocking",
  "cpu_sampling_consistency": "nonblocking"
}
```

Save this as a request file and pass it to `uv run computeference call profile-runtime --request <file>`. This performs new VM work. A blocked sampler remains unavailable; do not elevate the host or change OS profiling controls to turn it into a success. Sampling frequencies estimate where execution spends time; tracing call counts and unprofiled elapsed repeats retain distinct meanings. The full profiling protocol accompanies the dedicated lab.

A completed sampling process with zero retained samples supplies no attribution and is admitted as inconclusive by the current reader. Earlier receipts that reported completed despite empty CPU samples remain preserved with an explicit limitation; their original status is not rewritten.



## Host software checks

The software release includes a curated source archive and checked
distributions. Full host validation uses the locked interpreter, test
selection and validation tools in the development checkout. Empirical,
native, coverage and scientific gates have separate requirements.
[Released artifact verification](../compatibility.md#verification-and-release-identity)

Store readers also accept an optional `maximum_bytes` budget for retained
artifacts and selected run/record hydration. Artifact budgets are strict integer
byte counts up to 256 MiB; export narrows selected JSON payloads to 32 MiB before
parsing and admits roots incrementally under its aggregate budget. These Python
custody limits do not change the shared operation schemas or establish evidence
authenticity.

## Generative model structure and connections

`model-catalog` derives the current model, parameter, observable and computing-profile graph from real selected GNN sources and contracts. `validate-model-catalog` compares an exported catalog against that exact live source, rejecting type-correct but incorrect assignments and source changes. Neither operation runs inference.

`compose-models` admits a finite shared-regime composition with an explicit normalized prior and real GNN alternatives. It uses the existing analytic probability laws and returns shared-regime probabilities and unchanged per-regime component posteriors. This applied inference operation is empirical and dispatches through the dedicated VM with a 300-second budget; it has no host fallback. Pure mathematical tests exercise the same core function with explicit fixtures. Its request uses the exported `GenerativeCompositionSpec` schema.

`model-explorer` exports current source mappings and an optional retained composition result into a fresh destination. It validates source/digest/shape and retained evidence recombination, but does not fit or collect observations. HTML, JSON/CSV, SVG and an output manifest are available offline. An occupied path or symlink refuses instead of overwriting an earlier report. See the [model guide and explorer example](../research/generative-models.md#interfaces-and-execution-boundary).
