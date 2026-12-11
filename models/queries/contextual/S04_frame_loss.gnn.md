## GNNSection
LayerQuery_S04_PopulationV2

## GNNVersionAndFlags
GNN v1.1

## ModelName
S04: frame loss rate query, explicit population v2

## ModelAnnotation
Executable v2 population refinement of ../S04_frame_loss.gnn.md (SHA-256 ccc6d760a05543ed4d109b3852f20dde03e0ac68697fe450a53787dd077475ff). Original documents and historical native observations remain unchanged; no historical batch gains this new prespecification. Normative models remain separate.

One trial: one accepted native frame emitted within a retained absolute 3 s AF_PACKET observation window, conditional on its distinct destination MAC context.
Event y=1: the unique exact emitted frame has no timely exact-byte receive at the declared AF_PACKET observation point.
Event y=0: exactly one matching frame is captured by the deadline with a complete zero-socket-drop observer.

Ordered contexts are unicast (HOST), broadcast (BROADCAST), and otherhost (OTHERHOST). Each receives at least 128 actual emitted frames per group; contexts never share a fitted rate. This is AF_PACKET visibility, not proof of host protocol delivery. Sender bounds and socket packet/drop counts admit the observer; late frames remain separate. Queue-overflow negative cases and ns-3 are separate populations.

Uniform independent Beta(1,1) priors are explicit research assumptions, not empirical fits or proof of independence. Context labels are declared in the hash-bound sidecar, and each event carries its exact typed model_context. Per-context minima and calibration thresholds are unchanged; actual stimulus counts increase instead of copying observations. Missing, censored, unsupported and unknown observations remain explicit. Native conformance, calibration and compositions are separately adjudicated. Discrepancies require explicit review before regression adoption. No equation text executes.

## StateSpaceBlock
alpha[3,type=float] # Uniform research prior shape, not fitted data.
beta[3,type=float] # Uniform research prior shape, not fitted data.
p[3,type=float] # Probability of the declared frame_loss event within one admitted context.
y[3,type=int] # Binary native observation under the explicit trial contract above.

## Connections
alpha>p:prior_shape
beta>p:prior_shape
p>y:conditional_binary_observation

## InitialParameterization
alpha={(1.0,1.0,1.0)}
beta={(1.0,1.0,1.0)}

## Equations
p_c \sim \mathrm{Beta}(alpha_c,beta_c)
y_t \mid c_t,p \sim \mathrm{Bernoulli}(p_{c_t})
# Documentation of the predefined contextual adapter; never equation evaluation.

## Time
Dynamic
DiscreteTime
# One index per admitted observation; this is not native clock or timing fidelity.

## ActInfOntologyAnnotation
p=Parameter
y=Observation

## Footer
Executable unfitted research query for S04. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_software.csv; SHA-256: b662b025729b6c7b222da5297e26da680907e48252fc99098715e5445e0df5c9.
