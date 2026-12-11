"""Explicit GNN joint frontend; equations are documentation, never executable code.

The pinned upstream parser supplies the AST. This version admits only the
reviewed finite-regime composition graph and compiles to CompositionSpec.
Component parameters stay authoritative in their independently bound GNN files.
"""

from __future__ import annotations

import hashlib
import math
import re
import tempfile
from collections import Counter
from pathlib import Path, PurePosixPath

from ..files import read_project_regular, read_regular
from ..json_codec import canonical, digest, loads
from ..notation.parser_release import ACTIVE_RELEASE, conflicting_declaration_attributes, parser_release
from ..paths import project_root
from .composition import (
    LAW,
    CompositionError,
    CompositionSpec,
    _admit,
    _source_names,
    _sources,
    compose_models,
)

SCHEMA = "active-computeference.gnn-composition.v1"
CONTRACT = "active-computeference.gnn-joint-contract.v1"
SIDECAR = "active-computeference.gnn-joint-sidecar.v1"
MAX_DOCUMENT = 2 * 1024 * 1024
MAX_TOTAL = 32 * 1024 * 1024
SECTIONS = (
    "GNNSection",
    "GNNVersionAndFlags",
    "ModelName",
    "ModelAnnotation",
    "StateSpaceBlock",
    "Connections",
    "InitialParameterization",
    "Equations",
    "Time",
    "ActInfOntologyAnnotation",
    "JointContract",
    "Footer",
)


def _require(condition, code, message):
    if not condition:
        raise CompositionError("gnn_joint_" + code, message)


def _relative(path, root):
    value = Path(path)
    if value.is_absolute():
        try:
            value = value.relative_to(root)
        except ValueError as error:
            raise CompositionError(
                "gnn_joint_path", "joint source must be contained in the explicit root"
            ) from error
    text = value.as_posix()
    _require(
        value.parts[:1] == ("models",)
        and ".." not in value.parts
        and "\\" not in str(path)
        and "\x00" not in text
        and text.endswith(".gnn.md")
        and len(text.encode()) <= 4096
        and str(PurePosixPath(text)) == text,
        "path",
        "provide an explicit contained models/*.gnn.md source",
    )
    return text


def _sections(content):
    headers = list(re.finditer(r"^## ([A-Za-z][A-Za-z0-9]*)\s*$", content, re.M))
    _require(
        tuple(match[1] for match in headers) == SECTIONS and not content[: headers[0].start()].strip()
        if headers
        else False,
        "sections",
        "joint sections must be exact, unique and in declared order",
    )
    return {
        match[1]: content[
            match.end() : headers[index + 1].start() if index + 1 < len(headers) else len(content)
        ].strip()
        for index, match in enumerate(headers)
    }


def _shape(contract):
    family, axes = contract["family"], contract["axes"]
    if family == "contextual_beta_bernoulli":
        return axes["rate_parameters"], axes["rate_parameters"], "float", "int", True
    if family == "categorical_hmm":
        return axes["states"], axes["categories"], "int", "int", False
    return 1, 1, "float", ("int" if family == "beta_bernoulli" else "float"), False


def _graph(components, regimes):
    variables = [
        {"name": "rho", "dimensions": [regimes], "dtype": "float", "role": "authored_regime_prior"},
        {"name": "z", "dimensions": [regimes], "dtype": "int", "role": "static_shared_regime"},
    ]
    connections = [("rho", "z", "regime_prior")]
    ontology = [("rho", "PriorBelief"), ("z", "HiddenState")]
    for index, component in enumerate(components):
        latent, observed, x_type, y_type, context = _shape(component)
        x, y, c = f"x_{index}", f"y_{index}", f"c_{index}"
        identity = {"component_id": component["component_id"], "observable_id": component["observable_id"]}
        variables.extend(
            [
                {
                    "name": x,
                    "dimensions": [latent],
                    "dtype": x_type,
                    "role": "source_local_latent",
                    **identity,
                },
                {
                    "name": y,
                    "dimensions": [observed],
                    "dtype": y_type,
                    "role": "source_observation",
                    **identity,
                },
            ]
        )
        connections.extend([("z", x, "regime_condition"), (x, y, "source_likelihood")])
        ontology.extend(
            [
                (
                    x,
                    "Parameter"
                    if component["family"] in ("beta_bernoulli", "contextual_beta_bernoulli", "gaussian_mean")
                    else "HiddenState",
                ),
                (y, "Observation"),
            ]
        )
        if context:
            variables.append(
                {
                    "name": c,
                    "dimensions": [latent],
                    "dtype": "int",
                    "role": "supplied_context_not_generated",
                    **identity,
                }
            )
            connections.append((c, y, "conditioned_context"))
            ontology.append((c, "Observation"))
    return variables, connections, ontology


