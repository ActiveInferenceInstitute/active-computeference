"""Absent retained inputs are reported as unavailable, not as a crash."""

from active_computeference import provenance


def test_verify_sources_reports_missing_inputs(monkeypatch, tmp_path):
    monkeypatch.setattr(provenance, "project_root", lambda: tmp_path)

    result = provenance.verify_sources()

    assert result["status"] == "unavailable"
    assert result["outcome"] == "unavailable"
    assert "provenance/source-package.json" in result["error"]["paths"]
    assert "provenance/research-package/MANIFEST.json" in result["error"]["paths"]
