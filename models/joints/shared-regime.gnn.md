## GNNSection
FiniteRegimeComposition

## GNNVersionAndFlags
GNN v1.1

## ModelName
scheduler-gc-database — explicit finite-regime GNN frontend

## ModelAnnotation
Explicit synthetic mathematical illustration of shared-regime dependence across three source-mapped event-rate controls; no native observations or causal identification.

The static regime and conditional component product are authored assumptions. Every child law and numerical parameter is defined by a separately bound GNN. Contexts and observations are supplied data; context allocation is not generated. This batch joint has no common physical clock or native execution claim. The explicit adapter checks this graph and compiles it to CompositionSpec; equation text is never evaluated.

## StateSpaceBlock
rho[2,type=float]
z[2,type=int]
x_0[1,type=float]
y_0[1,type=int]
x_1[1,type=float]
y_1[1,type=int]
x_2[1,type=float]
y_2[1,type=int]

## Connections
rho>z:regime_prior
z>x_0:regime_condition
x_0>y_0:source_likelihood
z>x_1:regime_condition
x_1>y_1:source_likelihood
z>x_2:regime_condition
x_2>y_2:source_likelihood

## InitialParameterization
rho={(0.5,0.5)}

## Equations
p(z, local_latents, observations) = p(z) * product_i p_i(local_latents_i, observations_i | z)

## Time
Static
DiscreteTime

## ActInfOntologyAnnotation
rho=PriorBelief
z=HiddenState
x_0=Parameter
y_0=Observation
x_1=Parameter
y_1=Observation
x_2=Parameter
y_2=Observation

## JointContract
{
  "schema_version": "active-computeference.gnn-joint-contract.v1",
  "composition_id": "scheduler-gc-database",
  "scope": "Explicit synthetic mathematical illustration of shared-regime dependence across three source-mapped event-rate controls; no native observations or causal identification.",
  "assumptions": [
    "The static low/high regime is an authored model variable with an explicit equal prior, not an inferred physical fault identity.",
    "Conditional on the shared regime, the three event-rate parameters and their observation blocks are modeled independently.",
    "The numeric binary sequences are mathematical inputs, not native observations or evidence of any historical campaign.",
    "Each component describes one synthetic fixed workload population; active selected queries and their context axes are unchanged."
  ],
  "regime_ids": [
    "low",
    "high"
  ],
  "components": [
    {
      "component_id": "scheduler",
      "profile_id": "H10",
      "observable_id": "scheduler_deadline",
      "units": "dimensionless",
      "model_refs": {
        "low": "models/compositions/scheduler_low.gnn.md",
        "high": "models/compositions/scheduler_high.gnn.md"
      },
      "observations": [
        1,
        1,
        0
      ]
    },
    {
      "component_id": "gc",
      "profile_id": "S02",
      "observable_id": "gc_deadline",
      "units": "dimensionless",
      "model_refs": {
        "low": "models/compositions/gc_low.gnn.md",
        "high": "models/compositions/gc_high.gnn.md"
      },
      "observations": [
        1,
        1,
        1
      ]
    },
    {
      "component_id": "database",
      "profile_id": "S11",
      "observable_id": "transaction_abort",
      "units": "dimensionless",
      "model_refs": {
        "low": "models/compositions/database_low.gnn.md",
        "high": "models/compositions/database_high.gnn.md"
      },
      "observations": [
        0,
        1,
        1
      ]
    }
  ],
  "source_bindings": {
    "models/compositions/database_high.gnn.md": {
      "sha256": "6d445db2e1d624640e04d58f06d9bc510f86364d238c5a0218183ed6960bf90f",
      "bytes": 1208
    },
    "models/compositions/database_high.stack.yaml": {
      "sha256": "c5a37cb7d8aeb25d149be0fd52f8daa2867e54de68f928cc0f4c3ad87efb721c",
      "bytes": 1949
    },
    "models/compositions/database_low.gnn.md": {
      "sha256": "56216b176f73bf07d518ae5be0cc0b3bfa82a7655df845b0b40a5efc67992a44",
      "bytes": 1206
    },
    "models/compositions/database_low.stack.yaml": {
      "sha256": "79bbf29825043b139faac45d019fb7b1782f77293a4ae9c00ed692e122872db7",
      "bytes": 1947
    },
    "models/compositions/gc_high.gnn.md": {
      "sha256": "e5fa56875baa210dabc9267a7cd4eaa6e3b1ceb917ca0037f03dffdba08ebdee",
      "bytes": 1190
    },
    "models/compositions/gc_high.stack.yaml": {
      "sha256": "217ec1a95cae99a2a3b55bd0036ee4027f3e162134e826f622939b56e7a49ce7",
      "bytes": 1914
    },
    "models/compositions/gc_low.gnn.md": {
      "sha256": "e28596f1f76bf12d9d3b81527e777aaaccaaa9865ea7369a5f516cc0b4d1ebfb",
      "bytes": 1188
    },
    "models/compositions/gc_low.stack.yaml": {
      "sha256": "5fff58285db04b386099f2a0208efb014e86e70ef0245e99ddd01ad2b4de16dc",
      "bytes": 1912
    },
    "models/compositions/scheduler_high.gnn.md": {
      "sha256": "004676bba36b3342eb39e59a647e27dfab24f41b146d59e3c6f8f1cdcd009b82",
      "bytes": 1211
    },
    "models/compositions/scheduler_high.stack.yaml": {
      "sha256": "98d653d9e39852f3dde76fb7013433bc2a8e2938d17b084fe282c24badcbc52a",
      "bytes": 1956
    },
    "models/compositions/scheduler_low.gnn.md": {
      "sha256": "68b0daec379e2554ffbe6d4d7fec645c592bd0785de68060cbd86b5c532a5194",
      "bytes": 1209
    },
    "models/compositions/scheduler_low.stack.yaml": {
      "sha256": "3f01db08d4c94395c7def8a15244a32cfddf44588806f483faf9edfc6569a263",
      "bytes": 1954
    }
  }
}

## Footer
Explicit joint-frontend contract v1. Component observation blocks are conditionally independent only under the stated authored assumptions; no native calibration, causal identification or qualification follows.
