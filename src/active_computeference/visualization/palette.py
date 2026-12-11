"""Publication colors shared by portable views and scientific vector figures.

Color is redundant with labels, line styles and shape. It never declares that
a model or profile is qualified. Historical frozen images retain their bytes.
This module has no optional visualization dependency or import-time file I/O.
"""

from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path

STYLE_VERSION = "active-computeference.publication-style.v1"
PALETTE = {
    "ink": "#111111",
    "paper": "#FFFFFF",
    "red": "#B4232A",
    "gray": "#626262",
    "line": "#C9C9C9",
    "pale": "#F4F4F4",
    "light": "#FAFAFA",
    "unknown": "#E1E1E1",
    "warm": "#FFF4CC",
    "yellow": "#E2C44A",
    "amber": "#806300",
    "green": "#27613B",
    # Compatibility names retain existing renderer APIs. Red is the common
    # emphasis/link color; mint is neutral light ink on a black panel.
    "teal": "#B4232A",
    "mint": "#D4D4D4",
}
SEQUENTIAL_COLORS = ("#FFFFFF", "#E1E1E1", "#E8BCBE", "#B4232A", "#521015")
EDGE_STYLES = {
    "prior-shape": {"color": "#626262", "linestyle": "-"},
    "regime-condition": {"color": "#111111", "linestyle": ":"},
    "Bernoulli-likelihood": {"color": "#B4232A", "linestyle": "-"},
    "conditioned-context": {"color": "#111111", "linestyle": "-"},
    "Dirac-identity": {"color": "#626262", "linestyle": "--"},
}


def source_identity():
    """Bind the actual tiny style source; do not call it scientific evidence."""
    path = Path(__file__)
    for parent in (path, *path.parents):
        if parent.is_symlink():
            raise ValueError("publication style source cannot contain a link")
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size > 32768:
            raise ValueError("publication style must be a bounded regular file")
        raw = stream.read(32769)
        after = os.fstat(stream.fileno())

    def signature(value):
        return (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns, value.st_ctime_ns)

    if len(raw) != before.st_size or len(raw) > 32768 or signature(before) != signature(after):
        raise ValueError("publication style source changed during read")
    if signature(path.stat()) != signature(before):
        raise ValueError("publication style source name changed during read")
    return {
        "path": "src/active_computeference/visualization/palette.py",
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
        "style_version": STYLE_VERSION,
        "palette": dict(PALETTE),
        "color_scope": "Presentation only; typed labels and line styles carry meaning.",
    }
