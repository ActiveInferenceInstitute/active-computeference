## GNNSection
PassiveHMM

## GNNVersionAndFlags
GNN v1.1

## ModelName
Hmm

## ModelAnnotation
Synthetic two-state passive HMM with three observations. Native A[observation,state] and B[next_state,previous_state] are column-stochastic. Normative assumptions for a mathematical control fixture.

## StateSpaceBlock
s[2,type=int]
o[3,type=int]
A[3,2,type=float]
B[2,2,type=float]
D[2,type=float]

## Connections
D>s
B>s
s>o
A>o

## InitialParameterization
A={(0.7,0.2),(0.2,0.3),(0.1,0.5)}
B={(0.8,0.25),(0.2,0.75)}
D={(0.6,0.4)}

## Equations
P(o_t\mid s_t)=A[o_t,s_t];\quad P(s_{t+1}\mid s_t)=B[s_{t+1},s_t]

## Time
Dynamic
DiscreteTime
ModelTimeHorizon=8

## ActInfOntologyAnnotation
s=HiddenState
o=Observation
A=LikelihoodMatrix
B=TransitionMatrix
D=PriorBelief

## Footer
End of synthetic mathematical fixture; no hardware or calibrated-stack claim.
