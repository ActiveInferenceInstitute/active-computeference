## GNNSection
LayerQuery_S06

## GNNVersionAndFlags
GNN v1.1

## ModelName
S06: retransmission rate query

## ModelAnnotation
Executable statistical query for S06: TCP and UDP transport.

Intended query: estimate the workload-conditioned probability of retransmission from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one completed, independently observed TCP transfer attempt.
Event y=1: at least one retransmission is attributed to that transfer.
Event y=0: the completed transfer has confirmed zero retransmissions.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: TCP/kernel profile, connection identity and sequence range, tracing/counter attribution, load and loss/reorder injection.
Retained observable: transfer identity, completion and attributed retransmission occurrence.
Discarded native state: congestion-control internal state, exact RTT path and unrelated flows.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: TCP RFC9293; UDP RFC768 with IP-version-dependent requirements.
Coverage gap: Application retries are not TCP retransmissions. Missing packet/counter evidence must not be counted as zero retransmissions.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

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
