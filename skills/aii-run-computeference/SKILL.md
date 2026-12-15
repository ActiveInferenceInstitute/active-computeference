---
name: aii-run-computeference
description: "Install the public Active Computeference release, validate its bundled GNN models, or run its pure analytic Bayesian examples on offline inputs."
---


# Run public Active Computeference examples

Use the new public Active Computeference reference for local model validation and analytic Bayesian computation. The software release described by these instructions is `1.0.0`, and the separately citable manuscript edition is `1.0.2`. Select the software DOI for executable artifact identity and the manuscript DOI for the scientific text. [Public software](https://doi.org/10.5281/zenodo.25071355) · [Manuscript and model atlas](https://doi.org/10.5281/zenodo.25091625)

## Procedure

1. Establish whether the task needs released software or manuscript bytes. Match the edition and verified digest.
2. For software, validate a documented model in isolation, then compare the pure-Python posterior to a closed-form reference. Record runtime, source and output separately for each run.
3. The catalogue evidence record `computeference-public-quickstart` covers the source checkout. The released-wheel procedure has its own inputs and verdict.

## Scope the evidence

The packaged parser, pure posterior, and reference software report only the checked artifact and synthetic inputs. Hardware calibration, native lab receipts, and claims about an observed system require separately governed evidence. If the request needs that unavailable evidence, report which part was outside the public release's verification scope and link the public manuscript. [Compatibility](https://github.com/ActiveInferenceInstitute/active-computeference/blob/9d9b017c8b035f0936f1922228960639e1ae249a/docs/compatibility.md)

## Check the analytic result and action status

The retained host-only source run returned `Beta(4,4)`, a mean of `0.5`, and proposed action `1` with execution explicitly false. Compare the posterior parameters to the closed-form update before interpreting the mean. Distinct beta distributions can have mean `0.5` and different uncertainty.

Record the software edition, source checkout or wheel identity, observed validation, posterior parameters and proposal/execution fields separately. Choose the released-wheel reference for a question about installed distribution behavior. The source-run result stays scoped to its own fixture and runtime.

## First check

For the analytic posterior example, record the prior, success and failure counts, and returned Beta parameters. Distinguish the observed parameters from the proposed action and execution flag. For a nearby hand check, Beta(2,2) also has mean 0.5, but it cannot match the Beta(4,4) posterior parameters. Keep a wheel validation separate from the retained source checkout result.

## Choose a reference

- [Install and validate with the released wheel](references/released-wheel.md). Verify distribution identity and run the maintained model fixture.
- [Compute an analytic posterior](references/analytic-posterior.md). Check the Beta–Bernoulli API result with a hand calculation.

## Inputs

- Python 3.13 or later
- Checksum-verified public software distribution
- Bundled model or synthetic analytic input

## Expected outputs

- Model validation status and software identity
- Computed analytic posterior and scope

## Sources

- <https://github.com/ActiveInferenceInstitute/active-computeference/blob/9d9b017c8b035f0936f1922228960639e1ae249a/README.md>
- <https://github.com/ActiveInferenceInstitute/active-computeference/blob/9d9b017c8b035f0936f1922228960639e1ae249a/docs/tutorials/first-model.md>
- <https://github.com/ActiveInferenceInstitute/active-computeference/blob/9d9b017c8b035f0936f1922228960639e1ae249a/docs/compatibility.md>
- <https://doi.org/10.5281/zenodo.25071355>
- <https://doi.org/10.5281/zenodo.25091625>
