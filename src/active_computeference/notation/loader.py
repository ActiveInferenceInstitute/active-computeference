"""Load real upstream GNN Markdown without importing the upstream pipeline.

The pinned upstream parser owns GNN syntax. This adapter adds strict admission,
content-bound project metadata and explicit, documented numerical conventions.
It does not execute equations, invent parameters, or infer calibration evidence.
"""

from __future__ import annotations

import ast
import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

import yaml

from active_computeference._vendor.upstream_gnn_v6.parsers.common import normalize_variable_name
from active_computeference._vendor.upstream_gnn_v6.schemas.section_contract import REQUIRED_SECTIONS
from active_computeference.files import read_regular
from active_computeference.inference.models import UNIT_MASS_TOLERANCE

from .parser_release import ACTIVE_RELEASE, ParserRelease, conflicting_declaration_attributes

MAX_GNN_BYTES = 2 * 1024 * 1024
MAX_SIDECAR_BYTES = 256 * 1024
MAX_VARIABLE_DECLARATIONS = 128
_FAMILY_ALIASES = {"categorical_hmm": "hmm", "linear_gaussian_ssm": "lgssm"}
_FAMILIES = {
    "beta_bernoulli",
    "contextual_beta_bernoulli",
    "gaussian_mean",
    "hmm",
    "lgssm",
    "discrete_pomdp",
    "semantic_projection",
}
_ALLOWED_METADATA = {
    "schema_version",
    "gnn_file",
    "gnn_sha256",
    "family",
    "layer_id",
    "role",
    "status",
    "executable",
    "description",
    "calibration",
    "contracts",
    "sources",
    "coverage",
    "native_contract",
    "limitations",
    "interface",
    "state",
    "adapter",
    "validation_gate",
    "upstream_versions",
    "model_id",
    "tags",
    "evidence",
}
_ASSIGNMENT = re.compile(r"^([A-Za-z_π][A-Za-z0-9_π]*)\s*(?:=|:)\s*(.*)$")
_DECLARATION = re.compile(r"^[A-Za-z_π'][A-Za-z0-9_π'+]*\[[^\]]+\]$")


class NotationError(ValueError):
    """A rejected source document or metadata binding with actionable diagnostics."""

    def __init__(self, message: str, diagnostics: list[str] | None = None) -> None:
        self.diagnostics = diagnostics or [message]
        super().__init__(message + (": " + "; ".join(diagnostics) if diagnostics else ""))


class _UniquePythonLoader(yaml.SafeLoader):
    """Portable strict reference for the sidecar parsing contract."""


class _UniqueLoader(getattr(yaml, "CSafeLoader", yaml.SafeLoader)):
    """LibYAML when installed, with the same strict safe/unique-key contract.

    Numerical GNN parsing remains the attributed upstream parser. Both sidecar
    engines are compatibility-tested; neither skips byte/hash/schema admission.
    """


def metadata_loader_engine() -> str:
    """Expose the actual implementation without changing model semantics."""
    return _UniqueLoader.__mro__[1].__module__ + "." + _UniqueLoader.__mro__[1].__name__


def _unique_mapping(loader: _UniqueLoader, node: yaml.MappingNode, deep: bool = False) -> dict:
    result: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            duplicate = key in result
        except TypeError as exc:
            raise NotationError("Sidecar keys must be scalar strings") from exc
        if duplicate:
            raise NotationError(f"Duplicate sidecar key: {key}")
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


_UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _unique_mapping)
_UniquePythonLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _unique_mapping)


def sidecar_for(path: str | Path) -> Path:
    """Return ``name.stack.yaml`` beside ``name.gnn.md`` (or ``name.md``)."""
    source = Path(path)
    stem = source.name[:-7] if source.name.endswith(".gnn.md") else source.stem
    return source.with_name(stem + ".stack.yaml")


def _read(path: Path, limit: int, kind: str) -> bytes:
    try:
        return read_regular(path, limit)
    except OSError as exc:
        raise NotationError(f"Cannot read {kind}: {path}") from exc
    except ValueError as exc:
        raise NotationError(f"{kind} exceeds {limit} bytes or is not a stable regular file: {path}") from exc


