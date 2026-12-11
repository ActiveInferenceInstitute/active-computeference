"""Build and verify the live selected generative-model catalog without fitting.

The source registries and admitted GNN bytes are authoritative. Historical
manuscript exports are never read, and declared scope is never a native result.
"""

from __future__ import annotations

import hashlib
import re
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Final, TypedDict

from pydantic import JsonValue

from ..campaigns.query_models import empirical_model_ref, load_empirical_model
from ..files import read_project_regular, read_regular
from ..json_codec import canonical, loads
from ..notation import load_model, sidecar_for
from ..paths import project_root
from .catalog_graph import FAMILY_DEFINITIONS, PLANNING_DEFINITION, build_graph

PROFILE_IDS: Final = tuple([f"H{i:02}" for i in range(1, 15)] + [f"S{i:02}" for i in range(1, 17)])
CAMPAIGNS: Final = {"storage", "request", "dma", "boot", "retry"}
MAX_SOURCE_BYTES: Final = 16 * 1024 * 1024
MAX_SOURCE_FILES: Final = 256
MAX_FILE_BYTES: Final = 2 * 1024 * 1024
SCHEMA: Final = "active-computeference.model-catalog.v1"


class ModelCatalog(TypedDict):
    schema_version: str
    source_bindings: dict[str, dict]
    implementation_sources: dict[str, dict]
    profiles: list[dict]
    models: list[dict]
    compositions: dict[str, list[str]]
    family_definitions: dict[str, dict]
    planning_definition: dict
    graph: dict[str, JsonValue]
    counts: dict[str, int]
    assertions: dict[str, bool]
    catalog_sha256: str


@dataclass(frozen=True, slots=True)
class CatalogError(ValueError):
    """A named source or semantic catalog contract could not be admitted."""

    code: str
    detail: str

    def __str__(self) -> str:
        return self.code + ": " + self.detail


def _require(condition: bool, code: str, detail: str) -> None:
    if not condition:
        raise CatalogError(code, detail)


