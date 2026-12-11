"""Native GNN parsing, explicit stack metadata and admitted model compilation."""

from .loader import NotationError, load_model, semantic_projection, sidecar_for
from .transport import admit_compiled_models, revalidate_compiled

__all__ = [
    "NotationError",
    "load_model",
    "semantic_projection",
    "sidecar_for",
    "revalidate_compiled",
    "admit_compiled_models",
]
