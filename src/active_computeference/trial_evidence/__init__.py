"""Native trial projection, immutable GNN fits, held-out checks and drift actions."""

from .calibration import adjudicate_drift, evaluate_fit, fit_query
from .contracts import DriftRule, EventBatch, ProjectionMapping, TrialPlan, mapping_identity, plan_identity
from .projection import admit_projection, project_batches

__all__ = [
    "EventBatch",
    "ProjectionMapping",
    "TrialPlan",
    "DriftRule",
    "mapping_identity",
    "plan_identity",
    "project_batches",
    "admit_projection",
    "fit_query",
    "evaluate_fit",
    "adjudicate_drift",
]
