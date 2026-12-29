# src/ — core algorithms and the vendored upstream

Core algorithms live in `src/active_computeference/`. The active GNN
parser and schema live in `src/active_computeference/_vendor/upstream_gnn_v6/`.
The curated snapshot includes only that vendor version. Replaying older
snapshots requires a matching private checkout with the historical parser in
`_vendor/upstream_gnn/`. See [compatibility](../docs/compatibility.md#preserving-existing-inputs-and-evidence).
Vendored code is excluded from first-party coverage.

## Rules

- **Keep vendor revisions separate.** Preserve each parser's upstream licence,
  attribution, and hash manifest. Place Computeference-specific admission and
  compatibility behavior in the notation adapter and test it against the genuine parsers.
- **Core algorithms belong here**, not in `scripts/`. A script that starts computing is a
  defect.
- **Keep the evidence planes distinct**: native semantics, GNN projections, normative
  models, empirical observations. A projection is not a measurement and an adapter is not
  a qualification.
- **No silent substitution.** Never swap a backend or reference implementation without
  recording the change; a substitution that is not stated invalidates the comparison.
- Real computation only, no mocks; pure math unit tests run on the host.