def _decode(body: bytes, kind: str) -> str:
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise NotationError(f"{kind} must be UTF-8") from exc


def _sections(content: str) -> dict[str, str]:
    """Check lossless section boundaries before the upstream dictionary split."""
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if line.startswith("## "):
            current = line[3:].strip()
            if current in sections:
                raise NotationError(f"Duplicate GNN section: {current}")
            sections[current] = []
        elif current is not None:
            sections[current].append(raw_line)
    normalized = {name: "\n".join(lines).strip() for name, lines in sections.items()}
    missing = [name for name in REQUIRED_SECTIONS if name not in normalized]
    if missing:
        raise NotationError("Required GNN sections missing", missing)
    empty = [
        name
        for name in REQUIRED_SECTIONS
        if not any(
            line.strip() and not line.strip().startswith("#") for line in normalized[name].splitlines()
        )
    ]
    if empty:
        raise NotationError("Required GNN sections need substantive content", empty)
    return normalized


def _declared_horizon(sections: dict[str, str]) -> int | None:
    declarations = []
    for section, content in sections.items():
        for raw in content.splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            candidate = (section == "Time" and "modeltimehorizon" in line.lower()) or line.lower().startswith(
                "modeltimehorizon"
            )
            if not candidate:
                continue
            if section != "Time":
                raise NotationError("ModelTimeHorizon must be declared in the native Time section")
            match = re.fullmatch(r"ModelTimeHorizon\s*=\s*([1-9][0-9]*)", line, flags=re.IGNORECASE)
            if match is None:
                raise NotationError("ModelTimeHorizon requires one positive integer literal")
            try:
                declarations.append(int(match.group(1)))
            except ValueError as error:
                raise NotationError("ModelTimeHorizon integer exceeds parser limits") from error
    if len(declarations) > 1:
        raise NotationError("Duplicate native ModelTimeHorizon declaration")
    return declarations[0] if declarations else None


def _json_metadata(value: Any, depth: int = 0, active: set[int] | None = None) -> Any:
    """Require finite, bounded, acyclic JSON-compatible sidecar metadata."""
    if depth > 16:
        raise NotationError("Sidecar metadata nesting exceeds 16 levels")
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise NotationError("Sidecar numbers must be finite")
        return value
    if isinstance(value, (list, dict)):
        active = set() if active is None else active
        if id(value) in active:
            raise NotationError("Sidecar metadata must not contain cyclic aliases")
        active.add(id(value))
        try:
            if isinstance(value, list):
                return [_json_metadata(item, depth + 1, active) for item in value]
            if any(not isinstance(key, str) for key in value):
                raise NotationError("Sidecar metadata keys must be strings")
            return {key: _json_metadata(item, depth + 1, active) for key, item in value.items()}
        finally:
            active.remove(id(value))
    raise NotationError("Sidecar metadata must contain JSON-compatible values")


def _metadata(path: Path, source: Path, digest: str) -> tuple[dict, str, bytes]:
    raw = _read(path, MAX_SIDECAR_BYTES, "stack sidecar")
    try:
        document = yaml.load(_decode(raw, "stack sidecar"), Loader=_UniqueLoader)
    except yaml.YAMLError as exc:
        raise NotationError("Malformed stack sidecar YAML") from exc
    document = _json_metadata(document)
    if not isinstance(document, dict) or set(document) != {"active_computeference"}:
        raise NotationError("Sidecar must contain only the active_computeference namespace")
    metadata = document["active_computeference"]
    if not isinstance(metadata, dict):
        raise NotationError("active_computeference sidecar namespace must be a mapping")
    unknown = set(metadata) - _ALLOWED_METADATA
    if unknown:
        raise NotationError(
            "Unknown sidecar fields; numeric GNN parameters cannot be overridden", sorted(unknown)
        )
    if metadata.get("schema_version") != "1.0":
        raise NotationError("Sidecar schema_version must be the string '1.0'")
    if metadata.get("gnn_file") != source.name:
        raise NotationError("Sidecar gnn_file must match the adjacent GNN filename")
    if metadata.get("gnn_sha256") != digest:
        raise NotationError("Sidecar GNN SHA-256 binding does not match source bytes")
    family = metadata.get("family")
    if not isinstance(family, str) or _FAMILY_ALIASES.get(family, family) not in _FAMILIES:
        raise NotationError(f"Unsupported model family: {family!r}")
    if metadata.get("role") not in {"normative", "empirical"}:
        raise NotationError("Sidecar role must be normative or empirical")
    if "executable" in metadata and not isinstance(metadata["executable"], bool):
        raise NotationError("Sidecar executable must be boolean")
    if family == "semantic_projection" and metadata.get("executable") is not False:
        raise NotationError("Semantic projections must explicitly set executable: false")
    if family != "semantic_projection" and metadata.get("executable") is not True:
        raise NotationError("Admitted family examples must explicitly set executable: true")
    layer = metadata.get("layer_id")
    if layer is not None and (
        not isinstance(layer, str) or not re.fullmatch(r"(?:H(?:0[1-9]|1[0-4])|S(?:0[1-9]|1[0-6]))", layer)
    ):
        raise NotationError(f"Unknown layer identifier: {layer!r}")
    return metadata, hashlib.sha256(raw).hexdigest(), raw


