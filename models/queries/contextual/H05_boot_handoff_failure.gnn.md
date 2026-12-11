## GNNSection
LayerQuery_H05_PopulationV2

## GNNVersionAndFlags
GNN v1.1

## ModelName
H05: boot handoff failure rate query, explicit population v2

## ModelAnnotation
Executable v2 population refinement of ../H05_boot_handoff_failure.gnn.md (SHA-256 db1986c3d9d3e2fabf8007f53a8372e9cc693b05e7456fa7377ff925c705d7a4). The original query remains unchanged and unfitted; historical observations do not gain this new prespecification. Normative layer models remain separate.

One trial is one bounded EDK2-to-minimal-next-stage boot/handoff attempt with complete raw contract witnesses. A lossless 13-word tuple (832-bit unsigned integer) retains stale-key status, ExitBootServices status,fresh map retrieval status/version,kernel descriptor count/checksum,pre/post-handoff enabled CPU count,post-exit BootServices call count,map extent/stride,next-stage marker count,and actual QEMU exit status.

Expected count/checksum come from an independent parser of the exact refreshed handoff descriptor inventory, not the earlier exploratory map. Topology expects the configured CPU count; all other expected fields follow UEFI 7.4.6 and explicit marker/lifetime/exit contracts. Any exact tuple mismatch gives 1; complete equality gives 0. Missing raw fields stay missing, never successful 0. Linux handoff is a separate composition.

The native numerical fields are projected by an explicit predefined adapter; no equation text executes and no pass/conformance verdict supplies y. Per-context minima and unchanged thresholds are enforced separately. Independent Beta priors are a research assumption, not proof of workload independence. Native conformance, empirical calibration and composition obligations remain separate. Discrepancy adoption is an explicit review decision.

## StateSpaceBlock
alpha[1,type=float] # Uniform research prior shape, not fitted data.
beta[1,type=float] # Uniform research prior shape, not fitted data.
p[1,type=float] # Probability of the declared boot_handoff_failure event within one admitted context.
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
Executable unfitted research query for H05. No hardware, calibration, conformance or whole-layer qualification claim.
Source inventory: gnn_revision_hardware.csv; SHA-256: a3586a1e88ad47308047c5d14c6a1a69a3ea5625f4d44604ea75fcf383ea2426.
