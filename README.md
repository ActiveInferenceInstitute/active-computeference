# Active Computeference

Active Computeference provides executable Generalized Notation Notation (GNN)
models, validation and Bayesian inference for models of computing systems.

## Software and manuscript

- **Software 1.0.0** provides the executable models and Bayesian inference
  tools. Get the checksummed source snapshot, wheel or source distribution
  from [Zenodo](https://doi.org/10.5281/zenodo.25071355).
- **Manuscript 1.0.1** combines the paper and model atlas in one PDF.
  [Read the PDF](manuscript/active-computeference.pdf) · [Cite this edition](https://doi.org/10.5281/zenodo.25090719) · [Edition details and licensing](manuscript/README.md)

The Zenodo archive preserves the exact 1.0.0 software release bytes. The
GitHub snapshot adds manuscript files and adapts documentation links.

## Install and validate

Install from a released wheel after verifying its SHA-256. Use the installed
CLI from outside the source tree.

```sh
python -m pip install ./active_computeference-1.0.0-py3-none-any.whl
computeference --version
computeference --help
```

From the source snapshot, validate a bundled model with the CLI. Use the
Python inference interface for pure analytic computation.

```sh
computeference validate models/examples/hmm.gnn.md
```

```python
from active_computeference.inference import infer

result = infer("beta_bernoulli", {"alpha": 2, "beta": 3}, [1, 0, 1])
print(result["posterior"]["mean"])
```

The curated package includes models, schemas and receipts for the bundled GNN
parser. Native lab operations and full retained-source verification require the
separately governed lab and original inputs.

[Release notes](docs/release-notes-1.0.0.md) · [Attribution](NOTICE.md) ·
[Citation](CITATION.cff)
