# Interfaces and compatibility for 1.0.0

The 1.0.0 compatibility scope covers the portable interfaces below. The
release record binds this scope to the final source and distribution receipts.

## Runtime and install scope

| Selection | Current requirement and evidence |
| --- | --- |
| Base Python distribution | The supported 1.0.0 host target is Linux x86-64 on CPython 3.15.2. The package declares Python `>=3.13`. |
| Installed-artifact smoke targets | The final 1.0.0 wheel and the wheel rebuilt from its source distribution passed installed-artifact checks on Linux x86-64 on CPython 3.13.18, 3.14.10, and 3.15.2. The published wheel also passed installed-artifact smoke on Linux AArch64 with CPython 3.15.2. |
| `native` extra | Installs aioquic and the OpenTelemetry SDK. Native workflows require the dedicated lab guest and the backend prerequisites of the selected operation. |
| `numpyro` extra | Pins NumPyro 0.22.0, JAX and JAXlib 0.12.0.1, and Funsor 0.4.8. Qualify wheel availability for the declared platform and the numerical backend on the selected guest. |
| `reports` extra | Installs matplotlib for optional plotting. |
| Dedicated lab | The Lima configuration in the governed lab checkout uses the macOS Virtualization Framework on Apple Silicon with Lima 2.2.0 or newer and a pinned Ubuntu 24.04 ARM64 guest. Guest admission and profile-level checks still apply. RxInfer uses its own provisioned Julia and RxInfer environment. |

The exact 1.0.0 release passed the full host test selector on Linux AArch64
with CPython 3.15.2. Earlier host verification also ran on Linux x86-64.
Empirical inference, native profiles, cohort execution, and active control require the
admitted lab. Their qualification remains specific to the source, runtime,
boot, backend and operation in each receipt. Physical-hardware and additional
backend support remain open decisions.
[Package manifest](../pyproject.toml) · [Release notes](release-notes-1.0.0.md)

## Public interfaces

| Surface | Stable for 1.0.0 |
| --- | --- |
| CLI | The documented flags, input shapes, and exit meanings for `profiles`, model `validate`, `call` on the portable operations below, retained `inspect`, and loopback `serve`. |
| HTTP | The documented envelopes and outcomes for loopback `GET /v1/operations`, `POST /v1/operations/{operation}` on the portable operations below, and retained reads via `GET /v1/runs/{run_id}` and `GET /v1/artifacts/{artifact_id}`. |
| Python | `active_computeference.operations.Client` as a context manager, its synchronous `call` on the portable operations below, retained `inspect`, and `close`. `active_computeference.api.create_app` constructs the loopback API. |
| Typed data | The exported argument schemas for the portable operations below, the current GNN/sidecar admission format, and the existing evidence-bundle and canonical HMM readers at the format versions described below. |

The portable operation list is `profiles`, `describe`, `validate-model`,
and `admit`. Retained inspection and verification follow the selected evidence
schema. Asynchronous submission, cancellation, additional CLI commands,
private handlers, storage internals, and research helpers remain available
under their documented scopes. Add compatibility commitments by operation.
The live `/v1/operations` inventory identifies the running process's operations
and classifies empirical calls, including those requested through a portable
transport. An empirical operation still enters lab admission when invoked with
the `analytic` backend. API responses distinguish transport success from the
scientific outcome in the returned record.
[API and operation families](api/README.md) · [Generated operations](api/operations.json) ·
[Named schema inventory](../schemas/AGENTS.md)

## Preserving existing inputs and evidence

New model admission uses the GNN v6.0.0 source subset. The private checkout
and its installed package select the historical GNN 4.1.0 parser when
revalidating a snapshot bound to its exact commit. Use a matching private
environment to replay those snapshots. The curated package carries the v6
parser. Existing sealed whole-stack and manuscript results remain scoped to
the exact original checkout and release receipts.

- **Requests.** Check existing request files against the target operation's
  argument schema. Preserve the operation name and the original request bytes
  with its recorded identity. The current decoder requires regular, bounded
  UTF-8 JSON files, unique string keys and finite values. The typed API rejects
  unknown or wrongly typed fields. Test any necessary edits on a copy and
  record the version and migration that produced it.
- **Models.** Keep each GNN document with its adjacent `.stack.yaml`. The
  sidecar uses string `"1.0"`, the exact GNN filename and its raw-byte SHA-256.
  Revalidate a changed model and regenerate its binding in a new copy. Keep the
  original file pair and hash available for evidence tied to the old model.
- **Runs and evidence.** Preserve the durable `run_id` and its store and
  artifacts together with producer, source and schema identity. Keep the
  inner `operation_run_id` for the experiment it identifies. Evidence records
  use their own schema version. A bundle with manifest version `1.0.0` remains
  byte-verifiable and leaves reference closure unknown. Version `1.1.0` supports
  explicit closure verification. Keep integrity, replay and qualification
  conclusions separate.
- **Results.** Check the outcome, backend, algorithm and schema before reading a
  posterior. The current HMM v3 analytic result requires its canonical
  probability fields, including nullable float64 projections. An older numeric
  view retains compatibility when its vectors preserve support and unit mass.
  Preserve null cells and the evidence semantics label. The analytic diagnostic
  currently names `log_of_raw_observation_path_factor_weight`.

For the approved stable surfaces, preserve accepted requests and observable
behavior across compatible releases. When a change requires a new contract,
publish the versioned schema, the affected inputs and the migration procedure
with a retained replay case. Keep frozen evidence in its original format and
test any store or artifact migration on a copy.
[Model admission](research/model-validation.md) ·
[Numerical result contracts](research/numerical-precision.md)

## Verification and release identity

The initial interface review at `29263f2a21964f713a5211d9b8e67b2d9fd54046`
validated the 13 request examples and the 15 example GNN/sidecar pairs. At
`f6d677a44406bf3ee58032ec44483fc0203fcb23`, all 29 exported contracts and the
full host suite passed. These include checks for the 49 frozen operation
contracts within the 53-operation registry, all six OpenAPI endpoints,
representative model admission, and the legacy HMM and bundle readers.
Parsing a saved empirical request verifies its input contract. Qualification
requires a run with its own record.

The software uses `active_computeference.__version__` as its package
version source. Hatch reads it for distribution metadata. `computeference
--version`, OpenAPI `info.version`, and the Python import report the same value.
Installed clients can also read `importlib.metadata.version("active-computeference")`.
The private review checkout uses `1.0.0rc1`. The curated source and
distributions report `1.0.0`. The software release record identifies the
version, date, exact source and checksummed artifacts. Operation, model, result, and evidence schema versions retain their
own identities.

The six historical release-candidate install checks matched the 608-file execution
source manifest and all version readouts, opened packaged models and schemas,
verified source custody, and exercised the CLI, OpenAPI, and representative pure
inference. The final 1.0.0 published wheel and the wheel rebuilt from the published
source distribution were byte-identical. All six Linux x86-64 install
checks matched the curated execution-file manifest, reported version 1.0.0
and reproduced the reference Beta-Bernoulli result.
[Release notes](release-notes-1.0.0.md) · [Citation file](../CITATION.cff)
