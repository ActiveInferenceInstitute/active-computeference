"""Native request composition through an actual disposable Ethernet topology."""

from .collector import run_request_composition

run_composition = run_request_composition

__all__ = ["run_composition", "run_request_composition"]
