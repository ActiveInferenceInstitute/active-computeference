# Active Computeference

Active Computeference provides executable Generalized Notation Notation (GNN)
models, validation and Bayesian inference across the computer stack, from
hardware and operating systems to runtimes, networks and distributed services.

## Software and manuscript

- **Software 1.0.0** provides the executable models and Bayesian inference
  tools. Get the checksummed source snapshot, wheel or source distribution
  from [Zenodo](https://doi.org/10.5281/zenodo.25071355).
- **Manuscript 1.0.2** combines the paper and model atlas in one PDF.
  [GitHub release](https://github.com/ActiveInferenceInstitute/active-computeference/releases/tag/manuscript-v1.0.2) ·
  [Zenodo record and citation](https://doi.org/10.5281/zenodo.25091625) ·
  [Read the PDF in this repository](manuscript/active-computeference.pdf) ·
  [Edition details and licensing](manuscript/README.md) ·
  [Release verification](docs/release-verification-1.0.2.md)

The Zenodo archive preserves the exact 1.0.0 software release bytes. The
GitHub snapshot adds manuscript files and adapts documentation links.

## Install and validate

Use Python 3.13 or later. Check the released wheel against the
[published SHA-256 checksums](https://zenodo.org/records/25071355/files/SHA256SUMS?download=1) before installing.
Use the installed CLI from outside the source tree.

```sh
python -m pip install ./active_computeference-1.0.0-py3-none-any.whl
computeference --version
computeference --help
```

From the checkout root, validate a bundled model. Choose a directory for this
experiment before starting. Use the same directory for later inspections of its
runs. The shell example selects a separate directory under your home directory.

```sh
export ACTIVE_COMPUTEFERENCE_STATE="$HOME/.local/share/computeference/hmm-example"
```

Without this setting, the CLI writes a run database and JSON artifacts under
`.local/` in the current working directory. Git ignores those files at the
checkout root. Back them up together if you need to retain run evidence.
`ACTIVE_COMPUTEFERENCE_ROOT` selects project resources independently of that
storage location. For pure analytic computation use the Python interface.

```sh
computeference validate models/examples/hmm.gnn.md
```

```python
from active_computeference.inference import infer

result = infer("beta_bernoulli", {"alpha": 2, "beta": 3}, [1, 0, 1])
print(result["posterior"]["mean"])
```

**Embedding a wheel built from this checkout.** When a relative `models/`
path is missing from the working directory, Computeference uses its bundled
resources even if the embedding application has a `pyproject.toml`. To select
a separate resource tree, set `ACTIVE_COMPUTEFERENCE_ROOT` to the directory
containing `models/` and `profiles/`. This fix applies to new builds from this
checkout. The archived 1.0.0 wheel is unchanged.

The curated package includes models, schemas and receipts for the bundled GNN
parser. Native lab operations and full retained-source verification require the
separately governed lab and original inputs.

## Documentation

[Documentation index](docs/README.md)

- [First-model tutorial](docs/tutorials/first-model.md) · [Model catalog](models/README.md)
- [Python, CLI and HTTP API](docs/api/README.md) · [Architecture](docs/architecture.md) · [Compatibility](docs/compatibility.md)
- [Software 1.0.0 release notes](docs/release-notes-1.0.0.md) · [Citation metadata](CITATION.cff) · [Attribution](NOTICE.md)

## Citation

### Manuscript 1.0.2

[Zenodo DOI 10.5281/zenodo.25091625](https://doi.org/10.5281/zenodo.25091625)

```bibtex
@misc{friedman_2026_25091625,
  author    = {Friedman, Daniel Ari},
  title     = {{Active Computeference: Bayesian Generative Models of the Computer Stack}},
  month     = dec,
  year      = 2026,
  publisher = {Zenodo},
  version   = {1.0.2},
  doi       = {10.5281/zenodo.25091625},
  url       = {https://doi.org/10.5281/zenodo.25091625}
}
```

### Software 1.0.0

[Zenodo DOI 10.5281/zenodo.25071355](https://doi.org/10.5281/zenodo.25071355)

```bibtex
@software{friedman_2026_25071355,
  author    = {Friedman, Daniel Ari},
  title     = {{Active Computeference: Bayesian Generative Models of the Computer Stack (Software)}},
  month     = dec,
  year      = 2026,
  publisher = {Zenodo},
  version   = {1.0.0},
  doi       = {10.5281/zenodo.25071355},
  url       = {https://doi.org/10.5281/zenodo.25071355}
}
```

## Active Inference Skills

See the [repository skill bundle](skills/README.md) for portable procedures, their source revisions, and installation instructions.
