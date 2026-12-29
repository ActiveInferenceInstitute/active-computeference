# schemas/ — the interface contracts

JSON Schema documents that fix the shape of every interchange in the platform:
`AdapterContract`, `BoundaryContract`, `CalibrationProtocol`, `ComponentManifest`,
`CompositionContract`, `Discrepancy`, `DriftRule`, `EventBatch` and their peers.

## Rules

- **A schema change is a contract change.** Widening one to admit a new document makes
  every previously valid document mean something slightly different; do it deliberately
  and record why.
- **Validate each example against the schema.** Treat `tests/fixtures/` as a
  development convention. The curated snapshot omits that directory.
  Only a successful validation establishes that the schema accepts the example.
- **Keep exported copies in step.** Export with
  `active_computeference.schema_export.export_schemas()`, which also takes
  `check=True`, rather than editing a generated copy.
- **Validating a document does not qualify the run that produced it.** A schema says a
  receipt is well formed, not that its numbers are good.
- Keep one schema per concept; do not merge two contracts into one document for
  convenience.
