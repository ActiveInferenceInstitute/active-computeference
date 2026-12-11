# Explicit GNN joint frontend

`active_computeference.generative.gnn_joint` admits a GNN frontend for the existing finite-regime composition engine. The current joint sidecars select GNN v6.0.0 at `574a43ed25670d52e1e6c0a8418ab25cb2f47041`. The private package can compile a historical sidecar with the exact 4.1.0 parser. To validate an archived sealed compilation, use its original implementation and source checkout. The frontend admits the reviewed composition graph and treats equation text as documentation.

The two source examples are `models/joints/shared-regime.gnn.md` and `models/joints/selected-two-slice.gnn.md`. They describe the existing three-component/two-regime illustration and the authored thirty-component/one-regime two-slice illustration. Their source-bound child GNNs own the local numerical parameters. The joint GNN itself owns the concrete regime prior, ordered component graph, observations and authored assumptions.

Run this example from the repository root in the installed environment.

```python
from pathlib import Path

from active_computeference.generative.gnn_joint import (
    compile_gnn_composition, compose_gnn_models, validate_gnn_compilation,
)

project = Path.cwd()
compiled = compile_gnn_composition("models/joints/shared-regime.gnn.md", root=project)
validate_gnn_compilation(compiled, "models/joints/shared-regime.gnn.md", root=project)
result = compose_gnn_models("models/joints/shared-regime.gnn.md", root=project)
# result["composition"] is the original sealed finite-regime result.
```

Compilation performs source admission only. Composition performs the existing analytic mathematics; an application's empirical-data entrypoint must retain its VM admission. Only `backend="analytic", seed=0` is supported here because the existing composition engine has that deterministic protocol. Other requests are refused, never silently ignored or replaced. No action is sent to a native target.

These are explicit extension documents. The ordinary `load_model()` / `validate-model` family interface intentionally does not admit their separate `active_computeference_joint` sidecar namespace. A portfolio validator must dispatch by the declared namespace/schema to this frontend and reject unknown forms; it must not treat an arbitrary ordinary-loader error as a reason to skip a model.

## Source contract

The file uses the upstream GNN v1.1 section format and directed annotated edges. This frontend requires its exact section order, `FiniteRegimeComposition` identifier and one `rho={(...)}` literal vector in `InitialParameterization`. The `JointContract` extension is strict JSON data with exactly the declared version, composition identity, scope, assumptions, ordered regime IDs, component records and child source bindings. A `.stack.yaml` sidecar uses strict JSON, a YAML subset, to bind the entire GNN hash and the exact frontend/parser versions. Duplicate keys, malformed UTF-8, nonfinite/lossy numeric JSON, unknown fields, stale hashes, links and traversal paths are rejected.

`rho` and `z` represent the authored regime prior and static regime. Each component has source-derived `x_i` and `y_i` dimensions and domains. Contextual Beta components also have supplied `c_i`; no probability law for allocating contexts is invented. Edges are exactly `rho>z:regime_prior`, `z>x_i:regime_condition`, `x_i>y_i:source_likelihood`, and, when declared, `c_i>y_i:conditioned_context`. These express the explicit conditional product law, not a claim that workload names establish independence or that the selected profiles form a physical causal stack.

The compiler snapshots bounded regular child files before using the existing GNN admission and CompositionSpec checks. All regime variants must retain the same source family, role, profile, dimensions, observable/units contract, ordered contexts and horizon. Unknown or projection-only components cannot supply likelihoods. Output includes exact model/sidecar and producer implementation hashes plus a finite JSON content seal. Rehashing a modified graph does not grant source authority: retained admission recompiles the real sources and compares the complete canonical object without fitting.

The ordinary five inference families may be components. The discrete POMDP has its separate planning/control contract and cannot silently become an ordinary likelihood component. Its two source GNNs already exist under `models/examples/resource_control*.gnn.md`; they describe synthetic planning and process fixtures, not fitted native controllers.

A joint's observation arrays are supplied mathematical/data inputs, including explicit nulls and context coordinates. The frontend never generates observations, fits native rates, supplies missing context choices, establishes calibration or qualifies a profile. The two-slice example's shared static rates and factor independence are authored assumptions; its two abstract indices do not declare a native common clock or stack transition matrix.