@dataclass(slots=True)
class _Snapshot:
    """Mutable bounded accumulator; each admitted file is copied only once."""

    root: Path
    temporary: Path
    payloads: dict[str, bytes] = field(default_factory=dict)
    total: int = 0
    compiled: dict[str, dict] = field(default_factory=dict)

    def read(self, name: str, maximum: int = MAX_FILE_BYTES) -> bytes:
        """Capture a descriptor-safe exact source file under the aggregate budget."""
        if name not in self.payloads:
            _require(len(self.payloads) < MAX_SOURCE_FILES, "source_budget", "too many catalog source files")
            payload = read_project_regular(self.root, name, min(maximum, MAX_SOURCE_BYTES - self.total))
            self.total += len(payload)
            self.payloads[name] = payload
            destination = self.temporary / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(payload)
        return self.payloads[name]

    def document(self, name: str) -> dict:
        """Read one strict JSON registry object from exact captured bytes."""
        value = loads(self.read(name, 2 * 1024 * 1024))
        _require(isinstance(value, dict), "registry_shape", name + " must be a JSON object")
        return value

    def model(self, name: str, *, empirical: str | None = None) -> dict:
        """Compile copied bytes through the existing selector and GNN loader."""
        relative = PurePosixPath(name)
        _require(not relative.is_absolute() and relative.parts[:1] == ("models",)
                 and ".." not in relative.parts and "\\" not in name and name.endswith(".gnn.md"),
                 "model_path", "model must be a contained project-relative GNN filename")
        self.read(name)
        self.read(str(sidecar_for(relative)), 256 * 1024)
        if name not in self.compiled:
            self.compiled[name] = load_empirical_model(empirical, root=self.temporary) if empirical else load_model(self.temporary / name)
        return self.compiled[name]

    def bindings(self) -> dict[str, dict]:
        """Check that every source still has the captured bytes before publication."""
        bindings = {}
        for name, payload in sorted(self.payloads.items()):
            _require(read_project_regular(self.root, name, len(payload)) == payload,
                     "source_changed", "catalog source changed while being admitted: " + name)
            bindings[name] = {"path": name, "sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload)}
        return bindings


def _capabilities(document: dict) -> dict[str, list[str]]:
    _require(document.get("schema_version") == "1.0.0" and isinstance(document.get("profiles"), dict)
             and isinstance(document.get("compositions"), dict)
             and set(document["profiles"]) == set(PROFILE_IDS) and set(document["compositions"]) == CAMPAIGNS,
             "selected_scope", "all thirty profiles and five composition campaigns are required")
    for section in ("profiles", "compositions"):
        for identity, values in document[section].items():
            _require(isinstance(values, list) and 1 <= len(values) <= 64
                     and all(isinstance(value, str) and re.fullmatch(re.escape(identity) + r":[a-z0-9][a-z0-9-]{0,127}", value) for value in values),
                     "selected_scope", "capabilities need bounded namespaced string identities")
            _require(len(set(values)) == len(values), "selected_scope", "duplicate selected capability")
    return document["profiles"]


def _model_row(snapshot: _Snapshot, profile: dict, legacy: dict, capabilities: list[str]) -> dict:
    identity = profile["profile_id"]
    selected = empirical_model_ref(identity, root=snapshot.temporary)
    model = snapshot.model(selected, empirical=identity)
    metadata, family = model["metadata"], model["family"]
    _require(family in {"beta_bernoulli", "contextual_beta_bernoulli"} and model["executable"] is True,
             "selected_family", "selected campaign query must be an executable declared binary-rate model")
    _require(profile.get("model_ref") == "models/" + legacy["model"] and profile.get("inference_query") == legacy,
             "legacy_binding", "profile legacy query must match its retained model index entry")
    old = snapshot.model(profile["model_ref"])
    _require(old["metadata"].get("layer_id") == identity and old["metadata"].get("role") == "empirical",
             "legacy_binding", "legacy source must retain its exact empirical profile")
    projection_path = "models/layers/" + identity + ".gnn.md"
    projection = snapshot.model(projection_path)
    _require(projection["family"] == "semantic_projection" and projection["executable"] is False
             and projection["metadata"].get("role") == "normative" and projection["metadata"].get("layer_id") == identity,
             "normative_binding", "separate exact non-executable normative projection required")
    _require(metadata.get("native_contract") == profile["native_contract"] == projection["metadata"].get("native_contract"),
             "native_contract", "selected and normative documents must retain the declared native contract")
    observable = legacy["observable"]
    _require(isinstance(observable, str) and observable in metadata.get("tags", []),
             "observable_binding", "selected model must explicitly identify its indexed observable")
    calibration = metadata.get("calibration")
    fields = ("trial", "event_one", "event_zero", "required_context", "retained_observable", "discarded_native_state")
    _require(isinstance(calibration, dict) and all(isinstance(calibration.get(key), str) and calibration[key].strip() for key in fields),
             "observation_contract", "selected query requires a substantive native trial and observation mapping")
    _require(calibration["event_one"] != calibration["event_zero"], "observation_contract", "binary events must remain distinct")
    interface = metadata.get("interface", {})
    _require(isinstance(interface, dict), "context_axis", "query interface must be a mapping")
    contexts = interface.get("contexts", [])
    _require(isinstance(contexts, list) and (bool(contexts) if family == "contextual_beta_bernoulli" else not contexts),
             "context_axis", "scalar sources cannot acquire an invented context axis")
    parameters = model["parameters"]
    priors = ([{"context_id": context, "alpha": parameters["alpha"][index], "beta": parameters["beta"][index]}
               for index, context in enumerate(contexts)] if contexts else
              [{"context_id": None, "alpha": parameters["alpha"], "beta": parameters["beta"]}])
    adapter = metadata.get("adapter", {})
    _require(isinstance(adapter, dict), "legacy_binding", "query adapter must be a mapping")
    relationship = adapter.get("comparison_relationship", {})
    _require(isinstance(relationship, dict), "legacy_binding", "query comparison relationship must be a mapping")
    if relationship.get("original_gnn"):
        original = (snapshot.temporary / selected).parent / relationship["original_gnn"]
        _require(original.resolve() == (snapshot.temporary / profile["model_ref"]).resolve()
                 and relationship.get("original_sha256") == hashlib.sha256(snapshot.read(profile["model_ref"])).hexdigest(),
                 "legacy_binding", "declared refinement must bind its exact retained original")
    def binding(name):
        payload = snapshot.read(name)
        return {"path": name, "sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload)}
    return {
        "profile_id": identity, "category": "hardware" if identity.startswith("H") else "software",
        "name": profile["name"], "family": family, "context_ids": contexts,
        "parameter_count": len(priors), "priors": priors,
        "query": binding(selected), "sidecar": binding(str(sidecar_for(selected))),
        "normative_projection": {"query": binding(projection_path), "sidecar": binding(str(sidecar_for(projection_path))),
                                 "family": projection["family"], "executable": False},
        "legacy_query": {"query": binding(profile["model_ref"]), "sidecar": binding(str(sidecar_for(profile["model_ref"])))},
        "observation": {"observable_id": observable, "units": calibration.get("units"), **{key: calibration[key] for key in fields}},
        "native_contract": profile["native_contract"], "capabilities": capabilities,
        "law": FAMILY_DEFINITIONS[family], "variables": model["variables"],
        "equations": model["equations"], "connections": model["connections"],
        "semantic_sha256": model["semantic_sha256"],
    }


def catalog_digest(catalog: dict) -> str:
    """Return transfer integrity of exact finite JSON, excluding its digest field."""
    return hashlib.sha256(canonical({key: value for key, value in catalog.items() if key != "catalog_sha256"})).hexdigest()


def build_model_catalog(root: Path | str | None = None) -> ModelCatalog:
    """Admit all current selected sources and construct a deterministic catalog.

    Temporary copied sources isolate compiler reads from project symlink races.
    This performs parsing and mathematical contract admission, never inference.
    """
    root = Path(root) if root is not None else project_root()
    with tempfile.TemporaryDirectory(prefix="computeference-catalog-") as directory:
        snapshot = _Snapshot(root.resolve(), Path(directory))
        registry = snapshot.document("profiles/layers.json")
        selection = snapshot.document("profiles/empirical_queries.json")
        scope = snapshot.document("profiles/selected_capabilities.json")
        index = snapshot.document("models/index.json")
        rows = registry.get("profiles")
        _require(registry.get("schema_version") == "1.0" and isinstance(rows, list) and len(rows) == 30
                 and all(isinstance(row, dict) and isinstance(row.get("profile_id"), str) for row in rows),
                 "profile_registry", "a bounded thirty-profile registry is required")
        profiles = {row["profile_id"]: row for row in rows}
        _require(set(profiles) == set(PROFILE_IDS) and len(profiles) == len(rows) and set(selection) == set(PROFILE_IDS),
                 "profile_registry", "profile IDs must be exact, unique and complete")
        _require(all(all(isinstance(row.get(key), str) and row[key].strip() for key in ("name", "native_contract", "model_ref"))
                     and row.get("required") is True and isinstance(row.get("inference_query"), dict) for row in rows),
                 "profile_registry", "each selected profile needs its declared name, native contract, required flag and legacy query")
        layers = index.get("layers")
        _require(index.get("schema_version") == "1.0" and isinstance(layers, list) and len(layers) == 30
                 and all(isinstance(row, dict) and isinstance(row.get("layer_id"), str) for row in layers),
                 "normative_binding", "thirty retained normative index entries are required")
        projections = {row["layer_id"]: row for row in layers}
        _require(set(projections) == set(PROFILE_IDS) and len(projections) == len(layers)
                 and all(row.get("model") == "layers/" + identity + ".gnn.md"
                         and row.get("sidecar") == "layers/" + identity + ".stack.yaml"
                         and row.get("executable") is False for identity, row in projections.items()),
                 "normative_binding", "normative index must retain its exact non-executable profile paths")
        queries = index.get("queries")
        _require(isinstance(queries, list) and len(queries) == 30 and all(isinstance(row, dict) and all(isinstance(row.get(key), str) and row[key] for key in ("layer_id", "model", "sidecar", "observable")) for row in queries),
                 "legacy_binding", "thirty retained legacy query index entries are required")
        _require(all(row["sidecar"] == str(sidecar_for(row["model"])) and row.get("executable") is True for row in queries),
                 "legacy_binding", "legacy query paths must retain their adjacent executable sidecars")
        legacy = {row["layer_id"]: row for row in queries}
        _require(set(legacy) == set(PROFILE_IDS) and len(legacy) == len(queries), "legacy_binding", "legacy query IDs differ")
        capabilities = _capabilities(scope)
        models = [_model_row(snapshot, profiles[identity], legacy[identity], capabilities[identity]) for identity in PROFILE_IDS]
        bindings = snapshot.bindings()
    implementation = {}
    for relative, source in (("generative/catalog.py", Path(__file__)),
                             ("generative/catalog_graph.py", Path(__file__).with_name("catalog_graph.py")),
                             ("notation/loader.py", Path(load_model.__code__.co_filename)),
                             ("campaigns/query_models.py", Path(empirical_model_ref.__code__.co_filename))):
        payload = read_regular(source, MAX_FILE_BYTES)
        name = "src/active_computeference/" + relative
        implementation[name] = {"path": name, "sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload)}
    counts = Counter(row["family"] for row in models)
    result = {"schema_version": SCHEMA, "source_bindings": bindings, "implementation_sources": implementation,
              "profiles": [profiles[identity] for identity in PROFILE_IDS], "models": models,
              "compositions": scope["compositions"], "family_definitions": FAMILY_DEFINITIONS,
              "planning_definition": PLANNING_DEFINITION, "graph": build_graph(models, scope["compositions"]),
              "counts": {"profiles": len(models), "scalar": counts["beta_bernoulli"],
                         "contextual": counts["contextual_beta_bernoulli"], "rate_parameters": sum(row["parameter_count"] for row in models),
                         "capabilities": sum(map(len, capabilities.values())),
                         "composition_obligations": sum(map(len, scope["compositions"].values()))},
              "assertions": {"inference_executed": False, "native_executed": False, "global_joint_stack_model": False,
                             "semantic_layers_executable": False, "profile_qualification_inferred": False}}
    result["catalog_sha256"] = catalog_digest(result)
    return loads(canonical(result))


def validate_catalog(catalog: dict, root: Path | str | None = None) -> dict:
    """Reject every altered semantic attribute/edge against live admitted sources.

    Rehashing an altered catalog does not grant source authority. This contract
    intentionally describes the current source; historical editions retain their
    separate immutable verifier and are never silently reclassified as current.
    """
    _require(isinstance(catalog, dict), "catalog_shape", "catalog must be a JSON object")
    _require(catalog.get("catalog_sha256") == catalog_digest(catalog), "catalog_digest", "catalog transfer digest differs")
    expected = build_model_catalog(root)
    _require(canonical(catalog) == canonical(expected), "catalog_semantics", "catalog differs from actual current source relationships or attributes")
    return {"status": "completed", "outcome": "passed", "catalog_sha256": expected["catalog_sha256"],
            "counts": expected["counts"], "native_qualification": False, "inference_executed": False}
