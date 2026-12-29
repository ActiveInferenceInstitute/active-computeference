# InstituteOS integration — active-computeference

## Identity

| Field | Value |
| --- | --- |
| Repository | `ActiveInferenceInstitute/active-computeference` |
| Affiliation | `institute` |
| Category | `research-software` |
| Status | `active` |
| Maturity | `released` |
| Steward | Active Inference Institute |
| Default branch | `main` |
| Current release | 2026.12.16 |
| License | `MIT (first-party software); CC BY 4.0 (documentation and manuscript)` |
| Citation | Friedman, D. A. Active Computeference - Bayesian Generative Models of the Computer Stack (Software 1.0.0). |

## Federation

| Setting | Value |
| --- | --- |
| Dashboard mode | `repos` |
| Analytics | `true` |
| Dashboard | `true` |
| Sync policy | `pull` |
| Registries | — |
| Tags | gnn, active-inference, bayesian-inference, computer-stack, executable-models, python |

## Ecosystem relations

| Repository | Relation | Note |
| --- | --- | --- |
| `ActiveInferenceInstitute/InstituteOS` | `referenced-by` | Federated via the InstituteOS .aii manifest. |
| `ActiveInferenceInstitute/Generalized_Notation_Notation` | `depends-on` | Vendors the GNN v6.0.0 runtime; provenance/upstream_gnn_v6.json records the commit. |

## Key artifacts

| Path | Kind | Description |
| --- | --- | --- |
| `README.md` | `doc` | Repository overview and release pointers. |
| `CITATION.cff` | `citation` | Citation metadata for the software release. |
| `LICENSE.md` | `doc` | Material-scoped licensing summary. |
| `LICENSE-MIT` | `doc` | MIT license for first-party software and executable models. |
| `LICENSE-CC-BY-4.0` | `doc` | CC BY 4.0 license for documentation and manuscript text. |
| `NOTICE.md` | `doc` | Attribution and retained third-party sources. |
| `pyproject.toml` | `code` | Python package configuration (distribution active-computeference). |
| `src/active_computeference` | `code` | Executable models, inference tooling and vendored GNN runtime. |
| `schemas` | `data` | Typed schema inputs for the executable contract. |
| `models` | `data` | Model definitions used by the executable examples. |
| `backends` | `doc` | Native backend guidance only. The RxInfer project and worker are omitted. |
| `docs` | `doc` | Documentation tree, including release notes and tutorials. |
| `manuscript` | `publication` | Manuscript PDF, release record and rendering notices. |
| `provenance` | `data` | Upstream GNN provenance and license template. |

## Portable tasks

No portable tasks are declared.

## Validation

```bash
python -m aii_platform.aii_sidecar.validate <repo> --completeness
python -m aii_platform.aii_sidecar docs <repo> --overwrite
python -m aii_platform.aii_sidecar.run <repo> --list
```

The sidecar is valid when `validate` prints `OK` and reports no missing artifact,
manifest, link, or declared-doc path. Completeness is a curation target, not a
runtime requirement.

## Data boundary

This sidecar carries metadata only. It does not grant execution permission, does not
replace the repository's own documentation, and must not be used to move private
content into a public repository. Task execution is limited to trusted checkouts.
