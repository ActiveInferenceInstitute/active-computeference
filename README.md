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

**This checkout builds software 2026.12.16**
([calendar tag `v2026.12.16`](.github/calendar-release.json)). It includes
changes since the archived 1.0.0 release, including the wheel resource lookup
fix described below. The [package and CLI version](src/active_computeference/__init__.py)
is independent of the [OpenAPI version](src/active_computeference/api.py)
(`1.0.0`) and the [published software and manuscript records](manuscript/release.json).
Use the Zenodo software archive to reproduce the 1.0.0 release bytes.

## Install and validate

Use Python 3.13 or later. To work from **this checkout**, run the following
from its root with `uv` on your path.

```sh
uv sync --locked
uv run --locked computeference --version
```

To use the **archived 1.0.0 wheel**, check it against the
[published SHA-256 checksums](https://zenodo.org/records/25071355/files/SHA256SUMS?download=1) before installing.
Use the installed CLI from outside the source tree.

```sh
python -m pip install ./active_computeference-1.0.0-py3-none-any.whl
computeference --version
computeference --help
```

To validate a bundled model from this checkout, choose a directory for this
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
uv run --locked computeference validate models/examples/hmm.gnn.md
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
