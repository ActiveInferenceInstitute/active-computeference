# Inference contracts

`infer(family, parameters, observations, backend="analytic", seed=0, **configuration)`
returns JSON-compatible results with requested/used backend identities, execution
status, algorithm, model/input hashes, posterior and diagnostics. Native runtimes
never fall back to the analytic implementation. Observations can also be supplied as
`{"observations": [...]}`. Mathematical unit tests may run without a VM; the project
operation registry, inference facade and standalone native workers admit native
execution only in the dedicated lab guest. An ordinary host call returns
`unavailable/native_guest_required` before loading an inference engine or starting
a worker process. Invalid model/configuration requests are still checked locally.

| Family | Parameters | Observations | Analytic outputs |
| --- | --- | --- | --- |
| `beta_bernoulli` | positive `alpha`, `beta` | 0, 1, or null | posterior alpha/beta, mean, variance, predictive probability, sequence log evidence |
| `gaussian_mean` | `prior_mean`, positive `prior_variance`, `observation_variance` | finite values or null | posterior mean/variance, predictive moments, normalized log evidence |
| `categorical_hmm` (`hmm`) | `initial`, `transition`, `emission` | zero-based category indices or null | filtered/smoothed state probabilities, next-step distributions, log evidence |
| `linear_gaussian_ssm` (`lgssm`) | `initial_mean`, positive `initial_variance`, `transition`, nonnegative `process_variance`, `observation`, positive `observation_variance` | scalar finite values or null | Kalman filtering and RTS smoothing moments, next-state moments, log evidence |

HMM matrices are **row stochastic**: `transition[previous,next]` and
`emission[state,observation]`. The initial state emits the first observation, then the
first transition occurs. Native GNN A/B/D inputs are explicitly transposed into this
convention. The same initial-time convention applies to the scalar LGSSM.

The analytic HMM algorithm `log_forward_backward_exact_v3` requires its complete
`hmm-centered-log-weights.v1` posterior: centered log weights, strict support
masks and explicit float64-projection availability accompany the ordinary
probability axes. Positive unrepresentable cells are null, not structural zero.
Dropping every canonical field cannot turn a v3 response into a legacy numeric
receipt. Older numeric algorithms retain their supported contract; every
probability vector must satisfy its model support and sum to one within the
existing finite normalization allowance. Malformed observed results are retained
as unsupported outcomes, without clipping or renormalization. See
[the full numerical contract](../../../docs/research/numerical-precision.md).

The NumPyro worker uses genuine NUTS for parameter and Gaussian-state posteriors,
reporting split R-hat, effective sample sizes, mean/variance Monte Carlo errors and
divergences. NUTS does not supply model evidence or batch filtering moments. Its
HMM implementation uses native Funsor variable elimination and conditioned log
densities. RxInfer uses fixed factor-graph templates and reports its own posteriors
and Bethe free energy. Native supported domains are explicit and bounded.

`comparison.compare_backends(family, parameters, data, backends=("analytic",
"rxinfer", "numpyro"), seed=0, config=None)` executes each requested engine and
retains every result. Configuration is keyed by backend, for example
`{"rxinfer": {"timeout": 900}, "numpyro": {"timeout": 600}}`. The analytic reference
must be included and duplicate backend identities are rejected. Exact quantities
use the scale-capped numerical allowance: at most `1e-9` absolute, capped for
nonzero references at the larger of `1e-9 * abs(reference)` and eight float64
ULPs. Exact comparisons include every declared posterior field in the table,
including predictive outputs. Sampling comparisons require the native diagnostic
gate and errors within five reported Monte Carlo standard errors plus that
allowance, separately for means and variances. Missing uncertainty remains an
unsupported metric. `execution_status`, `numerical_agreement` and
`qualification_status` remain separate, and source changes suppress qualification.
An analytic-only request records a reference without claiming agreement between
independent engines. Assessed scalar comparisons enumerate
`compared_posterior_fields` and the actual `unassessed_metrics` from both
posterior dictionaries; contextual results retain those inventories on each
assessed factor. Early admission failures have no numerical field inventory. NUTS
assesses parameter moments or LGSSM smoothed moments; predictive outputs,
evidence, shape parameters and LGSSM filtered moments remain explicitly
unassessed by this numerical comparison. Native precision/support admission is
a separate check and does not establish agreement for an unassessed magnitude.

`compare_models` (`diagnose`) computes posterior support for named hypotheses from
normalized analytic evidence and supplied model priors. Candidates must share an
observation space, units and observation regime. Relative support does not establish
that a candidate is adequate or that a physical fault was proved.
The result reports posterior entropy, ties, top-two log odds and groups with equal
likelihood for the supplied data. This equality does not establish global
identifiability. Candidates default to `hypothesis_kind: "specified"`; an explicit
`"unknown_fault"` candidate receives relative support within that candidate set.
Unrepresented faults remain unassessed and are never declared excluded.

`plan_discrete` (`plan_policies`) enumerates bounded open-loop policies. Its objective
is expected free energy, written both as observation KL risk plus conditional
observation entropy and as expected negative log preference minus information gain.
Preferences are observation probabilities; feasible actions are independently
restricted by `allowed_actions`. The planner never sends actions to a system.

Use `python -m active_computeference.inference` for one bounded stdin JSON request.
Native qualification runs in the lab checkout with
`python tests/test_inference_native_receipt.py`, which this public snapshot does
not include; it preserves source-bound JSON and JUnit receipts. Set
`ACTIVE_COMPUTEFERENCE_BACKEND_COVERAGE=1` under coverage to collect independent
worker coverage. Qualification is a numerical witness within
these contracts, not physical calibration or entire-stack qualification.
