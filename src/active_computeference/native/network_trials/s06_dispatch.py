"""One-use package dispatch for the independently authorized VM phase."""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from active_computeference.store import digest


@dataclass(frozen=True)
class _Dispatch:
    group: str
    boot_id: str
    source_sha256: str
    plan_sha256: str


_ACTIVE: ContextVar[_Dispatch | None] = ContextVar("s06_native_dispatch", default=None)
_CONTROLLER: ContextVar[bool] = ContextVar("s06_native_phase_controller", default=False)


@contextmanager
def phase_controller():
    if _CONTROLLER.get():
        raise ValueError("S06 v2 native phase controllers cannot be nested")
    token = _CONTROLLER.set(True)
    try:
        yield
    finally:
        _CONTROLLER.reset(token)


def controller_active():
    return _CONTROLLER.get()


@contextmanager
def driver_group(group, grant):
    """Scope dispatch to a single group in the driver's already authorized phase."""
    from .s06_protocol import GROUP_PHASE

    if _ACTIVE.get() is not None or GROUP_PHASE.get(group) != grant["phase"]:
        raise ValueError("S06 v2 dispatch must select one group in the authorized phase")
    token = _ACTIVE.set(_Dispatch(group, grant["boot_id"], grant["source_sha256"], grant["plan_sha256"]))
    try:
        yield
        if _ACTIVE.get() is not None:
            raise ValueError("S06 v2 collector did not consume the authorized group")
    finally:
        _ACTIVE.reset(token)


def require_group(group):
    permit = _ACTIVE.get()
    if permit is None or permit.group != group:
        raise ValueError("S06 v2 native collection requires one authorized driver group")
    return permit


def consume(permit, plan, source_sha256):
    """Consume the live capability before creating native scratch or launching a helper."""
    if (
        _ACTIVE.get() is not permit
        or plan is None
        or plan["boot_id"] != permit.boot_id
        or digest(plan) != permit.plan_sha256
        or source_sha256 != permit.source_sha256
    ):
        raise ValueError("S06 v2 native dispatch differs from the authorized boot, plan or source")
    _ACTIVE.set(None)
