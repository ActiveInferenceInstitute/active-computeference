"""Thin fixed-profile guest worker; no arbitrary command or equation input."""

from __future__ import annotations

import json
import platform
import sys
from datetime import datetime, timezone
from pathlib import Path

from .campaigns import run_hardware_campaign


def main() -> None:
    from active_computeference.provenance import source_identity
    from active_computeference.stack.harness import run_bounded

    if len(sys.argv) not in {3, 4} or (
        len(sys.argv) == 4 and sys.argv[3] not in {"fit", "validation", "heldout"}
    ):
        raise SystemExit(
            "expected selected hardware profile/composition, output directory and optional fixed group"
        )
    directory = Path(sys.argv[2]).resolve()
    directory.mkdir(parents=True, exist_ok=False)
    commands = []
    before = source_identity()
    started_at = datetime.now(timezone.utc).isoformat()

    def run(argv: list[str], *, timeout: int = 10) -> dict:
        receipt = run_bounded(argv, timeout=timeout, cwd=directory)
        commands.append(receipt)
        return receipt

    try:
        group = sys.argv[3] if len(sys.argv) == 4 else None
        if sys.argv[1] in {"boot", "dma"}:
            from .compositions import collect_composition

            result = {"observations": []}
            for selected in [group] if group else ["fit", "validation", "heldout"]:
                subdirectory = directory / selected
                subdirectory.mkdir()
                campaign = collect_composition(sys.argv[1], subdirectory, run, selected)
                result["observations"].append(
                    {
                        "partition": "held-out" if selected == "heldout" else selected,
                        "native_composition": campaign,
                    }
                )
        else:
            phase = "held-out" if group == "heldout" else group
            result = run_hardware_campaign(sys.argv[1], directory, run, phase=phase)
        result["commands"] = commands
    except Exception as exc:
        result = {"outcome": "failed", "reason": f"{type(exc).__name__}: {exc}", "commands": commands}
    after = source_identity()
    result.update(
        {
            "cohort": "exploratory-development; not prespecified qualification",
            "execution_source_before": before,
            "execution_source_after": after,
            "execution_source_stable": before == after,
            "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
            "python": sys.version,
            "platform": platform.platform(),
            "started_at": started_at,
            "completed_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    (directory / "result.json").write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    print(
        json.dumps(
            {
                "output": str(directory / "result.json"),
                "observations": len(result.get("observations", [])),
                "reason": result.get("reason"),
            }
        )
    )


if __name__ == "__main__":
    main()
