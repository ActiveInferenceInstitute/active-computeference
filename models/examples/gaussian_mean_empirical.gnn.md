## GNNSection
GaussianMean

## GNNVersionAndFlags
GNN v1.1

## ModelName
Gaussian Mean Empirical

## ModelAnnotation
Synthetic unknown Gaussian mean with known observation variance and an explicit Gaussian prior. Separate synthetic empirical candidate; these values are not fitted measurements and do not establish calibration.

## StateSpaceBlock
prior_mean[1,type=float]
prior_variance[1,type=float]
observation_variance[1,type=float]
mu[1,type=float]
y[1,type=float]

## Connections
prior_mean>mu
prior_variance>mu
mu>y
observation_variance>y

## InitialParameterization
prior_mean={(0.5)}
prior_variance={(5.0)}
observation_variance={(1.5)}

## Equations
mu \sim \mathcal{N}(prior\_mean,prior\_variance);\quad y_t \sim \mathcal{N}(mu,observation\_variance)

## Time
Dynamic
DiscreteTime
ModelTimeHorizon=8

## ActInfOntologyAnnotation
mu=HiddenState
y=Observation

## Footer
End of synthetic mathematical fixture; no hardware or calibrated-stack claim.
