## GNNSection
ContinuousLinearGaussian

## GNNVersionAndFlags
GNN v1.1

## ModelName
Lgssm Empirical

## ModelAnnotation
Synthetic scalar linear Gaussian state-space model. Inference observes the initial latent state before the first transition. Separate synthetic empirical candidate; these values are not fitted measurements and do not establish calibration.

## StateSpaceBlock
s[1,type=float]
o[1,type=float]
F[1,1,type=float]
H[1,1,type=float]
Q[1,1,type=float]
R[1,1,type=float]
prior_mean[1,type=float]
prior_cov[1,1,type=float]

## Connections
F>s
Q>s
s>o
H>o
R>o
prior_mean>s
prior_cov>s

## InitialParameterization
F={(0.85)}
H={(1.0)}
Q={(0.15)}
R={(0.5)}
prior_mean={(0.2)}
prior_cov={(1.2)}

## Equations
s_{t+1}=F s_t+\epsilon_t;\quad o_t=H s_t+\eta_t;\quad \epsilon_t\sim\mathcal{N}(0,Q),\eta_t\sim\mathcal{N}(0,R)

## Time
Dynamic
DiscreteTime
ModelTimeHorizon=8

## ActInfOntologyAnnotation
s=HiddenState
o=Observation

## Footer
End of synthetic mathematical fixture; no hardware or calibrated-stack claim.
