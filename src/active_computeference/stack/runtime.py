"""Bounded causal co-simulation with explicit alternatives and replay choices.

This is a declared simulation scheduler, not a physical timing model. Measured
timestamps are preserved, and require an explicit simulation delivery time.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any, Callable

from .events import ContractViolation, Event, rational


@dataclass(frozen=True)
class Boundary:
    boundary_id: str
    source: str
    destination: str
    kinds: frozenset[str]
    capacity: int = 16
    ordering: str = "fifo"
    payload_types: dict[str, tuple[str, int | None, str | None]] = field(default_factory=dict)
    payload_endianness: dict[str, str] = field(default_factory=dict)
    payload_address_spaces: dict[str, str] = field(default_factory=dict)
    payload_alignment: dict[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.boundary_id or not self.source or not self.destination or not self.kinds:
            raise ContractViolation("boundary identities/endpoints/kinds required")
        if (
            type(self.capacity) is not int
            or not 1 <= self.capacity <= 100000
            or self.ordering not in ("fifo", "unordered")
        ):
            raise ContractViolation("bounded queue capacity and declared ordering required")

    def admit(self, event: Event) -> None:
        if (event.source, event.destination) != (
            self.source,
            self.destination,
        ) or event.kind not in self.kinds:
            raise ContractViolation(f"event is not admitted by {self.boundary_id}")
        if self.payload_types and set(event.payload) != set(self.payload_types):
            raise ContractViolation("boundary payload fields differ from schema")
        for key, expected in self.payload_types.items():
            actual = event.payload[key]
            if (actual.kind, actual.width_bits, actual.units) != expected:
                raise ContractViolation(f"payload type/width/unit mismatch: {key}")
        for key, expected in self.payload_endianness.items():
            if key not in event.payload or event.payload[key].endianness != expected:
                raise ContractViolation(f"payload endianness mismatch: {key}")
        for key, expected in self.payload_address_spaces.items():
            if key not in event.payload or event.payload[key].address_space != expected:
                raise ContractViolation(f"payload address space mismatch: {key}")
        for key, alignment in self.payload_alignment.items():
            if (
                type(alignment) is not int
                or alignment <= 0
                or key not in event.payload
                or event.payload[key].kind not in ("uint", "sint")
                or event.payload[key].value % alignment
            ):
                raise ContractViolation(f"payload address alignment mismatch: {key}")


@dataclass(frozen=True)
class Emission:
    boundary_id: str
    event: Event
    delay: Fraction | int | str = 0


@dataclass(frozen=True)
class Transition:
    label: str
    state: dict[str, Any]
    emissions: tuple[Emission, ...] = ()
    ownership: tuple[tuple[str, str, str], ...] = ()  # resource, old owner, new owner


@dataclass(frozen=True)
class Pending:
    token: int
    boundary_id: str
    event: Event
    at: Fraction


Handler = Callable[[dict[str, Any], Event], tuple[Transition, ...]]


class Runtime:
    """Explicit finite transition exploration; no probability assigned to choices."""

    def __init__(
        self,
        *,
        scheduler: str = "stable-event-id-v1",
        max_events: int = 10000,
        max_zero_time_events: int = 1000,
    ):
        if scheduler not in ("stable-event-id-v1", "explicit-choice-v1"):
            raise ContractViolation("unknown scheduler policy")
        if not 1 <= max_events <= 1_000_000 or not 1 <= max_zero_time_events <= max_events:
            raise ContractViolation("invalid runtime event budgets")
        self.scheduler, self.max_events, self.max_zero_time_events = (
            scheduler,
            max_events,
            max_zero_time_events,
        )
        self.boundaries: dict[str, Boundary] = {}
        self.handlers: dict[str, Handler] = {}
        self.states: dict[str, dict[str, Any]] = {}
        self.epochs: dict[str, int] = {}
        self.owners: dict[str, str] = {}
        self.pending: list[Pending] = []
        self.delivered: set[str] = set()
        self.identities: set[str] = set()
        self.trace: list[dict[str, Any]] = []
        self.control_operations: list[dict[str, Any]] = []
        self.cancelled_transactions: set[str] = set()
        self.now = Fraction(0)
        self._next_token = 0
        self._source_sequences: dict[tuple[str, int], int] = {}
        self._zero_time_count = 0

    @staticmethod
    def _copy(state: dict[str, Any]) -> dict[str, Any]:
        # Bounded JSON-compatible states keep replay inspectable and nonexecutable.
        if not isinstance(state, dict):
            raise ContractViolation("component state must be a JSON mapping")

        def validate(value: Any, depth: int = 0) -> None:
            if depth > 64:
                raise ContractViolation("component state nesting exceeds resource budget")
            if type(value) is int and abs(value) > (1 << 53) - 1:
                raise ContractViolation(
                    "large exact state integers require TypedValue.to_dict() lossless encoding"
                )
            if isinstance(value, dict):
                if any(not isinstance(key, str) for key in value):
                    raise ContractViolation("component state keys must be strings")
                for child in value.values():
                    validate(child, depth + 1)
            elif isinstance(value, list):
                for child in value:
                    validate(child, depth + 1)
            elif type(value) not in (str, int, float, bool, type(None)):
                raise ContractViolation("component state requires explicit JSON-compatible value encoding")

        validate(state)
        encoded = json.dumps(state, sort_keys=True, allow_nan=False)
        if len(encoded) > 4 * 1024 * 1024:
            raise ContractViolation("component state exceeds 4 MiB")
        return json.loads(encoded)

    def component(self, component_id: str, state: dict[str, Any], handler: Handler) -> None:
        if not component_id or component_id in self.states:
            raise ContractViolation("component identity already registered or empty")
        self.states[component_id] = self._copy(state)
        self.handlers[component_id] = handler
        self.epochs[component_id] = 0

    def connect(self, boundary: Boundary) -> None:
        if boundary.boundary_id in self.boundaries:
            raise ContractViolation("duplicate boundary identity")
        if boundary.source not in self.states or boundary.destination not in self.states:
            raise ContractViolation("boundary endpoints must be registered")
        self.boundaries[boundary.boundary_id] = boundary

    def own(self, resource: str, component_id: str) -> None:
        if resource in self.owners or component_id not in self.states:
            raise ContractViolation("resource already owned or unknown owner")
        self.owners[resource] = component_id

    def _validate_schedule(
        self,
        boundary_id: str,
        event: Event,
        at: Fraction,
        pending: list[Pending],
        identities: set[str],
        sequences: dict[tuple[str, int], int],
    ) -> None:
        if boundary_id not in self.boundaries:
            raise ContractViolation("unknown boundary")
        boundary = self.boundaries[boundary_id]
        boundary.admit(event)
        if event.event_id in identities:
            raise ContractViolation("duplicate event identity")
        if at < self.now:
            raise ContractViolation("cannot schedule into simulation past")
        if event.epoch != self.epochs[event.source]:
            raise ContractViolation("stale event from an earlier reset epoch")
        if event.transaction_id in self.cancelled_transactions:
            raise ContractViolation("late event belongs to a reset-cancelled transaction")
        if any(parent not in identities for parent in event.causal_parents):
            raise ContractViolation("unknown causal parent")
        if sum(item.boundary_id == boundary_id for item in pending) >= boundary.capacity:
            raise ContractViolation("backpressure: boundary queue is full")
        key = (event.source, event.epoch)
        if event.sequence <= sequences.get(key, -1):
            raise ContractViolation("source-local sequence must strictly increase within epoch")

    def schedule(self, boundary_id: str, event: Event, *, at: Fraction | int | str | None = None) -> None:
        if at is None:
            if event.clock.kind == "empirical" or event.clock.domain != "simulation":
                raise ContractViolation("non-simulation timestamps require explicit simulation delivery time")
            at = event.clock.ticks
        at = rational(at)
        event = Event.from_dict(event.to_dict())
        self._validate_schedule(boundary_id, event, at, self.pending, self.identities, self._source_sequences)
        self.pending.append(Pending(self._next_token, boundary_id, event, at))
        self._next_token += 1
        self.identities.add(event.event_id)
        self._source_sequences[(event.source, event.epoch)] = event.sequence

    def choices(self) -> list[dict[str, Any]]:
        """Return all currently enabled deliveries and their nondeterministic transitions."""
        ready: list[Pending] = []
        for item in self.pending:
            if not all(parent in self.delivered for parent in item.event.causal_parents):
                continue
            boundary = self.boundaries[item.boundary_id]
            if boundary.ordering == "fifo" and any(
                other.boundary_id == item.boundary_id and other.token < item.token for other in self.pending
            ):
                continue
            ready.append(item)
        if not ready:
            return []
        earliest = min(item.at for item in ready)
        selected = sorted(
            (item for item in ready if item.at == earliest),
            key=lambda item: (item.event.event_id, item.token),
        )
        result = []
        for item in selected:
            # A handler only receives a copied local state, not mutable runtime state.
            alternatives = self.handlers[item.event.destination](
                self._copy(self.states[item.event.destination]), item.event
            )
            if (
                not isinstance(alternatives, tuple)
                or not alternatives
                or len(alternatives) > 1024
                or any(not isinstance(t, Transition) for t in alternatives)
            ):
                raise ContractViolation("handler must return 1..1024 explicit Transition alternatives")
            labels = [transition.label for transition in alternatives]
            if len(set(labels)) != len(labels) or any(not label for label in labels):
                raise ContractViolation("transition labels must be unique and nonempty")
            for transition in alternatives:
                result.append(
                    {
                        "token": item.token,
                        "event_id": item.event.event_id,
                        "at": str(max(item.at, self.now)),
                        "alternative": transition.label,
                    }
                )
        return result

    def step(self, choice: dict[str, Any] | None = None) -> dict[str, Any]:
        if len(self.trace) >= self.max_events:
            raise ContractViolation("runtime event budget exhausted; progress remains unverified")
        choices = self.choices()
        if not choices:
            raise ContractViolation("causal/queue deadlock" if self.pending else "no pending event")
        if choice is None:
            if self.scheduler == "explicit-choice-v1" and len(choices) > 1:
                raise ContractViolation("nondeterministic choice requires an explicit selection")
            choice = choices[0]
        if choice not in choices:
            raise ContractViolation("choice is not currently enabled")
        item = next(p for p in self.pending if p.token == choice["token"])
        transitions = self.handlers[item.event.destination](
            self._copy(self.states[item.event.destination]), item.event
        )
        transition = next(t for t in transitions if t.label == choice["alternative"])
        state = self._copy(transition.state)
        now = max(self.now, item.at)
        zero_count = self._zero_time_count + 1 if now == self.now else 1
        if zero_count > self.max_zero_time_events:
            raise ContractViolation("unbounded zero-time event chain or exhausted microstep budget")
        owners = self.owners.copy()
        for resource, old_owner, new_owner in transition.ownership:
            if (
                owners.get(resource) != old_owner
                or new_owner not in self.states
                or old_owner != item.event.destination
            ):
                raise ContractViolation("unauthorized resource ownership transfer")
            owners[resource] = new_owner
        pending = [p for p in self.pending if p.token != item.token]
        identities = self.identities.copy()
        sequences = self._source_sequences.copy()
        new_items = []
        for index, emission in enumerate(transition.emissions):
            delay = rational(emission.delay)
            if (
                delay < 0
                or emission.event.source != item.event.destination
                or item.event.event_id not in emission.event.causal_parents
            ):
                raise ContractViolation(
                    "emission requires nonnegative delay, local source, and consumed causal parent"
                )
            at = now + delay
            self._validate_schedule(
                emission.boundary_id, emission.event, at, pending + new_items, identities, sequences
            )
            identities.add(emission.event.event_id)
            sequences[(emission.event.source, emission.event.epoch)] = emission.event.sequence
            new_items.append(Pending(self._next_token + index, emission.boundary_id, emission.event, at))
        # Commit only after every state/ownership/emission check succeeds.
        self.states[item.event.destination] = state
        self.owners = owners
        self.pending = pending + new_items
        self.identities = identities
        self._source_sequences = sequences
        self._next_token += len(new_items)
        self.delivered.add(item.event.event_id)
        self.now, self._zero_time_count = now, zero_count
        record = {
            "step": len(self.trace),
            "scheduler": self.scheduler,
            "choice": dict(choice),
            "event": item.event.to_dict(),
            "state_after": state,
            "owners": dict(sorted(self.owners.items())),
        }
        self.trace.append(record)
        return record

    def run(self, *, choices: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        if choices is not None:
            for choice in choices:
                self.step(choice)
            if self.pending:
                raise ContractViolation("replay choices ended before all queued events were delivered")
        else:
            while self.pending:
                self.step()
        return self.trace

    def reset(self, component_id: str, state: dict[str, Any], *, cancel_pending: bool = False) -> None:
        if component_id not in self.states:
            raise ContractViolation("unknown reset component")
        affected = [p for p in self.pending if component_id in (p.event.source, p.event.destination)]
        if affected and not cancel_pending:
            raise ContractViolation("reset with outstanding I/O requires an explicit cancellation policy")
        state = self._copy(state)
        if affected:
            canceled = {p.event.event_id for p in affected}
            # Descendants cannot be quietly left waiting forever for canceled parents.
            if any(canceled.intersection(p.event.causal_parents) and p not in affected for p in self.pending):
                raise ContractViolation("reset would orphan a pending causal descendant")
            self.pending = [p for p in self.pending if p not in affected]
            self.cancelled_transactions.update(p.event.transaction_id for p in affected)
        self.states[component_id] = state
        self.epochs[component_id] += 1
        self.control_operations.append(
            {
                "operation": "reset",
                "after_step": len(self.trace),
                "component_id": component_id,
                "state": state,
                "cancel_pending": cancel_pending,
                "cancelled_event_ids": [p.event.event_id for p in affected],
                "new_epoch": self.epochs[component_id],
            }
        )

    def replay(self, reference: dict[str, Any]) -> dict[str, Any]:
        """Replay a source-identical initialized topology and compare each observable."""
        if reference.get("scheduler") != self.scheduler or self.trace or self.control_operations:
            raise ContractViolation("replay requires an unused runtime with the recorded scheduler")
        controls = list(reference.get("control_operations", []))
        for index in range(len(reference.get("trace", [])) + 1):
            for operation in [control for control in controls if control["after_step"] == index]:
                self.reset(
                    operation["component_id"], operation["state"], cancel_pending=operation["cancel_pending"]
                )
            if index < len(reference["trace"]):
                record = self.step(reference["trace"][index]["choice"])
                if record != reference["trace"][index]:
                    raise ContractViolation(f"replay observable mismatch at step {index}")
        result = self.export()
        if result != reference:
            raise ContractViolation("replay final state, controls, or trace digest mismatch")
        return result

    def export(self) -> dict[str, Any]:
        trace = self.trace
        digest = hashlib.sha256(
            json.dumps(
                {"trace": trace, "control_operations": self.control_operations},
                sort_keys=True,
                separators=(",", ":"),
            ).encode()
        ).hexdigest()
        return {
            "schema_version": "1.0",
            "evidence_plane": "semantic-test",
            "scheduler": self.scheduler,
            "timing_claim": "declared simulation ticks only",
            "trace": trace,
            "control_operations": self.control_operations,
            "trace_sha256": digest,
            "complete": not self.pending,
            "pending": len(self.pending),
        }
