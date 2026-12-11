## GNNSection
ContextualBetaBernoulli

## GNNVersionAndFlags
GNN v1.1

## ModelName
Two separate conditional Bernoulli rates

## ModelAnnotation
Implemented contextual_beta_bernoulli semantic adapter. Index c selects one
declared conditional parameter p[c]. Its prior shapes are the corresponding
native alpha[c] and beta[c] entries. Each observed pair (c,y) updates only that
parameter. No pooled probability is defined. Independent parameter priors are
a model assumption; IDs do not establish independence of observed workloads.
This mathematical example contains no measured observations or qualification.

## StateSpaceBlock
alpha[2,type=float] # Native positive prior shape for each context.
beta[2,type=float] # Native positive prior shape for each context.
p[2,type=float] # Separate conditional probabilities; no cross-context pooling.
y[2,type=int] # Context-indexed Bernoulli observations supplied externally.

## Connections
alpha>p:prior_shape
beta>p:prior_shape
p>y:conditional_binary_observation

## InitialParameterization
alpha={(2.0,5.0)}
beta={(3.0,7.0)}

## Equations
p_c \sim Beta(alpha_c,beta_c)
y_t \mid c_t,p \sim Bernoulli(p_{c_t})
# Documentation of a predefined adapter; equation text is never evaluated.

## Time
Dynamic
DiscreteTime
# One externally admitted observation per index, not a native clock.

## ActInfOntologyAnnotation
p=Parameter
y=Observation

## Footer
Native GNN matrices and dimensions determine execution. Sidecar labels name
exactly this parameter axis and cannot change its size or numerical values.
