"""Check resource provenance using real source and wheel modules outside the checkout."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from active_computeference import __version__
from active_computeference.api import create_app

ROOT = Path(__file__).resolve().parents[1]
MODEL = Path("models/examples/hmm.gnn.md")


@pytest.fixture(scope="module")
def wheel(tmp_path_factory: pytest.TempPathFactory) -> Path:
    output = tmp_path_factory.mktemp("wheel")
    subprocess.run(["uv", "build", "--wheel", "--out-dir", output], cwd=ROOT, check=True)
    (artifact,) = output.glob("*.whl")
    return artifact


def validate(cwd: Path, imports: Path, expected: Path, *, override: str | None = None) -> None:
    env = dict(os.environ, PYTHONPATH=str(imports), ACTIVE_COMPUTEFERENCE_STATE=str(cwd / "state"))
    env.pop("ACTIVE_COMPUTEFERENCE_ROOT", None)
    if override:
        env["ACTIVE_COMPUTEFERENCE_ROOT"] = override
    run = subprocess.run(
        [sys.executable, "-m", "active_computeference.cli", "validate", MODEL],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    result = json.loads(run.stdout)
    assert result["status"] == "completed"
    assert result["model"]["family"] == "hmm"
    provenance = result["model"]["original_provenance"]
    assert Path(provenance["gnn_path"]) == (expected / MODEL).resolve()
    assert Path(provenance["sidecar_path"]) == (expected / "models/examples/hmm.stack.yaml").resolve()


def test_api_contract_keeps_its_own_version(tmp_path: Path) -> None:
    app = create_app(tmp_path / "state")
    with app.state.client:
        assert app.openapi()["info"]["version"] == "1.0.0"


def test_checkout(tmp_path: Path) -> None:
    validate(tmp_path, ROOT / "src", ROOT)


def test_ordinary_install(tmp_path: Path, wheel: Path) -> None:
    """Locate the bundled model with only the wheel on the isolated import path."""
    venv = tmp_path / "env"
    subprocess.run(["uv", "venv", "--python", sys.executable, venv], check=True)
    python = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    subprocess.run(["uv", "pip", "install", "--python", python, "--no-deps", wheel], check=True)
    env = os.environ.copy()
    env.pop("ACTIVE_COMPUTEFERENCE_ROOT", None)
    root = Path(
        subprocess.check_output(
            [
                python,
                "-I",
                "-c",
                "from active_computeference.paths import project_root; print(project_root())",
            ],
            cwd=tmp_path,
            env=env,
            text=True,
        ).strip()
    )
    observed = subprocess.check_output(
        [
            python,
            "-I",
            "-c",
            'from importlib.metadata import version; '
            'import active_computeference as package; '
            'print(version("active-computeference"), package.__version__)',
        ],
        cwd=tmp_path,
        env=env,
        text=True,
    ).split()
    assert observed == [__version__, __version__]
    assert root.is_relative_to(venv.resolve())
    assert (root / MODEL).read_bytes() == (ROOT / MODEL).read_bytes()


@pytest.mark.parametrize("directory", ["vendor", "src"])
def test_embedded_wheel(tmp_path: Path, wheel: Path, directory: str) -> None:
    app = tmp_path / "embedding-app"
    app.mkdir()
    (app / "pyproject.toml").write_text('[project]\nname = "embedding-app"\nversion = "1"\n')
    target = app / directory
    # Use the locked test environment's dependencies and install the wheel itself.
    subprocess.run(
        ["uv", "pip", "install", "--python", sys.executable, "--no-deps", "--target", target, wheel],
        check=True,
    )
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    validate(elsewhere, target, target / "active_computeference/resources")
    validate(elsewhere, target, ROOT, override=str(ROOT))
