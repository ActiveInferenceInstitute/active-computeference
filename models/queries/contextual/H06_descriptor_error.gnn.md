## GNNSection
LayerQuery_H06_PopulationV2

## GNNVersionAndFlags
GNN v1.1

## ModelName
H06: descriptor error rate query, explicit population v2

## ModelAnnotation
Executable v2 population refinement of ../H06_descriptor_error.gnn.md (SHA-256 f015903073e42ad7b78719ba0efa58fa69908878670e72acbfe4f618453e5d64). The original query remains unchanged and unfitted; historical observations do not gain this new prespecification. Normative layer models remain separate.

This explicit extension admits three distinct native operation units with separate parameters. normal-descriptor: one actual used-ring completion, including completion-before-reset; compare the raw ID,length,address,flags,next,ownership-epoch,occurrence-count,status tuple against independently retained submission/length/ownership values. malformed-head and queue-overflow: one queue publication with an attributable DEVICE_NEEDS_RESET terminal notification, never COUNT copied descriptor trials. For these latter contexts raw status 64 differs from the explicit non-error baseline 0 and y=1 records the attributed error notification; it does not mean erroneous device behavior.

Normal completed descriptor tuple mismatch or device-error bit gives 1; exact completion gives 0. Invalid-head and overflow terminal error notification gives 1; an uncompleted/errorless operation is censored, not 0. Immediate reset-race remains separate native allowed-outcome evidence. 64 actual operations per context per phase; normal descriptor order is unconstrained but IDs must be unique and lengths/ownership correct.

The native numerical fields are projected by an explicit predefined adapter; no equation text executes and no pass/conformance verdict supplies y. Per-context minima and unchanged thresholds are enforced separately. Independent Beta priors are a research assumption, not proof of workload independence. Native conformance, empirical calibration and composition obligations remain separate. Discrepancy adoption is an explicit review decision.

## StateSpaceBlock
alpha[3,type=float] # Uniform research prior shape, not fitted data.
beta[3,type=float] # Uniform research prior shape, not fitted data.
p[3,type=float] # Probability of the declared descriptor_error event within one admitted context.
y[3,type=int] # Binary native observation under the explicit trial contract above.

## Connections
alpha>p:prior_shape
beta>p:prior_shape
p>y:conditional_binary_observation

## InitialParameterization
alpha={(1.0,1.0,1.0)}
beta={(1.0,1.0,1.0)}

## Equations
p_c \sim \mathrm{Beta}(alpha_c,beta_c)
y_t \mid c_t,p \sim \mathrm{Bernoulli}(p_{c_t})
# Documentation of the predefined contextual adapter; never equation evaluation.

## Time
Dynamic
DiscreteTime
# One index per admitted observation; this is not native clock or timing fidelity.

## ActInfOntologyAnnotation
p=Parameter
y=Observation

## Footer
Executable unfitted research query for H06. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_hardware.csv; SHA-256: a3586a1e88ad47308047c5d14c6a1a69a3ea5625f4d44604ea75fcf383ea2426.
