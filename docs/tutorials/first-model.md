# First model and retained evidence

This tutorial separates source admission, new empirical execution and inspection of retained evidence. The supplied source package and earlier outputs are preserved.

## 1. Install and inspect

```sh
uv sync --locked
uv run computeference profiles
uv run computeference validate models/examples/hmm.gnn.md
```

The profile and validation commands inspect local inventory and model
source. They report the source checks performed.

Read the GNN document and adjacent `.stack.yaml`. The GNN supplies variables, dimensions, topology and admitted numerical parameters. The sidecar binds its digest and supplies contracts. To change a transition matrix, edit the GNN model and create the corresponding explicit source binding; do not override the matrix in metadata. Keep normative and empirical models as separate files.

## 1b. Pure host model-to-evidence trace (`resource_control.gnn.md`)

To trace a controlled GNN fixture from its native source arrays (`A[o,s]`,
`B[next,prev,action]`, `C[o]`, `D[s]`) through explicit compilation
(`emission[s,o]`, `transition[action,prev,next]`), pure analytic policy
evaluation (`executed_action=False`), and an offline-verifiable schema 1.1
evidence bundle without touching the dedicated VM:

```sh
uv run --no-sync python -B - <<'PY'
import json, tempfile
from pathlib import Path
from active_computeference.inference.planning import plan_discrete
from active_computeference.notation import load_model, revalidate_compiled
from active_computeference.operations import Client

model = revalidate_compiled(load_model(Path("models/examples/resource_control.gnn.md")))
plan = plan_discrete(**model["parameters"], horizon=2)
assert plan["status"] == "completed" and plan["executed_action"] is False

with tempfile.TemporaryDirectory() as tmp:
    with Client(Path(tmp) / "state") as client:
        validated = client.call("validate-model", {"model": "models/examples/resource_control.gnn.md"})
        art = client.store.publish({"model": "resource_control.gnn.md", "plan": plan})
        inspected = client.call("inspect-evidence", {"artifact_id": art})
        bundle = client.call("export-bundle", {"destination": tmp, "run_ids": [validated["run_id"], inspected["run_id"]], "include_source": False})
        verified = client.call("verify-bundle", {"path": bundle["path"]})
        print(json.dumps({"selected_action": plan["selected_action"], "bundle_verified": verified["verified"], "closure_verified": verified["artifact_closure_verified"]}))
PY
```

This trace validates source binding, numerical compilation, and immutable
bundle closure on the host. Policy outputs remain proposals only and do not
authorize actuation or establish native calibration.

## 2. Execute a bounded numerical query in the lab

In the governed lab checkout, check guest admission before dispatch.
The doctor reports the named Lima instance and whether it is running.
Verify guest admission and usable KVM capabilities separately.

```sh
uv run computeference lab doctor
uv run computeference infer models/examples/beta_bernoulli.gnn.md \
  --data data/example-observations.json --backend rxinfer
```

The host transfers the admitted model and request to the dedicated VM. Inspect `requested_backend`, `used_backend`, `executed`, algorithm, runtime, precision, model/input hashes and diagnostics. If admission returns unavailable or unsupported, preserve that outcome and investigate its reason. A posterior from another route must be requested explicitly and kept as a separate computation.

The exact reference is independent mathematical code. Comparing it with a native backend tests selected numerical quantities for that input, not whether a physical or software layer follows the model.

## 3. Inspect the retained research cut

The phase-two artifact index and capability audit remain with the historical
research cut. The [public manuscript](../../manuscript/README.md) summarizes
the study and its evidence. The [selected capability requirements](../../profiles/selected_capabilities.json)
cover the current profiles. Use the original artifacts for claims that
depend on historical native evidence.

If the exact historical export and its request are independently restored and their bytes verified, inspect that retained bundle without executing it. The original `output/reports/phase2/verify-bundle-request.json` is unavailable here; use the actual restored request path:

```sh
uv run computeference call verify-bundle \
  --request RESTORED_VERIFY_REQUEST.json
```

The verification checks retained bytes and manifest closure. Repeating a native experiment requires the admitted VM, pinned dependencies and its protocol. Independently reproducing the scientific interpretation additionally requires an independent method/team and appropriate target/workload controls.


## Availability of historical local targets

The following original relative paths are absent from this working copy. They are recorded for provenance, not linked as available evidence. This does not erase the historical outcome or establish that missing raw artifacts have been recovered.

- `../../output/reports/phase2/artifacts.json`
- `../../output/reports/phase2/IMPLEMENTATION_GAPS.md`