def _assignment_names(section: str) -> list[str]:
    names: list[str] = []
    depth = 0
    for line in section.splitlines():
        # Values in this admitted subset are numeric, so # cannot be quoted data.
        code = line.split("#", 1)[0].strip()
        if not code:
            continue
        match = _ASSIGNMENT.match(code) if depth == 0 else None
        if match:
            names.append(match.group(1))
            value = match.group(2)
        else:
            value = code
        depth += sum(value.count(char) for char in "{[(") - sum(value.count(char) for char in "}])")
        if depth < 0:
            raise NotationError("Unbalanced InitialParameterization delimiters")
    if depth:
        raise NotationError("Unbalanced InitialParameterization delimiters")
    if len(names) != len(set(names)):
        raise NotationError("Duplicate InitialParameterization assignment")
    return names


def _validate_numeric_literals(section: str) -> None:
    """Bound literal syntax before permissive upstream matrix extraction.

    GNN braces delimit matrix rows, rather than Python sets. Only numeric
    constants, grouping, lists/tuples and a scalar sign are admitted here.
    Calls, arithmetic, comprehensions and symbolic constructors are not a
    numerical language implemented by these fixed-family adapters.
    """
    assignments: list[tuple[str, str]] = []
    name = None
    values: list[str] = []
    depth = 0
    for raw in section.splitlines():
        code = raw.split("#", 1)[0].strip()
        if not code:
            continue
        match = _ASSIGNMENT.match(code) if depth == 0 else None
        if match:
            if name is not None:
                assignments.append((name, "\n".join(values)))
            name, code = match.groups()
            values = []
        elif name is None:
            raise NotationError(
                "Executable InitialParameterization requires finite numeric literal assignments"
            )
        values.append(code)
        depth += sum(code.count(char) for char in "{[(") - sum(code.count(char) for char in "}])")
    if name is not None:
        assignments.append((name, "\n".join(values)))
    for name, value in assignments:
        if len(value) > 65536:
            raise NotationError(f"Numeric literal {name} exceeds 65536 characters")
        try:
            tree = ast.parse(value.replace("{", "[").replace("}", "]"), mode="eval")
        except (SyntaxError, ValueError, RecursionError) as error:
            raise NotationError(f"Parameter {name} requires a bounded finite numeric literal") from error
        pending = [(tree.body, 0)]
        count = 0
        while pending:
            node, nesting = pending.pop()
            count += 1
            if count > 8192 or nesting > 12:
                raise NotationError(f"Numeric literal {name} exceeds its node/depth budget")
            if isinstance(node, (ast.List, ast.Tuple)):
                pending.extend((child, nesting + 1) for child in node.elts)
            elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
                # A sign is supported only directly on one numerical constant.
                if not isinstance(node.operand, ast.Constant):
                    raise NotationError(f"Parameter {name} requires a finite numeric literal")
                pending.append((node.operand, nesting + 1))
            elif not isinstance(node, ast.Constant) or type(node.value) not in (int, float):
                raise NotationError(f"Parameter {name} requires a finite numeric literal")


