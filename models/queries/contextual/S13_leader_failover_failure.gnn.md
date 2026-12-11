## GNNSection
LayerQuery_S13_PopulationV2

## GNNVersionAndFlags
GNN v1.1

## ModelName
S13: leader failover failure rate query, explicit population v2

## ModelAnnotation
Executable v2 population refinement of ../S13_leader_failover_failure.gnn.md (SHA-256 4b9b6927bf319f8d686615ba0f6600e8c62d1f5b512e34b64126127b965d78b4). Original documents and historical native observations remain unchanged; no historical batch gains this new prespecification. Normative models remain separate.

One trial: one fresh three-member native etcd cluster epoch beginning at an actual elected-leader SIGKILL and ending at the absolute 15 s deadline or verified new-leader quorum progress.
Event y=1: a complete admitted observer reaches the absolute deadline without both a distinct consistent elected leader and acknowledged/read-back register progress.
Event y=0: a distinct consistent elected leader, positive acknowledged write revision and exact read-back on both surviving members are all observed by that same deadline.

Each primary trial owns a fresh three-member process/data set; at least 8 clusters per group. The previous/new leader identities, status polling, actual fault instant and complete write/read receipts are retained. The 15 s bound includes all leader checks, writes and read-back, not only health waiting. Missing instrumentation/pre-fault admission stays missing; an observed deadline failure is a failure. Finite register-history checking is a separate independent oracle; all clusters still share VM/kernel/storage/tool identities.

Uniform independent Beta(1,1) priors are explicit research assumptions, not empirical fits or proof of independence. Context labels are declared in the hash-bound sidecar, and each event carries its exact typed model_context. Per-context minima and calibration thresholds are unchanged; actual stimulus counts increase instead of copying observations. Missing, censored, unsupported and unknown observations remain explicit. Native conformance, calibration and compositions are separately adjudicated. Discrepancies require explicit review before regression adoption. No equation text executes.

## StateSpaceBlock
alpha[1,type=float] # Uniform research prior shape, not fitted data.
beta[1,type=float] # Uniform research prior shape, not fitted data.
p[1,type=float] # Probability of the declared leader_failover_failure event within one admitted context.
y[1,type=int] # Binary native observation under the explicit trial contract above.

## Connections
alpha>p:prior_shape
beta>p:prior_shape
p>y:binary_observation

## InitialParameterization
alpha={(1.0)}
beta={(1.0)}

## Equations
p \sim \mathrm{Beta}(alpha,beta)
y_t \mid p \sim \mathrm{Bernoulli}(p)
# No equation replaces the native state transition or creates empirical evidence.

## Time
Dynamic
DiscreteTime
# One index per admitted observation; this is not native clock or timing fidelity.

## ActInfOntologyAnnotation
p=Parameter
y=Observation

## Footer
Executable unfitted research query for S13. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_software.csv; SHA-256: b662b025729b6c7b222da5297e26da680907e48252fc99098715e5445e0df5c9.
