## GNNSection
LayerQuery_S07_PopulationV2

## GNNVersionAndFlags
GNN v1.1

## ModelName
S07: quic stream failure rate query, explicit population v2

## ModelAnnotation
Executable v2 population refinement of ../S07_quic_stream_failure.gnn.md (SHA-256 60ad3a4c2cd9b69ca37ce5ccc5d13111c9102bfc745d40e7e221d150dae5df7b). Original documents and historical native observations remain unchanged; no historical batch gains this new prespecification. Normative models remain separate.

One trial: one server-observed QUIC-v1/H3 request stream after session admission, within its own prespecified 4 s request-to-exact-byte-observation deadline.
Event y=1: retained native bytes differ from expected bytes, a selected native stream reset/error occurs, or the admitted stream has not completed exact bytes by its absolute deadline.
Event y=0: the complete received body equals the submitted reference bytes and this exact-byte observation occurred by the stream deadline.

Ordered contexts are baseline, migration, loss, migration-loss, each with at least 128 fresh stream requests. Each context uses one separately identified session; session/stream IDs and resource identities remain explicit, and streams within a session are dependent. A missing server request means handshake/stream admission is unknown, not an invented stream failure. Same-length corruption is an error. Native file creation, exact-byte observation times, qlog and CLI receipts remain separate evidence.

Uniform independent Beta(1,1) priors are explicit research assumptions, not empirical fits or proof of independence. Context labels are declared in the hash-bound sidecar, and each event carries its exact typed model_context. Per-context minima and calibration thresholds are unchanged; actual stimulus counts increase instead of copying observations. Missing, censored, unsupported and unknown observations remain explicit. Native conformance, calibration and compositions are separately adjudicated. Discrepancies require explicit review before regression adoption. No equation text executes.

## StateSpaceBlock
alpha[4,type=float] # Uniform research prior shape, not fitted data.
beta[4,type=float] # Uniform research prior shape, not fitted data.
p[4,type=float] # Probability of the declared quic_stream_failure event within one admitted context.
y[4,type=int] # Binary native observation under the explicit trial contract above.

## Connections
alpha>p:prior_shape
beta>p:prior_shape
p>y:conditional_binary_observation

## InitialParameterization
alpha={(1.0,1.0,1.0,1.0)}
beta={(1.0,1.0,1.0,1.0)}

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
Executable unfitted research query for S07. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_software.csv; SHA-256: b662b025729b6c7b222da5297e26da680907e48252fc99098715e5445e0df5c9.
