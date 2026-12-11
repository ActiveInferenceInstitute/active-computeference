"""Explicit versioned active query selection; historical GNN documents are retained."""

import json
from pathlib import PurePosixPath

from ..files import read_regular
from ..notation import load_model
from ..paths import project_root


def empirical_model_ref(profile: str, *, root=None) -> str:
    root = root or project_root()

    def unique(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("duplicate active empirical query selection")
            value[key] = item
        return value

    selected = json.loads(
        read_regular(root / "profiles/empirical_queries.json", 65536), object_pairs_hook=unique
    )
    expected = {f"H{i:02}" for i in range(1, 15)} | {f"S{i:02}" for i in range(1, 17)}
    if not isinstance(selected, dict) or set(selected) != expected or profile not in expected:
        raise ValueError("active query index must explicitly select every one of the thirty profiles")
    for identity, name in selected.items():
        if not isinstance(name, str):
            raise ValueError("active query paths must be explicit relative GNN filenames")
        path = PurePosixPath(name)
        if (
            path.is_absolute()
            or ".." in path.parts
            or path.parts[:2] != ("models", "queries")
            or not name.endswith(".gnn.md")
        ):
            raise ValueError("active query must be a project-relative empirical GNN document")
        if not path.name.startswith(identity + "_"):
            raise ValueError("active empirical query filename must identify its selected profile")
    return selected[profile]


def load_empirical_model(profile: str, *, root=None) -> dict:
    root = root or project_root()
    model = load_model(root / empirical_model_ref(profile, root=root))
    if model["metadata"].get("role") != "empirical" or model["metadata"].get("layer_id") != profile:
        raise ValueError("active query must retain its empirical role and exact selected profile")
    return model
