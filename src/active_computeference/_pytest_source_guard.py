"""Pytest plugin proving each test process imported the selected source checkout.

The host software validator loads this plugin explicitly (plugin autoload is
disabled). Under pytest-xdist every worker is a separate interpreter, so the
parent bootstrap's import proof does not cover it; this hook runs in the
controller and in each worker and records the package file it actually
imported. A mismatch refuses before collection.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

SELECTED_SOURCE = "ACTIVE_COMPUTEFERENCE_SELECTED_SOURCE"
PROOF_DIRECTORY = "ACTIVE_COMPUTEFERENCE_WORKER_PROOF"


def import_proof(selected: Path, worker: str) -> dict:
    import active_computeference

    imported = Path(active_computeference.__file__).resolve().parent
    return {
        "worker": worker,
        "pid": os.getpid(),
        "imported": str(imported),
        "selected": imported == selected.resolve() / "active_computeference",
    }


def pytest_configure(config):
    selected = os.environ.get(SELECTED_SOURCE)
    if not selected:
        return
    worker = os.environ.get("PYTEST_XDIST_WORKER", "controller")
    if not worker.replace("gw", "", 1).isdigit() and worker != "controller":
        raise RuntimeError("unrecognized pytest worker identity")
    proof = import_proof(Path(selected), worker)
    directory = os.environ.get(PROOF_DIRECTORY)
    if directory:
        with (Path(directory) / (worker + ".json")).open("x") as stream:
            stream.write(json.dumps(proof, sort_keys=True) + "\n")
    if not proof["selected"]:
        raise RuntimeError("pytest worker did not import the selected source checkout")
