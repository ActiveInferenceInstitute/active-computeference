## GNNSection
LayerQuery_S06_PopulationV2

## GNNVersionAndFlags
GNN v1.1

## ModelName
S06: retransmission rate query, explicit population v2

## ModelAnnotation
Executable v2 population refinement of ../S06_retransmission.gnn.md (SHA-256 3ddfa4b96b8f141f9aa8d2f1df25f436cf0672cb533c48539b50b52f28046e60). Original documents and historical native observations remain unchanged; no historical batch gains this new prespecification. Normative models remain separate.

One trial: one completed fresh native client TCP connection, from just before connect through exact payload send, SHUT_WR and response read EOF to the TCP_INFO receipt.
Event y=1: the client-direction cumulative tcpi_total_retrans counter is nonzero at the receipt instant.
Event y=0: the completed exact-byte connection has a confirmed zero client-direction cumulative retransmission counter.

The admitted scope includes SYN, payload and any FIN retransmission before the receipt; it is explicitly not payload-only or reverse-direction attribution. Fresh socket endpoint identities and monotonic start/receipt brackets are retained. Packetdrill timer/reordering cases remain separate. Connections share one named netem topology per group.

Uniform independent Beta(1,1) priors are explicit research assumptions, not empirical fits or proof of independence. Context labels are declared in the hash-bound sidecar, and each event carries its exact typed model_context. Per-context minima and calibration thresholds are unchanged; actual stimulus counts increase instead of copying observations. Missing, censored, unsupported and unknown observations remain explicit. Native conformance, calibration and compositions are separately adjudicated. Discrepancies require explicit review before regression adoption. No equation text executes.

## StateSpaceBlock
alpha[1,type=float] # Uniform research prior shape, not fitted data.
beta[1,type=float] # Uniform research prior shape, not fitted data.
p[1,type=float] # Probability of the declared retransmission event within one admitted context.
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
Executable unfitted research query for S06. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_software.csv; SHA-256: b662b025729b6c7b222da5297e26da680907e48252fc99098715e5445e0df5c9.
