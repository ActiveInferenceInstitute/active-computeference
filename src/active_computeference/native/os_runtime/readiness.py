"""Read the exact local prerequisites for selected language profiles."""

from __future__ import annotations

import hashlib
import shutil
from pathlib import Path

from active_computeference.files import read_project_regular, read_regular

from .official_wasm import ARCHIVE_NAMES, _archive_path, _archive_pins, _read_cached_archive

LANGUAGE_TOOLS = {
    "S01": ("gcc", "clang", "csmith", "alive2-standalone"),
    "S03": ("wasmtime",),
}
MAX_TOOL_BYTES = 256 * 1024**2
MAX_HEADER_BYTES = 1024**2


def csmith_headers(executable: Path) -> dict:
    prefix = executable.resolve(strict=True).parent.parent
    relative = Path("include/csmith-2.3.0")
    include = prefix / relative
    if include.resolve(strict=True) != include or not include.is_dir():
        raise ValueError("the selected Csmith include directory must be ordinary")
    names = sorted(path.name for path in include.glob("*.h"))
    if "csmith.h" not in names or len(names) > 128:
        raise ValueError("the complete bounded Csmith 2.3.0 header inventory is required")
    files = {
        name: hashlib.sha256(read_project_regular(prefix, relative / name, MAX_HEADER_BYTES)).hexdigest()
        for name in names
    }
    if sorted(path.name for path in include.glob("*.h")) != names:
        raise ValueError("the selected Csmith header inventory changed while reading")
    return {"path": str(include), "files": files}


def language_readiness(profile: str) -> dict:
    """Take a pure identity snapshot. Archive acquisition is a separate VM step."""
    tools, archives, failures = {}, {}, []
    for name in LANGUAGE_TOOLS[profile]:
        try:
            selected = shutil.which(name)
            if selected is None:
                raise FileNotFoundError(name)
            path = Path(selected).resolve(strict=True)
            payload = read_regular(path, MAX_TOOL_BYTES)
            if not payload:
                raise ValueError("selected executable is empty")
            tools[name] = {"path": str(path), "sha256": hashlib.sha256(payload).hexdigest(), "bytes": len(payload)}
        except (OSError, ValueError) as error:
            failures.append({"prerequisite": name, "error": type(error).__name__})
    headers = None
    if profile == "S01" and "csmith" in tools:
        try:
            headers = csmith_headers(Path(tools["csmith"]["path"]))
        except (OSError, ValueError) as error:
            failures.append({"prerequisite": "csmith-2.3.0-headers", "error": type(error).__name__})
    if profile == "S03":
        home, pins = Path.home(), _archive_pins()
        for name in ARCHIVE_NAMES:
            try:
                pin = pins[name]
                payload = _read_cached_archive(home, name, pin)
                archives[name] = {
                    "path": str(home / _archive_path(name, pin)),
                    "sha256": pin["sha256"],
                    "bytes": len(payload),
                }
            except (OSError, ValueError) as error:
                failures.append({"prerequisite": name, "error": type(error).__name__})
    return {
        "profile_id": profile,
        "status": "unavailable" if failures else "ready",
        "tools": tools,
        "csmith_headers": headers,
        "archives": archives,
        "failures": failures,
    }
