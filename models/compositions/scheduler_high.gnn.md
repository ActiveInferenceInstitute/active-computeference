## GNNSection
AuthoredSharedRegime_scheduler_high

## GNNVersionAndFlags
GNN v1.1

## ModelName
H10 scheduler: authored high regime mathematical rate

## ModelAnnotation
A synthetic mathematical conditional model for one explicitly declared scheduler_deadline event rate. The Beta(9.0,1.0) prior is authored for this shared-regime illustration, not fitted or selected from native observations. This is not the active empirical query, a native generator, a measured production rate or a causal claim. The three observation blocks are assumed conditionally independent given an explicitly modeled static low/high regime. Native profile semantics, context refinements and historical campaign outcomes remain separate.

## StateSpaceBlock
alpha[1,type=float]
beta[1,type=float]
p[1,type=float]
y[1,type=int]

## Connections
alpha>p:prior_shape
beta>p:prior_shape
p>y:binary_observation

## InitialParameterization
alpha={(9.0)}
beta={(1.0)}

## Equations
p \sim \mathrm{Beta}(alpha,beta)
y_t \mid p \sim \mathrm{Bernoulli}(p)

## Time
Dynamic
DiscreteTime

## ActInfOntologyAnnotation
p=Parameter
y=Observation

## Footer
Authored mathematical composition control. No native observations, fitting or qualification.
