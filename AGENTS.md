# Active Computeference — agent guidance

Repository-level operating contract for the `active_computeference` package. Read
[`docs/architecture.md`](docs/architecture.md) first; it is the authoritative
description of the execution and evidence planes. This file is the short,
normative summary for agents working in this repository. Read the nearest
directory-level `AGENTS.md` ([`src/`](src/AGENTS.md), [`backends/`](backends/AGENTS.md),
[`profiles/`](profiles/AGENTS.md), [`schemas/`](schemas/AGENTS.md)) before changing code.

## What this repository is

Active Computeference provides executable Generalized Notation Notation (GNN)
models of computing systems — instruction set, OS runtime, networking, services,
storage — plus the Bayesian inference that runs them and the evidence machinery
that keeps measurement claims separate from model output.

- Repository: `active-computeference`
- Distribution: `active-computeference`
- Import package: `active_computeference`
- Console script: `computeference`

The public GitHub snapshot is curated. Software 1.0.0 is archived on Zenodo; the
committed manuscript edition is 1.0.2. Retained lab inputs, the dedicated guest
VM and the private replay sources are outside this snapshot. Do not present a
curated run as full retained-source verification.

## Layout

| Path | Responsibility |
|---|---|
| `src/active_computeference/` | Package source: operations registry and CLI, execution/store, JSON codec, inference, campaigns, performance, stack harness, reporting |
| `src/active_computeference/native/` | Native semantics: RV32I, OS runtime, hardware calibration, network/request/service/retry trials |
| `src/active_computeference/notation/` | GNN loader and pinned-parser adapter |
| `src/active_computeference/_vendor/upstream_gnn_v6/` | Vendored GNN parser v6.0.0 subset with import namespace changes |
| `models/` | Executable GNN documents and `.stack.yaml` sidecars: `examples/`, `layers/`, `queries/`, `compositions/`, `joints/` |
| `profiles/` | Admission, qualification and capability profiles |
| `schemas/` | JSON Schemas for contracts, evidence records and operations |
| `data/` | Observation fixtures |
| `docs/` | Architecture, compatibility, API, research notes, tutorials, release notes |
| `manuscript/` | Published manuscript PDF, release metadata and rendering notices |
| `provenance/` | Upstream parser pin, hashes and licence template |
| `backends/` | Optional backend notes and their agent guidance |

## Non-negotiable rules

1. **Keep the evidence planes distinct.** Native semantics, parsed GNN
   projections, normative models, empirical observations and VM execution are
   different planes. A projection is not a measurement, an adapter is not a
   qualification, and a digest establishes custody, not truth.
2. **GNN documents are canonical inputs.** Each document has a neighbouring
   `.stack.yaml` sidecar binding its filename, SHA-256, family and role. Sidecars
   cannot override native values; update the hash deliberately after editing a
   GNN document and never treat the new hash as certification of new semantics.
3. **No silent substitution or fallback.** A backend, reference implementation
   or model that cannot run reports itself unavailable. Never convert a missing
   runtime, VM or guest into a pass.
4. **Real computation only.** No mocks, stubs or fabricated results. Every
   number in documentation comes from an executed command with that command
   recorded. "Not run" is a valid status.
5. **Do not hand-edit generated or archived material.** Receipts, manifests and
   rendered artifacts are produced by their tools. The vendored parser keeps its
   upstream licence, NOTICE and hash manifest.
6. **Preserve user work.** Repository writes use topic branch → PR; never
   force-push or rewrite published history.
7. **Licensing is split.** First-party software and executable models are MIT;
   first-party documentation and manuscript text are CC BY 4.0. See
   [`LICENSE.md`](LICENSE.md) and [`NOTICE.md`](NOTICE.md). Do not relicense
   third-party material.

## Commands

Python 3.13 or newer, managed by `uv` with a committed lockfile.

```bash
uv sync --locked                                              # install the package
# Allocate a separate state directory for this validation and keep its location.
export ACTIVE_COMPUTEFERENCE_STATE="$(mktemp -d)"
printf 'Run state in %s\n' "$ACTIVE_COMPUTEFERENCE_STATE"
uv run --locked computeference --version
uv run --locked computeference validate models/examples/hmm.gnn.md
uv run --locked computeference profiles
uv run --locked pytest -q
```

`validate` is the check that this repository supports without the lab: it parses
the bundled GNN document and returns exit `0` with the admitted model contract.
Analytic inference is exercised through the Python API:

```python
from active_computeference.inference import infer

result = infer("beta_bernoulli", {"alpha": 2, "beta": 3}, [1, 0, 1])
print(result["posterior"]["mean"])
```

The checkout includes a focused resource-resolution suite. It builds a wheel
and uses `uv` to install it under an unrelated project. The suite covers the
source checkout, ordinary wheel, embedded wheel and explicit root override. Run these tests
from the checkout with the locked development dependencies.

The state path holds the run database and content-addressed artifacts.
For retained checks, choose a durable path outside the checkout before
running the commands. Keep all existing runs intact. A root-local database
and JSON artifacts are ignored by Git and still require separate custody.

What does not run from this snapshot, and must not be reported as a pass:

- `computeference run-suite` needs the admitted dedicated VM; without it the
  call returns status `unavailable` and exit `1`.
- `ruff check .` and `ruff format --check .` report findings that predate the
  current rule set. They are not a merge gate for this snapshot; do not reformat
  the tree to satisfy them.

The host gate runs in `.github/workflows/ci.yml` on Python 3.13 through
`uv sync --locked`, the `computeference` checks and `pytest -q`. Run the same
commands locally on the exact commit under review and quote them, not a summary.

The `>=90%` first-party coverage gate is `active_computeference.coverage_gate.combine`
over admitted host and guest receipts (`computeference cohort combine-coverage`).
It is not the host unit suite: `pytest --cov` here measures single-digit coverage
because the scientific modules run in the VM cohort, so quote the combined gate's
receipt rather than a host coverage table.

## Documentation

- [Documentation index](docs/README.md)
- Architecture and evidence planes: [`docs/architecture.md`](docs/architecture.md)
- Compatibility and admission: [`docs/compatibility.md`](docs/compatibility.md)
- Operation inventory: [`docs/api/README.md`](docs/api/README.md)
- Model atlas: [`models/README.md`](models/README.md)
- Tutorial: [`docs/tutorials/first-model.md`](docs/tutorials/first-model.md)
- Release notes: [`docs/release-notes-1.0.0.md`](docs/release-notes-1.0.0.md)
- Attribution and retained sources: [`NOTICE.md`](NOTICE.md)
