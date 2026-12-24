"""A combined coverage run below the floor must fail the cohort process.

The gate is `computeference cohort combine-coverage`. It reported
`coverage_outcome: failed` and still exited 0, so a caller reading only the exit
code saw a pass. This test measures real coverage of one module, which is far
below the 90% first-party floor, and requires a nonzero exit.
"""

import hashlib
import json
import subprocess
import sys

from active_computeference.campaigns import cohort_runner
from active_computeference.paths import project_root
from active_computeference.provenance import source_identity

MEASURE = """
import sys, coverage
c = coverage.Coverage(data_file=sys.argv[1], branch=True, config_file=False)
c.start()
import active_computeference.json_codec  # noqa: F401
c.stop(); c.save()
"""


def receipt_for_one_module(tmp_path):
    root = project_root()
    script = tmp_path / "measure.py"
    script.write_text(MEASURE)
    data = tmp_path / "coverage.data"
    subprocess.run([sys.executable, str(script), str(data)], check=True, cwd=root)
    receipt = {
        "files": source_identity(root)["files"],
        "data": "coverage.data",
        "data_sha256": hashlib.sha256(data.read_bytes()).hexdigest(),
        "scope": "host",
    }
    path = tmp_path / "receipt.json"
    path.write_text(json.dumps(receipt))
    return root, path


def test_combine_coverage_exits_nonzero_below_the_floor(tmp_path, capsys):
    root, receipt = receipt_for_one_module(tmp_path)
    code = cohort_runner.cli(
        [
            "combine-coverage",
            "--root",
            str(root),
            "--source-sha256",
            source_identity(root)["sha256"],
            "--output",
            str(tmp_path / "audit"),
            str(receipt),
        ]
    )
    result = json.loads(capsys.readouterr().out)
    assert result["coverage_outcome"] == "failed"
    assert result["totals"]["combined_percent"] < result["totals"]["threshold_percent"]
    assert code == int(cohort_runner.TerminalExit.SCIENTIFIC_NOT_ACCEPTED)
