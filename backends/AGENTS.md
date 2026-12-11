# backends/ — native backend sources

One directory per native backend (`rxinfer/` today): its own project pins, worker entry
point and README.

## Rules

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