def _finite_numeric(value: Any, name: str, depth: int = 0) -> Any:
    if depth > 12:
        raise NotationError(f"Numeric parameter {name} is nested too deeply")
    if isinstance(value, bool) or not isinstance(value, (int, float, list, tuple)):
        raise NotationError(f"Parameter {name} must contain only finite numeric values")
    if isinstance(value, (list, tuple)):
        if not value:
            raise NotationError(f"Parameter {name} cannot be empty")
        return [_finite_numeric(item, name, depth + 1) for item in value]
    try:
        finite = math.isfinite(value)
    except OverflowError:
        finite = False
    if not finite:
        raise NotationError(f"Parameter {name} must contain only finite numeric values")
    return value


def _scalar(value: Any, name: str) -> float:
    while isinstance(value, list) and len(value) == 1:
        value = value[0]
    if isinstance(value, (list, tuple)):
        raise NotationError(f"Parameter {name} must be scalar for this admitted family")
    return float(value)


def _vector(value: Any, name: str) -> list[float]:
    if isinstance(value, list) and len(value) == 1 and isinstance(value[0], list):
        value = value[0]
    if not isinstance(value, list) or any(isinstance(item, list) for item in value):
        raise NotationError(f"Parameter {name} must be a vector")
    return [float(item) for item in value]


def _matrix(value: Any, name: str) -> list[list[float]]:
    if not isinstance(value, list) or not value or not all(isinstance(row, list) and row for row in value):
        raise NotationError(f"Parameter {name} must be a matrix")
    if any(len(row) != len(value[0]) for row in value) or any(
        isinstance(item, list) for row in value for item in row
    ):
        raise NotationError(f"Parameter {name} must be a rectangular two-dimensional matrix")
    return [[float(item) for item in row] for row in value]


def _positive(value: float, name: str, *, zero: bool = False) -> float:
    invalid = value < 0 if zero else value <= 0
    if invalid:
        raise NotationError(f"Parameter {name} must be {'nonnegative' if zero else 'positive'}")
    return value


