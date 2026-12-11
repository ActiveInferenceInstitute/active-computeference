"""Typed causal event envelopes; measured clocks never imply causal order."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from fractions import Fraction
from typing import Any, Literal


class ContractViolation(ValueError):
    """A boundary, state, ownership or clock contract was violated."""


def rational(value: Any) -> Fraction:
    result = None
    if isinstance(value, Fraction):
        result = value
    elif type(value) is int:
        result = Fraction(value)
    elif isinstance(value, str):
        if len(value) > 1300 or not re.fullmatch(r"[+-]?\d+(?:/\d+)?", value):
            raise ContractViolation("bounded integer or rational string required")
        try:
            result = Fraction(value)
        except ZeroDivisionError as error:
            raise ContractViolation("rational denominator cannot be zero") from error
    elif isinstance(value, dict) and set(value) == {"numerator", "denominator"}:
        if type(value["numerator"]) is not int or type(value["denominator"]) is not int:
            raise ContractViolation("rational numerator/denominator must be integers")
        if value["denominator"] == 0:
            raise ContractViolation("rational denominator cannot be zero")
        result = Fraction(value["numerator"], value["denominator"])
    if result is None:
        raise ContractViolation("use an exact integer or rational string, never a binary64 timestamp")
    if result.numerator.bit_length() > 4096 or result.denominator.bit_length() > 4096:
        raise ContractViolation("rational exceeds exact-number resource budget")
    return result


@dataclass(frozen=True)
class TypedValue:
    kind: Literal["uint", "sint", "bytes", "bool", "text", "rational"]
    value: Any
    width_bits: int | None = None
    units: str | None = None
    address_space: str | None = None
    endianness: Literal["little", "big"] | None = None

    def __post_init__(self) -> None:
        if self.kind in ("uint", "sint"):
            if type(self.width_bits) is not int or not 1 <= self.width_bits <= 4096:
                raise ContractViolation("integer width must be 1..4096 bits")
            if type(self.value) is not int:
                raise ContractViolation("exact integer payload required")
            lower, upper = (
                (0, (1 << self.width_bits) - 1)
                if self.kind == "uint"
                else (-(1 << (self.width_bits - 1)), (1 << (self.width_bits - 1)) - 1)
            )
            if not lower <= self.value <= upper:
                raise ContractViolation("integer outside declared width")
        elif self.kind == "bytes":
            if not isinstance(self.value, bytes) or len(self.value) > 4 * 1024 * 1024:
                raise ContractViolation("bytes payload required")
        elif self.kind == "bool":
            if type(self.value) is not bool:
                raise ContractViolation("boolean payload required")
        elif self.kind == "text":
            if not isinstance(self.value, str) or len(self.value) > 1024 * 1024:
                raise ContractViolation("text payload required")
        elif self.kind == "rational":
            rational(self.value)
        else:
            raise ContractViolation(f"unknown payload kind: {self.kind}")
        if self.endianness is not None and self.endianness not in ("little", "big"):
            raise ContractViolation("unknown endianness")

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        if self.kind in ("uint", "sint"):
            result["value"] = str(self.value)  # JSON/JavaScript consumers cannot round large integers.
        elif self.kind == "bytes":
            result["value"] = self.value.hex()
        elif self.kind == "rational":
            value = rational(self.value)
            result["value"] = {"numerator": value.numerator, "denominator": value.denominator}
        return result

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TypedValue":
        record = dict(data)
        if record.get("kind") in ("uint", "sint"):
            if not isinstance(record.get("value"), str) or len(record["value"]) > 1300:
                raise ContractViolation("wire integers must be bounded decimal strings")
            record["value"] = int(record["value"])
        elif record.get("kind") == "bytes":
            record["value"] = bytes.fromhex(record["value"])
        return cls(**record)


@dataclass(frozen=True)
class ClockStamp:
    domain: str
    ticks: Fraction | int | str
    uncertainty: Fraction | int | str = 0
    kind: Literal["simulation", "logical", "instruction", "empirical"] = "simulation"

    def __post_init__(self) -> None:
        if not self.domain or self.kind not in ("simulation", "logical", "instruction", "empirical"):
            raise ContractViolation("clock domain and supported clock kind required")
        object.__setattr__(self, "ticks", rational(self.ticks))
        object.__setattr__(self, "uncertainty", rational(self.uncertainty))
        if self.uncertainty < 0:
            raise ContractViolation("negative clock uncertainty")

    def to_dict(self) -> dict[str, Any]:
        return {
            "domain": self.domain,
            "ticks": str(self.ticks),
            "uncertainty": str(self.uncertainty),
            "kind": self.kind,
        }


@dataclass(frozen=True)
class ClockMap:
    source: str
    destination: str
    scale: Fraction | int | str
    offset: Fraction | int | str = 0
    uncertainty: Fraction | int | str = 0

    def __post_init__(self) -> None:
        for key in ("scale", "offset", "uncertainty"):
            object.__setattr__(self, key, rational(getattr(self, key)))
        if self.scale <= 0 or self.uncertainty < 0 or not self.source or not self.destination:
            raise ContractViolation("invalid clock mapping")

    def apply(self, stamp: ClockStamp) -> ClockStamp:
        if stamp.domain != self.source:
            raise ContractViolation("clock-map source mismatch")
        return ClockStamp(
            self.destination,
            stamp.ticks * self.scale + self.offset,
            stamp.uncertainty * abs(self.scale) + self.uncertainty,
            stamp.kind,
        )


def certainly_before(left: ClockStamp, right: ClockStamp, mapping: ClockMap | None = None) -> bool | None:
    """Three-valued measured ordering; this does not assert causal dependence."""
    if mapping is not None:
        left = mapping.apply(left)
    if left.domain != right.domain:
        return None
    if left.ticks + left.uncertainty < right.ticks - right.uncertainty:
        return True
    if left.ticks - left.uncertainty >= right.ticks + right.uncertainty:
        return False
    return None


@dataclass(frozen=True)
class Event:
    event_id: str
    source: str
    destination: str
    kind: str
    transaction_id: str
    sequence: int
    clock: ClockStamp
    payload: dict[str, TypedValue] = field(default_factory=dict)
    causal_parents: tuple[str, ...] = ()
    epoch: int = 0
    outcome: str | None = None

    def __post_init__(self) -> None:
        if any(
            not isinstance(x, str) or not x or len(x) > 256
            for x in (self.event_id, self.source, self.destination, self.kind, self.transaction_id)
        ):
            raise ContractViolation("bounded event identity/source/destination/kind/transaction required")
        if (
            type(self.sequence) is not int
            or self.sequence < 0
            or type(self.epoch) is not int
            or self.epoch < 0
        ):
            raise ContractViolation("event sequence and reset epoch must be nonnegative integers")
        if len(self.payload) > 256 or any(
            not isinstance(k, str) or not isinstance(v, TypedValue) for k, v in self.payload.items()
        ):
            raise ContractViolation("bounded typed event payload required")
        if (
            len(self.causal_parents) > 1024
            or any(
                not isinstance(parent, str) or not parent or len(parent) > 256
                for parent in self.causal_parents
            )
            or len(set(self.causal_parents)) != len(self.causal_parents)
            or self.event_id in self.causal_parents
        ):
            raise ContractViolation("invalid causal parent identities")

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "source": self.source,
            "destination": self.destination,
            "kind": self.kind,
            "transaction_id": self.transaction_id,
            "sequence": self.sequence,
            "clock": self.clock.to_dict(),
            "payload": {k: v.to_dict() for k, v in self.payload.items()},
            "causal_parents": list(self.causal_parents),
            "epoch": self.epoch,
            "outcome": self.outcome,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Event":
        record = dict(data)
        record["clock"] = ClockStamp(**record["clock"])
        record["payload"] = {
            key: TypedValue.from_dict(value) for key, value in record.get("payload", {}).items()
        }
        record["causal_parents"] = tuple(record.get("causal_parents", ()))
        return cls(**record)
