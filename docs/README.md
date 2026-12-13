# Active Computeference documentation

## Get started

- [Install and validate](../README.md#install-and-validate) to install the
  released software and check a bundled model.
- [First-model tutorial](tutorials/first-model.md) to inspect a model, work
  through analytic inference on the host, and identify what needs the lab.
- [Model catalog](../models/README.md) to find executable models and their
  source bindings.

## Interfaces and execution

- [Python, CLI and loopback HTTP](api/README.md) for examples, request contracts,
  run inspection and execution limits. The [operation inventory](api/operations.json)
  records the registered schemas, empirical flags and time budgets.
- [Architecture](architecture.md) explains the execution and evidence planes.
- [Compatibility](compatibility.md) records supported interfaces, verification
  targets and how to preserve existing inputs and evidence.

## Research methods

- [Executable models and composition](research/generative-models.md) explains
  the catalog, shared-regime model and model explorer.
- [GNN joint frontend](research/gnn-joints.md) shows how to compile and validate
  a bundled joint model.
- [Model and connection validation](research/model-validation.md) describes the
  source, mathematical and evidence checks.
- [HMM numerical precision](research/numerical-precision.md) defines the
  canonical posterior and float64 projection.

## Releases and evidence

- [Software 1.0.0 release notes](release-notes-1.0.0.md), [manuscript 1.0.2 and
  model atlas](../manuscript/README.md), and [citations](../README.md#citation)
  identify the published artifacts.
- [Manuscript 1.0.2 release verification](release-verification-1.0.2.md) records the audited commit and PDF checksum.
- [Verification scope](compatibility.md#verification-and-release-identity)
  explains the release checks. The public source supports model and schema
  validation and pure analytic inference. Empirical execution needs an
  admitted dedicated lab, and full retained-source verification needs the
  original inputs and development checkout.

## Which computer stack claims can be replayed locally?

Use the [model atlas and release record](../manuscript/README.md) to identify the
edition and the stack layer being discussed. Read the
[rendering notice](../manuscript/RENDERING-NOTICE.md) before rebuilding. Match the PDF
digest separately from the evidence for the corresponding machine or software
experiment.
