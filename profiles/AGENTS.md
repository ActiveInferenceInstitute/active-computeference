# profiles/ — declarations and pins

JSON declarations that a run is composed from: `layers.json`, `empirical_queries.json`,
the `network-native-*` admission, query-catalog and tool-lock files, and the
`os-runtime-*` pins and observation maps.

## Rules

- **These are declarations, not results.** A profile says what should be measured and
  with which pins. It is not evidence that a measurement happened.
- **Pins are locked on purpose.** A tool lock or native pin exists so a later run can be
  told apart from an earlier one; changing a pin means a new profile, not an edit to a
  measured one.
- **No profile is qualified because its manifest, adapter or test exists.**
- **Keep the observation map and the query catalogue in step** with the layers they refer
  to; a query that names a layer the platform no longer has is a defect.
- Profile changes that would move a measured number need a re-run in the VM, recorded as
  its own result.