def _compile(family: str, native: dict[str, Any]) -> dict[str, Any]:
    if family == "semantic_projection":
        if native:
            raise NotationError("Semantic projections cannot assert numerical initialization")
        return {}
    required = {
        "beta_bernoulli": {"alpha", "beta"},
        "contextual_beta_bernoulli": {"alpha", "beta"},
        "gaussian_mean": {"prior_mean", "prior_variance", "observation_variance"},
        "hmm": {"A", "B", "D"},
        "discrete_pomdp": {"A", "B", "D", "C"},
        "lgssm": {"F", "H", "Q", "R", "prior_mean", "prior_cov"},
    }[family]
    missing = required - set(native)
    if missing:
        raise NotationError(f"Missing native parameters for {family}", sorted(missing))
    extra = set(native) - required
    if extra:
        raise NotationError(f"Unsupported native parameters for {family}", sorted(extra))
    if family == "beta_bernoulli":
        return {name: _positive(_scalar(native[name], name), name) for name in ("alpha", "beta")}
    if family == "contextual_beta_bernoulli":
        result = {
            name: [_positive(x, name) for x in _vector(native[name], name)] for name in ("alpha", "beta")
        }
        if not 2 <= len(result["alpha"]) <= 32 or len(result["alpha"]) != len(result["beta"]):
            raise NotationError("Contextual Beta priors require matching native vectors of length 2..32")
        return result
    if family == "gaussian_mean":
        return {
            "prior_mean": _scalar(native["prior_mean"], "prior_mean"),
            "prior_variance": _positive(
                _scalar(native["prior_variance"], "prior_variance"), "prior_variance"
            ),
            "observation_variance": _positive(
                _scalar(native["observation_variance"], "observation_variance"), "observation_variance"
            ),
        }
    if family in {"hmm", "discrete_pomdp"}:
        initial = _vector(native["D"], "D")
        a = _matrix(native["A"], "A")
        states = len(initial)
        if any(len(row) != states for row in a):
            raise NotationError("Native A/D state dimensions are inconsistent")
        emission = [list(row) for row in zip(*a)]
        if family == "hmm":
            b = _matrix(native["B"], "B")
            if len(b) != states or any(len(row) != states for row in b):
                raise NotationError("HMM native B/D dimensions are inconsistent")
            transitions = [[list(row) for row in zip(*b)]]
        else:
            b = native["B"]
            if (
                not isinstance(b, list)
                or len(b) != states
                or not all(isinstance(row, list) and len(row) == states for row in b)
                or not all(isinstance(cell, list) and cell for row in b for cell in row)
            ):
                raise NotationError("POMDP native B requires [next_state,previous_state,action]")
            actions = len(b[0][0])
            if any(
                len(cell) != actions or any(isinstance(item, list) for item in cell)
                for row in b
                for cell in row
            ):
                raise NotationError("POMDP native B must be a rectangular three-dimensional tensor")
            transitions = [
                [
                    [float(b[next_state][previous][action]) for next_state in range(states)]
                    for previous in range(states)
                ]
                for action in range(actions)
            ]
        distributions = [("D", [initial]), ("A", emission)] + [
            ("B", transition) for transition in transitions
        ]
        if family == "hmm":
            sum_row, tolerance = math.fsum, UNIT_MASS_TOLERANCE
        else:
            sum_row, tolerance = sum, {"rel_tol": 0, "abs_tol": 1e-9}
        for name, rows in distributions:
            if any(item < 0 or item > 1 for row in rows for item in row):
                raise NotationError(f"Native {name} must contain probabilities in [0,1]")
            if any(not math.isclose(sum_row(row), 1.0, **tolerance) for row in rows):
                raise NotationError(f"Native {name} probability distributions must sum to one")
        compiled = {
            "initial": initial,
            "transition": transitions[0] if family == "hmm" else transitions,
            "emission": emission,
        }
        if family == "discrete_pomdp":
            preferences = _vector(native["C"], "C")
            if len(preferences) != len(a):
                raise NotationError("Native C preferences must match the observation dimension")
            if any(value <= 0 for value in preferences) or not math.isclose(
                sum(preferences), 1.0, rel_tol=0, abs_tol=1e-9
            ):
                raise NotationError(
                    "Native C preferences must be a strictly positive probability distribution"
                )
            compiled["preferences"] = preferences
        return compiled
    return {
        "initial_mean": _scalar(native["prior_mean"], "prior_mean"),
        "initial_variance": _positive(_scalar(native["prior_cov"], "prior_cov"), "prior_cov"),
        "transition": _scalar(native["F"], "F"),
        "process_variance": _positive(_scalar(native["Q"], "Q"), "Q", zero=True),
        "observation": _scalar(native["H"], "H"),
        "observation_variance": _positive(_scalar(native["R"], "R"), "R"),
    }


