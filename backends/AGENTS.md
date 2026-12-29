# backends/ — native backend guidance

This guide is the only file shipped in `backends/` in the curated snapshot.
The [Python inference code](../src/active_computeference/inference/README.md)
requires the dedicated guest for native execution. The public package omits
both the RxInfer project and its `worker.jl`. On an admitted guest with Julia,
resolution reports `project_unavailable` unless a suitable project is supplied
separately through `AC_RXINFER_PROJECT`.

## Development checkout conventions

Keep a directory per native backend (for example, `backends/rxinfer/`) with
its project pins, worker entry point and README.

- **Backends run in the dedicated VM.** Nothing here executes on the host; a backend
  comparison, workload run or fault injection belongs to a VM run.
- **The pins are authoritative.** `Project.toml` and `Manifest.toml` fix the backend
  version; a run whose manifest differs is a different experiment and must be recorded as
  one.
- **Never substitute a backend or reference silently.** If a run uses something other than
  what the request declares, state it in that run's evidence; an unstated substitution
  invalidates the comparison.
- **A backend is not qualified because this directory exists**, nor because its adapter,
  manifest or test does. Qualification is a separate, recorded result.
- Keep each backend's own README with it; this guide covers only what is common.
