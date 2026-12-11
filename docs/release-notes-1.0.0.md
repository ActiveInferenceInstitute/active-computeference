# Active Computeference 1.0.0

- Package metadata, the import, `computeference --version`, and OpenAPI report
  the same version. The curated source and installed wheel carry the same
  execution files.
- Model admission uses the GNN v6.0.0 parser subset. The adapter preserves the
  representation of braced numeric rows, and rejects conflicting variable
  attributes before compiling an executable model.
- The scalar Kalman filter uses `scalar_kalman_rts_exact_v4` to preserve
  representable results at extreme observation scales. An update or likelihood
  outside float64 range produces a structured precision outcome. Keep earlier
  results with their original algorithm identifier.
- The categorical HMM labels `log_evidence` as the log of the raw observation
  path factor weight. Keep the normalization stage, centered log weights,
  support masks, and unavailable float64 projections when recording results.

The software record lists the curated source snapshot
`active-computeference-1.0.0-curated-source.tar.gz`, the wheel
`active_computeference-1.0.0-py3-none-any.whl` and the source distribution
`active_computeference-1.0.0.tar.gz`. Verify their hashes against the
separate release manifest.

Install a checksummed wheel or build the source distribution in an isolated
Python environment. The curated package supports portable model and schema
validation and analytic inference. Native qualification and full retained-source
verification depend on the dedicated lab and its governed inputs.

Use [CITATION.cff](../CITATION.cff) and the software release record to cite
the version and record the date, filename, and SHA-256 of the artifact used.
Cite the linked manuscript edition when referencing its results. Native
evidence in that edition describes its original virtual source and boot.
[Software release record](https://doi.org/10.5281/zenodo.25071355) ·
[Manuscript and model atlas record](https://doi.org/10.5281/zenodo.25071359)