def _validate_family_variables(family: str, variables: list, parameters: dict, connections: list) -> None:
    """Admit only the complete graph and domains implemented by the fixed adapter.

    Directed variable groups expand into their Cartesian edge multiset. Labels
    and comments remain documentary upstream annotations; topology is executable.
    """
    if family == "semantic_projection":
        return
    dimensions = {normalize_variable_name(v.name): [int(d) for d in v.dimensions] for v in variables}
    if family in {"hmm", "discrete_pomdp"}:
        states, observations = len(parameters["initial"]), len(parameters["emission"][0])
        expected = {
            "s": [states],
            "o": [observations],
            "A": [observations, states],
            "B": [states, states],
            "D": [states],
        }
        if family == "discrete_pomdp":
            actions = len(parameters["transition"])
            expected.update(u=[actions], B=[states, states, actions], C=[observations])
    elif family == "lgssm":
        expected = {
            "s": [1],
            "o": [1],
            "F": [1, 1],
            "H": [1, 1],
            "Q": [1, 1],
            "R": [1, 1],
            "prior_mean": [1],
            "prior_cov": [1, 1],
        }
    elif family == "beta_bernoulli":
        expected = {"p": [1], "y": [1], "alpha": [1], "beta": [1]}
    elif family == "contextual_beta_bernoulli":
        count = len(parameters["alpha"])
        expected = {name: [count] for name in ("p", "y", "alpha", "beta")}
    else:
        expected = {
            "mu": [1],
            "y": [1],
            "prior_mean": [1],
            "prior_variance": [1],
            "observation_variance": [1],
        }
    if set(dimensions) != set(expected):
        raise NotationError(
            f"Native {family} requires exactly its supported variable set",
            [
                f"missing: {sorted(set(expected) - set(dimensions))}",
                f"unmapped: {sorted(set(dimensions) - set(expected))}",
            ],
        )
    mismatches = [
        f"{name}: expected {shape}, declared {dimensions.get(name)}"
        for name, shape in expected.items()
        if dimensions.get(name) != shape
    ]
    if mismatches:
        raise NotationError("Native family state/observation dimensions disagree", mismatches)
    discrete = {
        "beta_bernoulli": {"y"},
        "contextual_beta_bernoulli": {"y"},
        "hmm": {"s", "o"},
        "discrete_pomdp": {"s", "o", "u"},
    }.get(family, set())
    for variable in variables:
        name = normalize_variable_name(variable.name)
        allowed = (
            {"int", "integer", "categorical", "binary", "bool"}
            if name in discrete
            else {"float", "real", "continuous"}
        )
        if variable.dtype not in allowed or (
            variable.dtype in {"binary", "bool"} and dimensions[name][0] > 2
        ):
            raise NotationError(
                f"Native {family} variable {name} has an incompatible dtype: {variable.dtype}"
            )
    expected_edges = {
        "beta_bernoulli": [("alpha", "p"), ("beta", "p"), ("p", "y")],
        "contextual_beta_bernoulli": [("alpha", "p"), ("beta", "p"), ("p", "y")],
        "gaussian_mean": [
            ("prior_mean", "mu"),
            ("prior_variance", "mu"),
            ("mu", "y"),
            ("observation_variance", "y"),
        ],
        "hmm": [("D", "s"), ("B", "s"), ("s", "o"), ("A", "o")],
        "discrete_pomdp": [("D", "s"), ("B", "s"), ("u", "B"), ("s", "o"), ("A", "o"), ("C", "u")],
        "lgssm": [
            ("F", "s"),
            ("Q", "s"),
            ("s", "o"),
            ("H", "o"),
            ("R", "o"),
            ("prior_mean", "s"),
            ("prior_cov", "s"),
        ],
    }[family]
    actual_edges = Counter()
    for connection in connections:
        if connection.connection_type.value != "directed":
            raise NotationError(f"Native {family} requires its supported directed connection topology")
        actual_edges.update(
            (source, target)
            for source in connection.source_variables
            for target in connection.target_variables
        )
    if actual_edges != Counter(expected_edges):
        raise NotationError(f"Native {family} connection topology differs from its implemented adapter")


def _native_parameter_value(parameter: Any) -> Any:
    """Keep the project's single braced row in its established representation."""
    value = parameter.value
    if (
        parameter.metadata.get("markdown_braced_matrix")
        and isinstance(value, list)
        and value
        and all(not isinstance(item, (list, tuple)) for item in value)
    ):
        return [value]
    return value


def semantic_projection(model: Any) -> dict[str, Any]:
    """Return deterministic native semantics, excluding generated AST IDs/times."""

    def attrs(value: Any, names: tuple[str, ...]) -> dict:
        return {
            name: (item.value if hasattr(item := getattr(value, name), "value") else item) for name in names
        }

    return {
        "model_name": model.model_name,
        "version": model.version,
        "annotation": model.annotation,
        "variables": [
            attrs(v, ("name", "dimensions", "data_type", "var_type", "description")) for v in model.variables
        ],
        "connections": [
            attrs(c, ("source_variables", "target_variables", "connection_type", "annotation", "description"))
            for c in model.connections
        ],
        "native_parameters": {p.name: _native_parameter_value(p) for p in model.parameters},
        "equations": [attrs(eq, ("label", "content", "format", "description")) for eq in model.equations],
        "time": attrs(model.time_specification, ("time_type", "discretization", "horizon", "step_size"))
        if model.time_specification
        else None,
        "ontology": [
            attrs(m, ("variable_name", "ontology_term", "description")) for m in model.ontology_mappings
        ],
        "extensions": dict(model.extensions),
    }


