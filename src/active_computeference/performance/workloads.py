"""Fixed, deterministic package workloads. Imports and warmup precede timing."""

from hashlib import sha256
from pathlib import Path

from ..files import read_project_regular
from ..paths import project_root
from ..store import digest

WORKLOAD_VERSION = "3.0"


def prepare_workload(name: str):
    if name == "gnn_compile":
        from ..notation import load_model
        from ..notation.loader import MAX_GNN_BYTES

        root = project_root()
        relative = Path("models/examples/hmm.gnn.md")
        source = read_project_regular(root, relative, MAX_GNN_BYTES)

        def run():
            return load_model(root / relative)["semantic_sha256"]

        return run, {"model_sha256": sha256(source).hexdigest()}
    if name == "layer_gnn_compile":
        from ..campaigns.query_models import empirical_model_ref
        from ..notation import load_model

        root = project_root()
        paths = sorted((root / "models/layers").glob("*.gnn.md"))
        profiles = [f"H{i:02}" for i in range(1, 15)] + [f"S{i:02}" for i in range(1, 17)]
        paths += [root / empirical_model_ref(profile) for profile in profiles]
        if len(paths) != 60:
            raise ValueError("all30 normative and all30 empirical GNN documents required")

        def run():
            return [load_model(path)["semantic_sha256"] for path in paths]

        return run, {
            "model_semantic_sha256": run(),
            "model_count": len(paths),
            "model_refs": [str(path.relative_to(root)) for path in paths],
            "scope": "all30 normative models and all30 explicitly selected active empirical GNN queries",
        }
    if name == "hmm_smoothing":
        from ..inference.analytic import execute
        from ..inference.models import prepare
        from ..notation import load_model

        compiled = load_model(project_root() / "models/examples/hmm.gnn.md")
        horizon = compiled["time"]["horizon"]
        observations = [None if i % 5 == 0 else i % 3 for i in range(horizon)]

        model = prepare(compiled["family"], compiled["parameters"], observations)

        def run():
            return execute(model)["posterior"]

        return run, {
            "data_sha256": digest(observations),
            "model_semantic_sha256": compiled["semantic_sha256"],
            "gnn_provenance": compiled["provenance"],
        }
    if name == "active_policy":
        from ..notation import load_model
        from ..operations import _plan

        compiled = load_model(project_root() / "models/examples/resource_control.gnn.md")
        horizon = min(3, compiled["time"]["horizon"])

        def run():
            return _plan({"horizon": horizon}, compiled)

        return run, {
            "model_semantic_sha256": compiled["semantic_sha256"],
            "horizon": horizon,
            "gnn_provenance": compiled["provenance"],
            "scope": "GNN-defined finite-horizon expected-free-energy policy proposals; no native control action",
        }
    if name == "rv32i_transition":
        from ..native.rv32i import RV32I, ByteMemory

        # 64 ADDI x1,x1,1 instructions; precise final state is checked each invocation.
        image = (0x00108093).to_bytes(4, "little") * 64

        def run():
            memory = ByteMemory(512)
            memory.load(image)
            machine = RV32I(memory)
            for _ in range(64):
                result = machine.step()
                if not result.retired:
                    raise ValueError("profile workload architectural trap")
            if machine.registers[1] != 64 or machine.pc != 256:
                raise ValueError("profile workload architectural mismatch")
            return machine.observe()

        return run, {"image_sha256": __import__("hashlib").sha256(image).hexdigest(), "steps": 64}
    if name == "causal_replay":
        from ..stack.campaigns import run_campaign

        def run():
            return run_campaign("storage")

        return run, {"campaign": "storage", "kind": "declared simulation; no native crash"}
    raise ValueError("unknown fixed runtime workload")


def workload_identity(name: str, configuration: dict) -> dict:
    source = Path(__file__).read_bytes()
    return {
        "name": name,
        "version": WORKLOAD_VERSION,
        "definition_sha256": __import__("hashlib").sha256(source).hexdigest(),
        "configuration": configuration,
    }
