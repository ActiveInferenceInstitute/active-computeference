## GNNSection
PassiveHMM

## GNNVersionAndFlags
GNN v1.1

## ModelName
HMM Tiny Positive Support

## ModelAnnotation
Constructed numerical precision control. All executable dimensions and numerical parameters are specified in this GNN document. Tiny positive values remain distinct from mathematical impossibility or deterministic zero variance. Native A[observation,state] and B[next_state,previous_state] conventions apply where declared. This is a synthetic mathematical model and does not qualify any computing-stack profile.

## StateSpaceBlock
s[2,type=int]
o[2,type=int]
A[2,2,type=float]
B[2,2,type=float]
D[2,type=float]

## Connections
D>s
B>s
s>o
A>o

## InitialParameterization
A={(1.0e-300,0.0),(1.0,1.0)}
B={(1.0,0.0),(0.0,1.0)}
D={(1.0e-300,1.0)}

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