def load_model(
    path: str | Path,
    *,
    sidecar_path: str | Path | None = None,
    _parser_release: ParserRelease = ACTIVE_RELEASE,
) -> dict[str, Any]:
    """Load a hash-bound native GNN model and compile an admitted model family.

    HMM native conventions are A[observation,state], B[next_state,previous_state]
    and D[state]. Compilation transposes A/B into the inference API's row-wise
    emission[state,observation] and transition[previous_state,next_state].
    POMDP B[next,previous,action] compiles to transition[action,previous,next];
    C is a strictly positive observation-preference probability vector.
    LGSSM admission currently requires scalar F/H/Q/R and a scalar Gaussian prior.
    Observational data is supplied separately by the caller, never in a sidecar.
    """
    candidate = Path(path).expanduser()
    if (
        not candidate.is_absolute()
        and not candidate.exists()
        and candidate.parts
        and candidate.parts[0] == "models"
    ):
        if ".." in candidate.parts:
            raise NotationError("Bundled model fallback refuses parent traversal")
        from active_computeference.paths import project_root

        candidate = project_root() / candidate
    source = candidate.resolve()
    raw = _read(source, MAX_GNN_BYTES, "GNN document")
    content = _decode(raw, "GNN document")
    sections = _sections(content)
    declared_horizon = _declared_horizon(sections)
    declaration_lines = [
        line for line in sections["StateSpaceBlock"].splitlines() if line.split("#", 1)[0].strip()
    ]
    if len(declaration_lines) > MAX_VARIABLE_DECLARATIONS:
        raise NotationError(f"Native StateSpaceBlock exceeds {MAX_VARIABLE_DECLARATIONS} declarations")
    digest = hashlib.sha256(raw).hexdigest()
    metadata_path = (
        Path(sidecar_path).expanduser().resolve() if sidecar_path is not None else sidecar_for(source)
    )
    metadata, sidecar_digest, sidecar_raw = _metadata(metadata_path, source, digest)
    family = _FAMILY_ALIASES.get(metadata["family"], metadata["family"])

    parameter_names = _assignment_names(sections["InitialParameterization"])
    if sections.get("ModelParameters"):
        parameter_names += _assignment_names(sections["ModelParameters"])
    if len(parameter_names) != len(set(parameter_names)):
        raise NotationError("Duplicate parameter across InitialParameterization and ModelParameters")
    if family != "semantic_projection":
        _validate_numeric_literals(sections["InitialParameterization"])
        if sections.get("ModelParameters"):
            _validate_numeric_literals(sections["ModelParameters"])

    # The schema declaration parser preserves duplicate and concrete shape diagnostics.
    schema = _parser_release.module("schema.parser")
    declarations, declaration_errors = schema.parse_state_space(content, file_path=str(source))
    errors = [str(error) for error in declaration_errors]
    if _parser_release == ACTIVE_RELEASE:
        errors.extend(conflicting_declaration_attributes(declaration_lines))
    if not declarations:
        errors.append("StateSpaceBlock needs at least one native variable declaration")
    for line in sections["StateSpaceBlock"].splitlines():
        code = line.split("#", 1)[0].strip()
        if code and not _DECLARATION.fullmatch(code):
            errors.append(f"Unparseable native variable declaration: {code}")
    for declaration in declarations:
        try:
            valid = all(
                int(dimension) > 0 and str(int(dimension)) == dimension
                for dimension in declaration.dimensions
            )
        except ValueError:
            valid = False
        if not declaration.dimensions or not valid:
            errors.append(f"Variable {declaration.name} requires explicit positive integer dimensions")
        if declaration.dtype not in {
            "float",
            "double",
            "int",
            "bool",
            "continuous",
            "categorical",
            "binary",
            "integer",
            "real",
            "complex",
        }:
            errors.append(f"Unsupported native variable dtype: {declaration.dtype}")
    errors.extend(
        str(error) for error in schema.validate_matrix_dimensions(content, declarations, file_path=str(source))
    )
    if sections.get("ModelParameters"):
        errors.extend(
            str(error)
            for error in schema.validate_matrix_dimensions(
                "## InitialParameterization\n" + sections["ModelParameters"],
                declarations,
                file_path=str(source),
            )
        )
    if errors:
        raise NotationError("Native GNN declaration/shape validation failed", errors)

    parsed = _parser_release.module("parsers.markdown_parser").MarkdownGNNParser().parse_string(content)
    if not parsed.success or parsed.errors or parsed.warnings:
        raise NotationError(
            "Upstream GNN parser rejected the document", list(parsed.errors) + list(parsed.warnings)
        )
    model = parsed.model
    if declared_horizon is not None and (
        model.time_specification is None
        or type(model.time_specification.horizon) is not int
        or model.time_specification.horizon != declared_horizon
    ):
        raise NotationError("Upstream parser did not retain the positive integer ModelTimeHorizon")
    structural_errors = model.validate_structure()
    declared_names = {normalize_variable_name(declaration.name) for declaration in declarations}
    if {variable.name for variable in model.variables} != declared_names:
        structural_errors.append("Upstream parser did not retain every native variable declaration")
    canonical_types = {"real": "float", "double": "float", "int": "integer", "bool": "binary"}
    declared_domains = {
        normalize_variable_name(declaration.name): (
            [int(d) for d in declaration.dimensions],
            canonical_types.get(declaration.dtype, declaration.dtype),
        )
        for declaration in declarations
    }
    if any(
        declared_domains.get(variable.name) != (variable.dimensions, variable.data_type.value)
        for variable in model.variables
    ):
        structural_errors.append("Upstream parser did not retain every native variable dimension and dtype")
    connection_lines = [
        line
        for line in sections["Connections"].splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]
    if len(model.connections) != len(connection_lines):
        structural_errors.append("Upstream parser did not retain every native connection")
    if len(model.parameters) != len(parameter_names) or {p.name for p in model.parameters} != set(
        parameter_names
    ):
        structural_errors.append("Upstream parser did not retain every parameter assignment")
    if structural_errors:
        raise NotationError("Native GNN structural validation failed", structural_errors)
    native = {p.name: _finite_numeric(_native_parameter_value(p), p.name) for p in model.parameters}
    compiled = _compile(family, native)
    if family == "contextual_beta_bernoulli":
        interface = metadata.get("interface")
        contexts = interface.get("contexts") if isinstance(interface, dict) else None
        if (
            not isinstance(contexts, list)
            or len(contexts) != len(compiled["alpha"])
            or any(not isinstance(x, str) or not x.strip() or len(x) > 128 for x in contexts)
            or len(set(contexts)) != len(contexts)
        ):
            raise NotationError("Context labels must uniquely name exactly the GNN-declared parameter axis")
    _validate_family_variables(family, declarations, compiled, model.connections)
    projection = semantic_projection(model)
    stable_bytes = json.dumps(projection, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return {
        "family": family,
        "parameters": compiled,
        "native_parameters": native,
        "variables": [
            {"name": variable.name, "dimensions": variable.dimensions, "dtype": variable.data_type.value}
            for variable in model.variables
        ],
        "connections": projection["connections"],
        "equations": projection["equations"],
        "time": projection["time"],
        "ontology": projection["ontology"],
        "metadata": metadata,
        "executable": metadata["executable"],
        "semantic_projection": projection,
        "semantic_sha256": hashlib.sha256(stable_bytes).hexdigest(),
        "source_snapshot": {
            "schema_version": "1.0",
            "file_name": source.name,
            "sidecar_file_name": metadata_path.name,
            "gnn_text": content,
            "sidecar_text": _decode(sidecar_raw, "stack sidecar"),
        },
        "provenance": {
            "gnn_path": str(source),
            "gnn_sha256": digest,
            "sidecar_path": str(metadata_path),
            "sidecar_sha256": sidecar_digest,
            "upstream_commit": _parser_release.commit,
            "upstream_package_version": _parser_release.version,
            "parser": "upstream MarkdownGNNParser with namespace-only adaptation",
            "validation": "project strict admission; not the full upstream formal validator",
        },
    }