def _prior(parameters, count):
    _require(
        len(parameters) == 1 and parameters[0].name == "rho",
        "prior",
        "only the authored rho parameter is admitted",
    )
    value = parameters[0].value
    if isinstance(value, list) and len(value) == 1 and isinstance(value[0], list):
        value = value[0]
    _require(
        isinstance(value, list)
        and len(value) == count
        and all(type(item) in (float, int) and math.isfinite(item) and 0 < item <= 1 for item in value)
        and math.isclose(math.fsum(value), 1.0, rel_tol=0, abs_tol=1e-12),
        "prior",
        "native rho must contain the positive normalized ordered regime prior",
    )
    return [float(item) for item in value]


def compile_gnn_composition(path, root=None):
    """Parse and admit a source-bound GNN joint, without inference or actuation.

    The extension is data-only strict JSON; it declares component references,
    supplied observations and assumptions. Only InitialParameterization owns rho.
    """
    root = Path(root) if root is not None else project_root()
    root = root.resolve()
    name = _relative(path, root)
    sidecar = name.removesuffix(".gnn.md") + ".stack.yaml"
    payloads = {
        name: read_project_regular(root, name, MAX_DOCUMENT),
        sidecar: read_project_regular(root, sidecar, 65536),
    }
    try:
        content = payloads[name].decode("utf-8")
    except UnicodeDecodeError as error:
        raise CompositionError("gnn_joint_encoding", "joint GNN must be UTF-8") from error
    sections = _sections(content)
    _require(
        sections["GNNSection"] == "FiniteRegimeComposition" and sections["GNNVersionAndFlags"] == "GNN v1.1",
        "version",
        "unsupported joint frontend or GNN version",
    )
    metadata = loads(payloads[sidecar])
    _require(
        isinstance(metadata, dict) and set(metadata) == {"active_computeference_joint"},
        "sidecar",
        "joint sidecar needs its own exact namespace",
    )
    metadata = metadata["active_computeference_joint"]
    _require(
        isinstance(metadata, dict)
        and set(metadata) == {"schema_version", "gnn_file", "gnn_sha256", "adapter", "upstream_commit"}
        and metadata["schema_version"] == SIDECAR
        and metadata["adapter"] == CONTRACT
        and metadata["gnn_file"] == Path(name).name
        and metadata["gnn_sha256"] == hashlib.sha256(payloads[name]).hexdigest(),
        "sidecar",
        "joint sidecar identity, namespace or pinned parser differs",
    )
    try:
        release = parser_release(metadata["upstream_commit"])
    except ValueError as error:
        raise CompositionError("gnn_joint_sidecar", str(error)) from error
    contract = loads(sections["JointContract"])
    _require(
        isinstance(contract, dict)
        and set(contract)
        == {
            "schema_version",
            "composition_id",
            "scope",
            "assumptions",
            "regime_ids",
            "components",
            "source_bindings",
        }
        and contract["schema_version"] == CONTRACT,
        "contract",
        "joint contract needs exact versioned fields",
    )
    regimes = contract["regime_ids"]
    _require(
        isinstance(regimes, list)
        and 1 <= len(regimes) <= 8
        and all(isinstance(item, str) for item in regimes)
        and len(regimes) == len(set(regimes)),
        "regimes",
        "regime identities must be ordered and unique",
    )
    numeric = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
    _require(
        re.fullmatch(
            r"rho=\{\(\s*" + numeric + r"(?:\s*,\s*" + numeric + r")*\s*\)\}",
            sections["InitialParameterization"],
        )
        is not None,
        "prior",
        "rho must be one literal numeric GNN vector; expressions are not evaluated",
    )
    schema = release.module("schema.parser")
    declarations, errors = schema.parse_state_space(content, file_path=name)
    if release == ACTIVE_RELEASE:
        conflicts = conflicting_declaration_attributes(sections["StateSpaceBlock"].splitlines())
        _require(not conflicts, "declarations", ". ".join(conflicts))
    _require(
        not errors and 1 <= len(declarations) <= 128,
        "declarations",
        "upstream state declarations were not admitted",
    )
    _require(
        not schema.validate_matrix_dimensions(content, declarations, file_path=name),
        "dimensions",
        "native rho dimensions differ",
    )
    parsed = release.module("parsers.markdown_parser").MarkdownGNNParser().parse_string(content)
    _require(
        parsed.success and not parsed.errors and not parsed.warnings,
        "parser",
        "pinned upstream parser rejected the joint",
    )
    model = parsed.model
    _require(not model.validate_structure(), "structure", "pinned upstream AST structural validation failed")
    _require(
        model.extensions.get("JointContract") == sections["JointContract"],
        "extension",
        "upstream parser did not retain exact joint extension data",
    )
    priors = _prior(model.parameters, len(regimes))
    spec = CompositionSpec.model_validate(
        {
            "schema_version": "active-computeference.finite-regime-composition.v1",
            "composition_id": contract["composition_id"],
            "scope": contract["scope"],
            "assumptions": contract["assumptions"],
            "regimes": [
                {"regime_id": regime, "prior": prior} for regime, prior in zip(regimes, priors, strict=True)
            ],
            "components": contract["components"],
        }
    )
    names = _source_names(spec)
    bindings = contract["source_bindings"]
    _require(
        isinstance(bindings, dict) and set(bindings) == set(names),
        "sources",
        "joint must bind exactly every child GNN and adjacent sidecar",
    )
    total = sum(map(len, payloads.values()))
    for child in names:
        row = bindings[child]
        _require(
            isinstance(row, dict)
            and set(row) == {"sha256", "bytes"}
            and type(row["bytes"]) is int
            and 0 <= row["bytes"] <= MAX_DOCUMENT
            and isinstance(row["sha256"], str)
            and re.fullmatch("[0-9a-f]{64}", row["sha256"]),
            "sources",
            "child source binding needs exact bounded hash and byte size",
        )
        raw = read_project_regular(root, child, MAX_DOCUMENT)
        _require(
            len(raw) == row["bytes"] and hashlib.sha256(raw).hexdigest() == row["sha256"],
            "sources",
            "child source bytes differ from the GNN joint binding",
        )
        payloads[child] = raw
        total += len(raw)
        _require(total <= MAX_TOTAL, "budget", "joint source snapshot exceeds 32 MiB")
    with tempfile.TemporaryDirectory(prefix="computeference-gnn-joint-") as folder:
        snapshot = Path(folder)
        for child, raw in payloads.items():
            target = snapshot / child
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)
        before = _sources(snapshot, names)
        _, components, _ = _admit(spec, snapshot, before, _parser_release=release)
    variables, connections, ontology = _graph(components, len(regimes))
    expected_declarations = [
        f"{row['name']}[{','.join(map(str, row['dimensions']))},type={row['dtype']}]" for row in variables
    ]
    _require(
        sections["StateSpaceBlock"].splitlines() == expected_declarations,
        "variables",
        "joint variables/order/domains must equal actual source component axes",
    )
    domains = {
        row["name"]: (row["dimensions"], {"int": "integer", "float": "float"}[row["dtype"]])
        for row in variables
    }
    _require(
        len(model.variables) == len(variables)
        and {row.name: (row.dimensions, row.data_type.value) for row in model.variables} == domains,
        "variables",
        "pinned AST lost or changed joint variable domains",
    )
    actual_edges = []
    for edge in model.connections:
        _require(
            edge.connection_type.name == "DIRECTED"
            and len(edge.source_variables) == len(edge.target_variables) == 1,
            "connections",
            "only exact single directed joint dependency edges are admitted",
        )
        actual_edges.append((edge.source_variables[0], edge.target_variables[0], edge.annotation))
    expected_edges = [f"{source}>{target}:{label}" for source, target, label in connections]
    _require(
        sections["Connections"].splitlines() == expected_edges
        and Counter(actual_edges) == Counter(connections),
        "connections",
        "joint dependency edges are missing, duplicated, swapped or relabeled",
    )
    _require(
        sections["Equations"] == LAW
        and sections["Time"] == "Static\nDiscreteTime"
        and sections["ActInfOntologyAnnotation"].splitlines()
        == [name + "=" + term for name, term in ontology],
        "semantics",
        "joint law, static regime time or source variable roles differ",
    )
    source_bindings = {
        key: {"sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}
        for key, raw in sorted(payloads.items())
    }
    # Producer implementation identities are distinct from user-supplied model paths.
    source_bindings.update(
        {key: value for key, value in before.items() if key.startswith("@implementation/")}
    )
    raw = read_regular(Path(__file__), MAX_DOCUMENT)
    source_bindings["@implementation/generative/gnn_joint.py"] = {
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
    }
    package = Path(__file__).resolve().parents[1]
    for path in sorted((package / "_vendor" / release.package).rglob("*.py")):
        key = path.relative_to(package).as_posix()
        raw = read_project_regular(package, key, MAX_DOCUMENT)
        source_bindings["@implementation/" + key] = {
            "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw),
        }
    _require(
        sum(row["bytes"] for row in source_bindings.values()) <= MAX_TOTAL,
        "budget",
        "joint sources and implementation exceed 32 MiB",
    )
    for child, original in payloads.items():
        _require(
            read_project_regular(root, child, MAX_DOCUMENT if child != sidecar else 65536) == original,
            "source_changed",
            "joint or component source changed during compilation",
        )
    result = {
        "schema_version": SCHEMA,
        "spec": spec.model_dump(),
        "graph": {
            "variables": variables,
            "connections": [
                {"source": source, "target": target, "relation": label}
                for source, target, label in connections
            ],
        },
        "components": components,
        "source_bindings": source_bindings,
        "upstream_commit": release.commit,
        "assertions": {
            "inference_executed": False,
            "generic_equations_executed": False,
            "native_qualification": False,
            "scientific_advancement": False,
        },
    }
    result["compilation_sha256"] = digest(result)
    return loads(canonical(result))


def validate_gnn_compilation(compilation, path, root=None):
    """Validate a retained frontend artifact against exact live source, without inference."""
    _require(isinstance(compilation, dict), "artifact", "compilation must be a finite JSON object")
    claimed = compilation.get("compilation_sha256")
    _require(
        claimed == digest({key: value for key, value in compilation.items() if key != "compilation_sha256"}),
        "artifact",
        "retained GNN compilation seal differs",
    )
    expected = compile_gnn_composition(path, root)
    _require(
        canonical(compilation) == canonical(expected),
        "artifact",
        "retained compilation differs from actual joint and component sources",
    )
    return {
        "status": "passed",
        "compilation_sha256": claimed,
        "source_files": len(expected["source_bindings"]),
        "inference_executed": False,
        "native_qualification": False,
    }


def compose_gnn_models(path, root=None, backend="analytic", seed=0):
    """Execute the admitted finite-regime engine and preserve its sealed inner result.

    Current composition inference is deterministic analytic inference with its
    existing seed-zero protocol. Other requested runtimes/seeds are rejected.
    """
    _require(
        backend == "analytic" and type(seed) is int and seed == 0,
        "runtime",
        "this explicit frontend supports only analytic backend and seed 0",
    )
    compilation = compile_gnn_composition(path, root)
    result = compose_models(
        compilation["spec"], root=root, _parser_release=parser_release(compilation["upstream_commit"])
    )
    after = compile_gnn_composition(path, root)
    _require(
        canonical(after) == canonical(compilation),
        "source_changed",
        "joint source changed during composition",
    )
    return {
        "status": result["status"],
        "compilation": compilation,
        "composition": result,
        "native_qualification": False,
        "scientific_advancement": False,
    }
