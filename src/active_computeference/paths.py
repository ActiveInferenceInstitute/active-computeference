"""Resolve source and installed package resources without assuming a working directory."""

import os
from pathlib import Path


def project_root() -> Path:
    explicit = os.environ.get("ACTIVE_COMPUTEFERENCE_ROOT")
    if explicit:
        return Path(explicit).resolve()
    package = Path(__file__).resolve().parent
    resources = package / "resources"
    # A wheel may live in another project's vendor/ or even src/ directory.
    # Its own bundle takes precedence over any surrounding project metadata.
    if resources.is_dir():
        return resources
    source = package.parent.parent
    if package == source / "src" / "active_computeference" and (source / "pyproject.toml").is_file():
        return source
    return resources


def state_root() -> Path:
    return Path(os.environ.get("ACTIVE_COMPUTEFERENCE_STATE", str(Path.cwd() / ".local"))).resolve()
