"""Resolve source and installed package resources without assuming a working directory."""

import os
from pathlib import Path


def project_root() -> Path:
    explicit = os.environ.get("ACTIVE_COMPUTEFERENCE_ROOT")
    if explicit:
        return Path(explicit).resolve()
    source = Path(__file__).resolve().parents[2]
    if (source / "pyproject.toml").is_file():
        return source
    return Path(__file__).resolve().parent / "resources"


def state_root() -> Path:
    return Path(os.environ.get("ACTIVE_COMPUTEFERENCE_STATE", str(Path.cwd() / ".local"))).resolve()
