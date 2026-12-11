## GNNSection
LayerQuery_S11_PopulationV2

## GNNVersionAndFlags
GNN v1.1

## ModelName
S11: transaction abort rate query, explicit population v2

## ModelAnnotation
Executable v2 population refinement of ../S11_transaction_abort.gnn.md (SHA-256 7decbef35935a2520fb61c0e731482a53e37e56fe3bfbac7a0a6139cda602c13). Original documents and historical native observations remain unchanged; no historical batch gains this new prespecification. Normative models remain separate.

One trial: one native SERIALIZABLE unique-key transaction attempt observed through terminal COMMIT or ROLLBACK and its native SQLSTATE/command tag.
Event y=1: the transaction terminally aborts with selected 23505 unique_violation or 40001 serialization_failure.
Event y=0: the terminal COMMIT succeeds with SQLSTATE 00000 and native COMMIT command tag.

The scalar population is the prespecified randomized duplicate-key versus fresh-key constraint workload on PostgreSQL 16, not the separate overlapping SSI workload. An INSERT success is not a COMMIT receipt; unknown commit outcome remains missing. Each terminal receipt and exact final rows are retained, including pre-commit cause and rollback completion. Post-crash recovery and SSI checks stay separate.

Uniform independent Beta(1,1) priors are explicit research assumptions, not empirical fits or proof of independence. Context labels are declared in the hash-bound sidecar, and each event carries its exact typed model_context. Per-context minima and calibration thresholds are unchanged; actual stimulus counts increase instead of copying observations. Missing, censored, unsupported and unknown observations remain explicit. Native conformance, calibration and compositions are separately adjudicated. Discrepancies require explicit review before regression adoption. No equation text executes.

## StateSpaceBlock
alpha[1,type=float] # Uniform research prior shape, not fitted data.
beta[1,type=float] # Uniform research prior shape, not fitted data.
p[1,type=float] # Probability of the declared transaction_abort event within one admitted context.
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
Executable unfitted research query for S11. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_software.csv; SHA-256: b662b025729b6c7b222da5297e26da680907e48252fc99098715e5445e0df5c9.
