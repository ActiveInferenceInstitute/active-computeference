## GNNSection
LayerQuery_S05

## GNNVersionAndFlags
GNN v1.1

## ModelName
S05: route unreachability rate query

## ModelAnnotation
Executable statistical query for S05: Internet; forwarding; routing.

Intended query: estimate the workload-conditioned probability of route unreachability from independently retained binary observations. This model does not generate observations or emulate the native layer.

One trial: one fully classified reachability/forwarding probe under a named routing context.
Event y=1: the declared destination is unreachable under the explicit error/deadline rule.
Event y=0: the declared destination is reached according to the selected check.
Unknown, missing, censored and not-modeled observations remain explicit; they are not fabricated successes or failures.

Required workload/fault context: address family/topology, routes and policy revisions, namespace, destination, hop/deadline and injection rules.
Retained observable: probe/route context and classified reachability outcome.
Discarded native state: complete router state, convergence dynamics and physical link timing.

Research assumption: alpha=1 and beta=1 specify an explicit uniform Beta prior, not fitted measurements. Conditional exchangeability of trials is a modeling assumption; correlated workloads require separate grouping/hierarchical models or a reviewed extension. Posterior inference alone does not establish calibration or qualification.

Native contract remains separate: IPv6 RFC8200; BGP4 RFC4271 plus relevant updates; IPv4 and ICMP/ARP/NDP need separate profiles.
Coverage gap: Unavailable monitoring and absent classification are missing. A local routing-table read alone cannot label destination reachability.
The original normative layer projection and this empirical query remain separate documents. Discrepancies require explicit review before any regression adoption.

## StateSpaceBlock
alpha[1,type=float] # Uniform research prior shape, not fitted data.
beta[1,type=float] # Uniform research prior shape, not fitted data.
p[1,type=float] # Probability of the declared route_unreachability event within one admitted context.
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
Executable unfitted research query for S05. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_software.csv; SHA-256: b662b025729b6c7b222da5297e26da680907e48252fc99098715e5445e0df5c9.
