## GNNSection
LayerQuery_S07

## GNNVersionAndFlags
GNN v1.1

## ModelName
S07: quic stream failure rate query

## ModelAnnotation
Executable statistical query for S07: QUIC transport.

Intended query: estimate the workload-conditioned probability of quic stream failure from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one admitted QUIC stream operation after its declared session admission.
Event y=1: the stream ends in a selected reset/error or a prespecified stream deadline failure.
Event y=0: the selected stream transfers the expected exact bytes successfully.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: QUIC/TLS implementations and revisions, session/stream IDs, transport parameters, payload digest and impairment context.
Retained observable: stream identity, exact-byte completion and classified stream error.
Discarded native state: full congestion/crypto state, other streams and physical network timing.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: QUIC v1 RFC9000; TLS integration RFC9001; recovery RFC9002.
Coverage gap: Handshake failures are separate from admitted stream outcomes. Absence of an actual QUIC implementation or qlog cannot produce a normal trial.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[1,type=float] # Uniform research prior shape, not fitted data.
beta[1,type=float] # Uniform research prior shape, not fitted data.
p[1,type=float] # Probability of the declared quic_stream_failure event within one admitted context.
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
Executable unfitted research query for S07. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_software.csv; SHA-256: b662b025729b6c7b222da5297e26da680907e48252fc99098715e5445e0df5c9.
