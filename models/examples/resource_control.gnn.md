## GNNSection
DiscreteResourceControl

## GNNVersionAndFlags
GNN v1.1

## ModelName
Resource control — synthetic discrete POMDP

## ModelAnnotation
Two latent load regimes (healthy, overloaded), two noisy observations and two hypothetical actions (wait, reduce load). This is an executable planning control fixture. It is not a fitted resource controller or permission to actuate a host. Native B is [next_state,previous_state,action]; C is a positive normalized observation-preference distribution.

## StateSpaceBlock
s[2,type=int]
o[2,type=int]
u[2,type=int]
A[2,2,type=float]
B[2,2,2,type=float]
D[2,type=float]
C[2,type=float]

## Connections
D>s
B>s
u>B
s>o
A>o
C>u

## InitialParameterization
A={(0.95,0.1),(0.05,0.9)}
B={((0.95,0.8),(0.2,0.6)),((0.05,0.2),(0.8,0.4))}
D={(0.5,0.5)}
C={(0.8,0.2)}

## Equations
P(o_t|s_t)=A[o_t,s_t]; P(s_{t+1}|s_t,u_t)=B[s_{t+1},s_t,u_t]; P_preferred(o)=C[o]

## Time
Dynamic
DiscreteTime
ModelTimeHorizon=4

## ActInfOntologyAnnotation
s=HiddenState
o=Observation
u=Action
A=LikelihoodMatrix
B=TransitionMatrix
D=PriorBelief
C=PreferenceDistribution

## Footer
Synthetic planning fixture. Native preferences remain authoritative. No real-system control or calibration claim.
