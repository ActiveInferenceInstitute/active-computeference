"""Generate and check exported schemas against the live shared registry.

No operation, model inference, or empirical workload is executed here.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
from pathlib import Path

from .assurance import NormativeEmpiricalRelation, ProfileAdmission, QualificationPlan
from .campaigns.contracts import (
    CampaignProtocol,
    CaseResult,
    GroupSpec,
    QuerySpec,
    Role,
    Value,
)
from .contracts import RECORD_TYPES
from .evidence_references import ReferenceSet
from .files import read_regular
from .generative.composition import CompositionSpec
from .inference.hmm_probability import HMMCanonicalPosterior
from .operations import REGISTRY
from .paths import project_root
from .trial_evidence import DriftRule, EventBatch, ProjectionMapping, TrialPlan

RECORD_SCHEMAS = {
    **RECORD_TYPES,
    "GenerativeCompositionSpec": CompositionSpec,
    "HMMCanonicalPosterior": HMMCanonicalPosterior,
    "ProfileAdmission": ProfileAdmission,
    "QualificationPlan": QualificationPlan,
    "EventBatch": EventBatch,
    "ProjectionMapping": ProjectionMapping,
    "TrialPlan": TrialPlan,
    "DriftRule": DriftRule,
    "ReferenceSet": ReferenceSet,
    "NormativeEmpiricalRelation": NormativeEmpiricalRelation,
    "LayerCampaignProtocol": CampaignProtocol,
    "NativeCampaignCase": CaseResult,
    "NativeCampaignGroup": GroupSpec,
    "NativeCampaignQuery": QuerySpec,
    "NativeCampaignRole": Role,
    "NativeCampaignValue": Value,
}


def schema_documents() -> dict[str, bytes]:
    """Return deterministic schema bytes and a registry-bound documentation snapshot."""

    def encoded(value):
        return (json.dumps(value, indent=2, allow_nan=False) + "\n").encode()

    documents = {
        "schemas/" + name + ".schema.json": encoded(cls.model_json_schema())
        for name, cls in RECORD_SCHEMAS.items()
    }
    operations = {
        name: {
            "empirical": operation.empirical,
            "parameters": operation.arguments.model_json_schema(),
            "execution_seconds": operation.execution_seconds
            if operation.execution_seconds is not None
            else 1800,
        }
        for name, operation in REGISTRY.items()
    }
    documents["schemas/operations.json"] = encoded(operations)
    snapshot = {
        "schema_version": "1.0.0",
        "kind": "OperationRegistryDocumentationSnapshot",
        "source_path": "src/active_computeference/operations.py",
        "source_sha256": hashlib.sha256(
            read_regular(Path(__file__).with_name("operations.py"), 4 * 1024 * 1024)
        ).hexdigest(),
        "operation_count": len(operations),
        "implementation_sources": {
            "src/active_computeference/" + name: hashlib.sha256(
                read_regular(Path(__file__).parent / name, 4 * 1024 * 1024)
            ).hexdigest()
            for name in (
                "operations.py",
                "operation_contracts.py",
                "operation_models.py",
                "operation_evidence.py",
                "operation_native.py",
                "operation_generative.py",
                "generative/catalog.py",
                "generative/catalog_graph.py",
                "generative/composition.py",
            )
        },
        "scope": "Schemas and metadata inspected on the host; no operation or empirical workload executed. Historical evidence retains its original operation counts.",
        "operations": {
            name: {**value, "description": REGISTRY[name].description} for name, value in operations.items()
        },
    }
    documents["docs/api/operations.json"] = encoded(snapshot)
    return documents


def export_schemas(root: Path | str | None = None, *, check: bool = False) -> dict:
    """Check drift without writes, or atomically refresh generated documents."""
    root = project_root() if root is None else Path(root)
    documents = schema_documents()
    stale = []
    for name, payload in documents.items():
        path = root / name
        if path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
            raise ValueError("schema export refuses symlink paths")
        if path.exists() and read_regular(path, 4 * 1024 * 1024) == payload:
            continue
        stale.append(name)
        if check:
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644
        descriptor, temporary = tempfile.mkstemp(prefix=".schema-", dir=path.parent)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                os.fchmod(stream.fileno(), mode)
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)
    return {
        "status": "stale" if check and stale else "completed",
        "checked": len(documents),
        "changed": stale,
    }
