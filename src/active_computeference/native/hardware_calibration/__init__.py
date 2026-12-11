"""Capability-scoped, independently observed virtual hardware campaigns.

The campaign interface deliberately returns observations, not qualification.
Only the common assurance service may admit complete profile obligations.
"""

from .assessment import assess_native
from .campaigns import collect, run_hardware_campaign
from .compositions import assess_composition, collect_composition, run_composition
from .events import hardware_collector_identity, hardware_configuration_identity, hardware_primary_mapping

__all__ = [
    "collect",
    "collect_composition",
    "run_composition",
    "assess_native",
    "assess_composition",
    "run_hardware_campaign",
    "hardware_collector_identity",
    "hardware_configuration_identity",
    "hardware_primary_mapping",
]
