# Execution and evidence architecture

Five planes follow the supplied specification: native semantics; parsed GNN representations; semantic adapters/composition; independent evidence/calibration; and VM execution/lifecycle control.

The native RV32I interpreter uses exact32-bit bitvectors, little-endian bounded memory, precise traps, and a single-hart scope. It does not infer multicore memory semantics. The event runtime preserves causal parents, transaction identities, clock uncertainty, ownership, queue capacity, explicit nondeterministic alternatives, and the chosen scheduler. Its simulated ordering is not empirical ordering.

The notation loader uses a privately namespaced upstream snapshot, checks nine substantive GNN sections, and validates native dimensions, connections, parameters, and bound metadata. It compiles supported families into frozen numerical conventions. HMM state transition matrices are row-stochastic [previous,next] and observation matrices [state,observation]; native GNN B[next,previous] and A[observation,state] are transposed explicitly. The initial observation is generated from the initial state before the first transition. Missing observations use JSON null. Scalar Gaussian parameters use variance; backend standard deviations are converted explicitly.

Inference results identify requested and executed backends, actual runtime versions, approximation, precision, seed, and input/model hashes. NumPyro sampling does not invent normalized model evidence. Hypothesis comparison is relative to the supplied models and observation regime, not automatic causal fault attribution.

Finite categorical planning minimizes expected negative log preference minus information gain, equivalently observation risk KL plus expected observation ambiguity. Action-indexed B matrices and positive normalized preferences come from the GNN document. Policy evaluation proposes actions; the planner itself does not actuate.

SQLite stores durable run transitions. Immutable JSON artifacts use unique temporaries and atomic no-replacement publication. A digest establishes custody, not truth or independent validation. Interrupted owners produce explicit incomplete state. Cancellation requests remain distinct from proven process cancellation.

Export/verification binds displayed result and cancellation JSON to immutable
artifact bytes, preserving JSON scalar types. Each selected cancellation receipt
must identify its original run; a valid receipt from another execution cannot
establish cancellation or cleanup. Legacy selected runs may omit a convenience
body, while their retained receipt still needs the correct execution identity.
Exports hydrate selected roots incrementally, enforce 32 MiB entry budgets before
JSON parsing and account for aggregate retained payload bytes. Source fingerprints
use bounded stable regular-file reads. These limits establish finite reader
behavior and custody checks, not measurement truth.


All empirical execution requires the dedicated VM marker and explicit guest intent. Host entry points transfer bounded JSON requests. The guest starts predefined processes with argument lists, time limits and typed capabilities. There is no arbitrary source evaluation, command registry, or silent host fallback.

Each layer's implementation, native conformance, calibration and composition are separate. Probe success establishes only its listed assertions. Qualification additionally requires source/profile binding and independent evidence for every prescribed obligation. Virtual/emulated target evidence does not establish physical device fidelity. Normative and empirical GNN models are retained independently; discrepancy review is an append-only research decision.


## Shared software boundaries

`operations.py` remains the public registry and client entry point. Strict
argument classes live in `operation_contracts.py`; model, evidence and native
handlers live in `operation_models.py`, `operation_evidence.py` and
`operation_native.py`. Legacy imports reference those same classes/functions.
Registry assembly, empirical classification and execution budgets retain one
implementation. Schema export inspects that registry without executing handlers.

`json_codec.py` owns the original canonical encoder/digest representation and
the strict UTF-8 decoder. Store reexports preserve the existing Python surface
and canonical artifact identities. Duplicate object keys, nonfinite constants,
floating overflow and a nonzero numeric token collapsing to zero are refused.
An exact zero mantissa remains zero; integers retain exact integer semantics.
Accepted historical bytes are not rewritten. Legacy bundle versions keep their
original verification scope.

`files.py` shares the finite descriptor reader across ordinary and project-root
reads. Project reads traverse held directory descriptors without following
selected links and bind the opened file to the observed path before reading.
Stable regular-file bytes, size and digest are separate from measurement truth.
Provenance verification validates control paths and budgets before inspecting
payloads and skips archive parsing when attachment integrity is unsuccessful.

Run finalization first freezes caller-owned result data. The frozen result
supplies status, CAS content and the durable result wrapper. Cancellation
confirmation requires the matching execution identity and both explicit
confirmation flags. Client bookkeeping errors retain an honest failed job when
the fallback transaction succeeds; an already committed terminal row is never
rewritten to conceal a later hydration failure. Storage failure remains an error.

The development validator binds tests/scripts/docs as well as execution inputs.
Its host selection, finite output and timeout are described in the
[host software checks](api/README.md#host-software-checks).
Scientific cohort admission, complete branch coverage and native execution have
separate gates.
