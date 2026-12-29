"""Check the public checkout's release identity and curated backend inventory."""

import json
from pathlib import Path

import yaml

from active_computeference import __version__

ROOT = Path(__file__).resolve().parents[1]


def test_calendar_release_matches_checkout() -> None:
    sidecar = yaml.safe_load((ROOT / ".aii/config.yaml").read_text(encoding="utf-8"))
    provenance = sidecar["provenance"]
    release = json.loads((ROOT / provenance["releases_manifest"]).read_text(encoding="utf-8"))
    assert release["tag"] == f"v{__version__}"
    assert provenance["current_release"] == __version__
    assert "MIT (first-party software)" in provenance["license"]
    assert "CC BY 4.0 (documentation and manuscript)" in provenance["license"]
    assert f"`{release['tag']}`" in (ROOT / "README.md").read_text(encoding="utf-8")
    archive = json.loads((ROOT / "manuscript/release.json").read_text(encoding="utf-8"))
    assert provenance["citation"]["doi"] == archive["software"]["doi"]


def test_backend_artifact_describes_the_public_tree() -> None:
    sidecar = yaml.safe_load((ROOT / ".aii/config.yaml").read_text(encoding="utf-8"))
    artifacts = {item["path"]: item for item in sidecar["artifacts"]}
    for path in artifacts:
        assert (ROOT / path).exists(), path
    assert (ROOT / "backends/AGENTS.md").is_file()
    if not (ROOT / "backends/rxinfer/worker.jl").is_file():
        assert artifacts["backends"]["kind"] == "doc"
