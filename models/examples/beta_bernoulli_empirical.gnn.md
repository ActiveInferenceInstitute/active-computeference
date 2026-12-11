## GNNSection
BetaBernoulli

## GNNVersionAndFlags
GNN v1.1

## ModelName
Beta Bernoulli Empirical

## ModelAnnotation
Synthetic Bernoulli-event probability inference with an explicitly declared Beta prior. Separate synthetic empirical candidate; these values are not fitted measurements and do not establish calibration.

## StateSpaceBlock
alpha[1,type=float]
beta[1,type=float]
p[1,type=float]
y[1,type=int]

## Connections
alpha>p
beta>p
p>y

## InitialParameterization
alpha={(1.5)}
beta={(2.5)}

## Equations
p \sim \mathrm{Beta}(alpha,beta);\quad y_t \sim \mathrm{Bernoulli}(p)

## Time
Dynamic
DiscreteTime
ModelTimeHorizon=8

## ActInfOntologyAnnotation
p=Parameter
y=Observation

## Footer
End of synthetic mathematical fixture; no hardware or calibrated-stack claim.
