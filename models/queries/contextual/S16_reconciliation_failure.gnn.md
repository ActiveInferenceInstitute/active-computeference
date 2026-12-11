## GNNSection
LayerQuery_S16_PopulationV2

## GNNVersionAndFlags
GNN v1.1

## ModelName
S16: reconciliation failure rate query, explicit population v2

## ModelAnnotation
Executable v2 population refinement of ../S16_reconciliation_failure.gnn.md (SHA-256 10eaca706312dcbbe7effebd425100fcf00680d0001b947a584154caf26d3ba6). Original documents and historical native observations remain unchanged; no historical batch gains this new prespecification. Normative models remain separate.

One trial: one admitted actual Deployment template revision/spec-generation change, observed until its 10 s absolute deadline including a 500 ms continuously agreeing observation window.
Event y=1: a complete admitted observer reaches the deadline without observedGeneration covering the requested generation and fresh ready UID/full desired updated, ready and total replicas maintained for 500 ms.
Event y=0: the changed desired generation is observed with a fresh correctly labeled ready pod and exactly the desired updated, ready and total replicas maintained 500 ms by the deadline.

At least 6 actual desired-template generation changes occur per fresh control-plane group. Native patch acknowledgment/generation, exact revision labels, complete deployment/pod receipts and stability observation history are retained. A pod deletion with unchanged Deployment generation is a separate failure-recovery experiment and never a desired-state-change trial. Observer gaps/mutation uncertainty remain missing. Stability means repeatedly observed agreement over 500 ms, not proof of unsampled continuous internal state or unbounded convergence.

Uniform independent Beta(1,1) priors are explicit research assumptions, not empirical fits or proof of independence. Context labels are declared in the hash-bound sidecar, and each event carries its exact typed model_context. Per-context minima and calibration thresholds are unchanged; actual stimulus counts increase instead of copying observations. Missing, censored, unsupported and unknown observations remain explicit. Native conformance, calibration and compositions are separately adjudicated. Discrepancies require explicit review before regression adoption. No equation text executes.

## StateSpaceBlock
alpha[1,type=float] # Uniform research prior shape, not fitted data.
beta[1,type=float] # Uniform research prior shape, not fitted data.
p[1,type=float] # Probability of the declared reconciliation_failure event within one admitted context.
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
Executable unfitted research query for S16. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_software.csv; SHA-256: b662b025729b6c7b222da5297e26da680907e48252fc99098715e5445e0df5c9.
