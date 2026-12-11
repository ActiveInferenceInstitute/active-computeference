# HMM canonical probability and float64 projection contract

The analytic categorical HMM reports probability laws in the versioned
`hmm-centered-log-weights.v1` representation. This contract separates the
canonical law from its optional float64 probability projection. It does not
alter an admitted GNN parameter, replace a backend, fit a measurement model, or
establish native qualification.

For each vector on each posterior axis, the canonical weights satisfy

\[
  w_i\in(-\infty,0]\cup\{\bot\},\quad
  \max_{i:w_i\ne\bot}w_i=0,\qquad
  p_i=\begin{cases}
  0,&w_i=\bot,\\
  \exp(w_i)/\sum_{j:w_j\ne\bot}\exp(w_j),&w_i\ne\bot.
  \end{cases}
\]

Here the softmax is a mathematical real-valued law. Finite log weights are
float64 approximations checked against independent exact-rational/Decimal
references; they are not arbitrary-precision or exact logarithms. A canonical
`null` weight denotes structural zero (mathematical minus infinity). Every
supported finite weight defines strictly positive mass, even when exponentiating
it in float64 returns zero. The associated Boolean support mask must match
Boolean reachability through the admitted initial, transition and emission
supports. A completed vector always has at least one supported coordinate.

The weights are **max-centered log weights**, not normalized log probabilities.
For example, a dominant probability `1/(1+10^-600)` has a negative normalized
logarithm smaller in magnitude than float64 can represent. Its centered weight
can nevertheless be exactly zero in this gauge, while the other weight retains
finite log odds near `-600 log(10)`. Calling that dominant weight normalized
`log(p)` would misstate the representation.

The finite canonical weights are approximate binary64 log odds in a max-zero
gauge. Neither these approximations nor the float64 projections carry a global
correct-rounding guarantee for the original exact model law. In particular, a
small log approximation error can cross a halfway rounding boundary among the
smallest subnormals. The independent reference checks use explicit error bounds
for log odds and rare real probabilities, and projection-loss checks on fixtures
whose rounding classification is unambiguous. Tests include both a retained
minimum positive subnormal and a quarter-minimum positive probability whose
projection is null. They do not assert correctly rounded behavior at every tie.

The completed posterior has these fields:

| Field | Axes and meaning |
| --- | --- |
| `filtered` | `[observation_index, state]` float64 probability projection |
| `smoothed` | `[observation_index, state]` float64 probability projection |
| `next_state` | `[state]` prediction after one transition, or initial prior for empty input |
| `next_observation` | `[observation_category]` emission from `next_state` |
| `centered_log_weights` | The same four axes; finite nonpositive weights or structural-zero `null` |
| `probability_support` | The same four axes; strict Boolean support masks |
| `float64_projection` | Semantics tag, complete flag and exact underflow coordinate list |
| `log_evidence` | Finite float64 natural log of the ordered raw observation path factor weight |

A probability projection cell is numeric when available. Structural zero is
numeric `0.0`. Positive probability that rounds to zero is instead `null`, never
an invented zero, floor or clipped number. Its exact coordinate appears in
`float64_projection.underflow`, for example
`{"field":"next_observation","index":[0]}`. The semantics tag is
`float64-or-null-positive-underflow.v1`; `complete` is true exactly when that list
is empty. Existing ordinary projections retain their numeric values when the
vector has unit mass to float64 roundoff and agrees with canonical softmax. The
producer otherwise evaluates the normalized softmax projection directly from
the centered log weights. The resulting normalized mass determines whether a
supported subnormal projection is available. Consumers must inspect availability
and preserve `null` cells. A positive probability rounded to `1.0` retains its
relative law in the canonical weights.

Input admission tolerates small deviations from unit mass in each source row.
The response reports those bounds under `diagnostics.hmm_probability.row_sum_tolerance`.
The analytic response sets `normalization_stage` to `posterior_and_forecast_vectors`
and `log_evidence_semantics` to `log_of_raw_observation_path_factor_weight` in the
same diagnostic object. The HMM uses admitted factors verbatim for ordered log
evidence. Each reported forecast normalizes its own weighted mass. For empty
input, state prediction normalizes the initial weights and observation prediction
normalizes the initial weights combined with emission. With observations, the
state forecast uses the transition factors and the observation forecast also
uses the emission factors. The normalized outputs preserve relative weights and
Boolean support on each axis without renormalizing source rows.

Missing observations advance the existing HMM time index and transition without
an emission update. The first observation conditions the initial state before
any transition. Empty input predicts from the initial prior. Structural
impossible evidence keeps `status=impossible_evidence`, null log evidence and no
smoothed conditional posterior. Its successful prefix, if any, is separately
retained as `filtered_prefix`: a partial canonical receipt with only the
filtered axis and its projection metadata. No conditional law after impossible
evidence is invented. An all-zero completed vector, nonfinite canonical weight,
or log-weight range overflow remains an explicit refusal.

The exported `HMMCanonicalPosterior` schema constrains types, bounds and field
inventory. A completed response claiming `log_forward_backward_exact_v3` must
retain all four canonical fields: `representation`, `centered_log_weights`,
`probability_support` and `float64_projection`. Removing every marker cannot
downgrade that versioned response into the older numeric-only validation path.
Production admission also checks exact axes, source-model Boolean support,
max-zero gauge, softmax/projection consistency and every loss coordinate.
Older numeric response algorithms remain supported, but every filtered,
smoothed, next-state and next-observation vector must retain both its Boolean
support and unit mass. The finite normalization allowance is the existing input
convention (`rel_tol=1e-9`, `abs_tol=1e-10`); bounds on individual cells alone do
not establish a distribution. An inconsistent actual response remains retained
as an unsupported outcome rather than repaired or silently normalized.
These structural checks are not independent refitting or producer
authentication. Retained composition validation applies the same checks to
analytic HMM conditionals before recombining their evidence. Native backend
workers remain on their established numeric response contract; this analytic
representation does not grant them support or qualification. A native comparison
cannot silently compare a null probability as zero. Unavailable projected
metrics are explicitly unsupported, and canonical fields remain unassessed by
that numeric native-comparison route.

Float64-only downstream control requires a fully representable filtered belief
and explicitly refuses a null cell while retaining the inference result. The
canonical law remains available for consumers that implement its representation.
No native or active-control run is implied by the mathematical unit tests.

The portfolio witness independently enumerates bounded exact Fraction HMM path
weights from the actual admitted binary-float inputs. It checks centered log
ratios and real softmax with 1200-digit Decimal arithmetic, structural support,
normalization, nullable projection coordinates and finite log evidence. Tiny
probabilities use relative error without an absolute probability floor.
Extended pure tests cover long fixed-transition sequences with closed-form
log-odds, missing records, permutations, gauge offsets, real JSON transport,
structural impossibility and corrupted retained responses. Completion counts and
coverage are reported only from fresh governed runs bound to the tested source
cut. These checks validate the specified mathematical laws on their admitted
fixtures; they do not establish empirical adequacy or native execution.
