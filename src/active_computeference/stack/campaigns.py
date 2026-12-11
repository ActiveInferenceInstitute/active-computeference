"""Executable bounded cross-layer contract campaigns, independent of inference.

These are exact declared transition systems and assertion checks, not empirical
hardware, protocol certification, or timing-calibration results. Deliberate
faults are negative controls selected by the caller, never inferred regressions.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .events import ClockStamp, Event, TypedValue
from .runtime import Boundary, Emission, Runtime, Transition

CAMPAIGNS = ("storage", "request", "dma", "boot", "retry")


@dataclass
class _Builder:
    runtime: Runtime

    def event(
        self,
        parent: Event,
        source: str,
        destination: str,
        kind: str,
        *,
        number: int = 0,
        **payload: TypedValue,
    ) -> Event:
        return Event(
            f"{parent.event_id}/{source}:{number}:{kind}",
            source,
            destination,
            kind,
            parent.transaction_id,
            parent.sequence + number + 1,
            ClockStamp("simulation", 0),
            payload or dict(parent.payload),
            (parent.event_id,),
            self.runtime.epochs[source],
        )

    def wire(self, source: str, destination: str, kinds: tuple[str, ...], *, capacity: int = 4) -> str:
        identity = f"{source}->{destination}"
        self.runtime.connect(Boundary(identity, source, destination, frozenset(kinds), capacity))
        return identity


def _seed(
    runtime: Runtime,
    boundary: str,
    source: str,
    destination: str,
    kind: str,
    payload: dict[str, TypedValue] | None = None,
) -> None:
    runtime.schedule(
        boundary,
        Event(
            "seed:0",
            source,
            destination,
            kind,
            "transaction:0",
            0,
            ClockStamp("simulation", 0),
            payload or {},
        ),
    )


def _storage(fault: str | None, scheduler: str) -> tuple[Runtime, list[dict[str, Any]]]:
    runtime = Runtime(scheduler=scheduler)
    builder = _Builder(runtime)
    chain = ["application", "runtime", "syscall", "filesystem", "block", "device"]
    blob = b"GNN persistent state\x00\xff"
    for index, name in enumerate(chain):

        def handler(
            state: dict[str, Any], event: Event, *, index: int = index, name: str = name
        ) -> tuple[Transition, ...]:
            if name == "application":
                state["acknowledged"] = True
                state["data"] = event.payload["data"].value.hex()
                return (Transition("accept-durable-ack", state),)
            if name == "device":
                data = event.payload["data"].value.hex()
                if event.kind == "write":
                    state["volatile"] = data
                    kind = "flushed" if fault == "early-completion" else "written"
                else:
                    state["durable"] = state["volatile"]
                    kind = "flushed"
                response = builder.event(event, name, "block", kind)
                return (Transition(f"device-{kind}", state, (Emission("device->block", response, 1),)),)
            if name == "block" and event.kind == "written":
                flush = builder.event(event, name, "device", "flush")
                return (
                    Transition(
                        "issue-flush-after-write-completion", state, (Emission("block->device", flush, 1),)
                    ),
                )
            forward = event.kind == "write"
            peer = chain[index + 1] if forward else chain[index - 1]
            kind = "write" if forward else "durable-ack"
            state["data"] = event.payload["data"].value.hex()
            response = builder.event(event, name, peer, kind)
            return (Transition(f"{name}-{kind}", state, (Emission(f"{name}->{peer}", response, 1),)),)

        runtime.component(
            name,
            {"data": "", "acknowledged": False}
            if name == "application"
            else {"volatile": "", "durable": ""}
            if name == "device"
            else {},
            handler,
        )
    for left, right in zip(chain, chain[1:]):
        builder.wire(left, right, ("write", "flush"))
        builder.wire(right, left, ("written", "flushed", "durable-ack"))
    _seed(
        runtime,
        "application->runtime",
        "application",
        "runtime",
        "write",
        {"data": TypedValue("bytes", blob)},
    )
    runtime.run()
    checks = [
        {
            "assertion": "durable acknowledgement follows device flush",
            "passed": not runtime.states["application"]["acknowledged"]
            or runtime.states["device"]["durable"] == blob.hex(),
        },
        {
            "assertion": "exact bytes transferred through every layer",
            "passed": all(runtime.states[name].get("data") == blob.hex() for name in chain[:-1]),
        },
        {
            "assertion": "crash recovery retains only durable state",
            "passed": runtime.states["device"]["durable"] == blob.hex(),
        },
    ]
    return runtime, checks


def _request(fault: str | None, scheduler: str) -> tuple[Runtime, list[dict[str, Any]]]:
    runtime = Runtime(scheduler=scheduler)
    builder = _Builder(runtime)
    chain = ["application", "transport", "kernel", "nic", "network", "server"]
    request = b"GET /state\r\nrequest-id: 0\r\n"
    for index, name in enumerate(chain):

        def handler(
            state: dict[str, Any], event: Event, *, index: int = index, name: str = name
        ) -> tuple[Transition, ...]:
            if name == "application":
                state["response"] = event.payload["data"].value.hex()
                state["correlation"] = event.transaction_id
                return (Transition("receive-correlated-response", state),)
            response = event.kind == "response" or name == "server"
            peer = chain[index - 1] if response else chain[index + 1]
            kind = "response" if response else "request"
            data = b"200 state=42" if name == "server" else event.payload["data"].value
            state["received"] = event.payload["data"].value.hex()
            output = builder.event(event, name, peer, kind, data=TypedValue("bytes", data))
            if fault == "correlation-loss" and name == "server":
                output = Event(
                    output.event_id,
                    output.source,
                    output.destination,
                    output.kind,
                    "wrong-transaction",
                    output.sequence,
                    output.clock,
                    output.payload,
                    output.causal_parents,
                )
            return (Transition(f"forward-{kind}", state, (Emission(f"{name}->{peer}", output, 1),)),)

        runtime.component(name, {}, handler)
    for left, right in zip(chain, chain[1:]):
        builder.wire(left, right, ("request",))
        builder.wire(right, left, ("response",))
    _seed(
        runtime,
        "application->transport",
        "application",
        "transport",
        "request",
        {"data": TypedValue("bytes", request)},
    )
    runtime.run()
    checks = [
        {
            "assertion": "response preserves end-to-end request correlation",
            "passed": runtime.states["application"].get("correlation") == "transaction:0",
        },
        {
            "assertion": "returned application bytes match declared service semantics",
            "passed": runtime.states["application"].get("response") == b"200 state=42".hex(),
        },
        {
            "assertion": "request delivered without byte loss",
            "passed": runtime.states["server"].get("received") == request.hex(),
        },
    ]
    return runtime, checks


def _dma(fault: str | None, scheduler: str) -> tuple[Runtime, list[dict[str, Any]]]:
    runtime = Runtime(scheduler=scheduler)
    builder = _Builder(runtime)

    def cpu(state: dict[str, Any], event: Event) -> tuple[Transition, ...]:
        state["observed"] = event.payload.get("data", TypedValue("bytes", b"")).value.hex()
        return (Transition("consume-after-interrupt", state),)

    def device(state: dict[str, Any], event: Event) -> tuple[Transition, ...]:
        peer = "interrupt" if fault == "interrupt-before-visibility" else "memory"
        kind = "irq" if peer == "interrupt" else "dma-write"
        data = TypedValue("bytes", b"") if peer == "interrupt" else event.payload["data"]
        output = builder.event(event, "device", peer, kind, data=data)
        return (
            Transition(kind, state, (Emission(f"device->{peer}", output, 1),), (("buffer", "device", peer),)),
        )

    def memory(state: dict[str, Any], event: Event) -> tuple[Transition, ...]:
        state["visible"] = event.payload["data"].value.hex()
        output = builder.event(event, "memory", "interrupt", "irq")
        return (
            Transition(
                "publish-before-interrupt",
                state,
                (Emission("memory->interrupt", output, 1),),
                (("buffer", "memory", "interrupt"),),
            ),
        )

    def interrupt(state: dict[str, Any], event: Event) -> tuple[Transition, ...]:
        state["delivered"] = True
        output = builder.event(event, "interrupt", "cpu", "completion")
        return (
            Transition(
                "route-irq",
                state,
                (Emission("interrupt->cpu", output, 1),),
                (("buffer", "interrupt", "cpu"),),
            ),
        )

    for name, state, handler in (
        ("cpu", {}, cpu),
        ("device", {}, device),
        ("memory", {"visible": ""}, memory),
        ("interrupt", {}, interrupt),
    ):
        runtime.component(name, state, handler)
    for left, right, kind in (
        ("cpu", "device", "submit"),
        ("device", "memory", "dma-write"),
        ("device", "interrupt", "irq"),
        ("memory", "interrupt", "irq"),
        ("interrupt", "cpu", "completion"),
    ):
        builder.wire(left, right, (kind,))
    runtime.own("buffer", "device")
    data = b"DMA data visible before completion"
    _seed(runtime, "cpu->device", "cpu", "device", "submit", {"data": TypedValue("bytes", data)})
    runtime.run()
    checks = [
        {
            "assertion": "DMA data visible before interrupt-derived CPU completion",
            "passed": runtime.states["memory"]["visible"] == data.hex()
            and runtime.states["cpu"].get("observed") == data.hex(),
        },
        {
            "assertion": "buffer ownership returns to CPU exactly once",
            "passed": runtime.owners["buffer"] == "cpu",
        },
    ]
    return runtime, checks


def _boot(fault: str | None, scheduler: str) -> tuple[Runtime, list[dict[str, Any]]]:
    runtime = Runtime(scheduler=scheduler)
    builder = _Builder(runtime)
    memory_map = b"ram=0x40000000:0x10000000;reserved=0x40000000:0x10000"
    runtime.component("platform", {}, lambda state, event: (Transition("idle", state),))

    def firmware(state: dict[str, Any], event: Event) -> tuple[Transition, ...]:
        state["boot_services_active"] = False
        output = builder.event(
            event,
            "firmware",
            "os",
            "handoff",
            memory_map=TypedValue("bytes", memory_map),
            boot_services_active=TypedValue("bool", fault == "live-boot-services"),
        )
        return (Transition("exit-boot-services-and-handoff", state, (Emission("firmware->os", output, 1),)),)

    def operating_system(state: dict[str, Any], event: Event) -> tuple[Transition, ...]:
        state["memory_map"] = event.payload["memory_map"].value.hex()
        state["boot_services_active"] = event.payload["boot_services_active"].value
        return (Transition("consume-native-memory-topology", state),)

    runtime.component("firmware", {"boot_services_active": True}, firmware)
    runtime.component("os", {}, operating_system)
    builder.wire("platform", "firmware", ("reset",))
    builder.wire("firmware", "os", ("handoff",))
    _seed(runtime, "platform->firmware", "platform", "firmware", "reset")
    runtime.run()
    return runtime, [
        {
            "assertion": "physical topology preserved at firmware/OS handoff",
            "passed": runtime.states["os"]["memory_map"] == memory_map.hex(),
        },
        {
            "assertion": "boot-service lifetime ended before OS handoff",
            "passed": not runtime.states["os"]["boot_services_active"],
        },
    ]


def _retry(fault: str | None, scheduler: str) -> tuple[Runtime, list[dict[str, Any]]]:
    runtime = Runtime(scheduler=scheduler)
    builder = _Builder(runtime)
    runtime.component("clock", {}, lambda state, event: (Transition("idle", state),))

    def client(state: dict[str, Any], event: Event) -> tuple[Transition, ...]:
        if event.kind == "response":
            state["completed"] = True
            return (Transition("accept-response", state),)
        state["attempts"] += 1
        output = builder.event(event, "client", "service", "request", key=TypedValue("text", "operation:0"))
        return (Transition("bounded-retry", state, (Emission("client->service", output, 1),)),)

    def service(state: dict[str, Any], event: Event) -> tuple[Transition, ...]:
        key = event.payload["key"].value
        if key not in state["seen"] or fault == "missing-idempotency":
            state["effects"] += 1
        state["seen"] = sorted(set(state["seen"] + [key]))
        state["requests"] += 1
        if state["requests"] == 1:
            # Declared message-loss fault after committing the side effect.
            output = builder.event(event, "service", "client", "timeout")
        else:
            output = builder.event(event, "service", "client", "response")
        return (
            Transition(
                "drop-first-reply" if state["requests"] == 1 else "idempotent-response",
                state,
                (Emission("service->client", output, 1),),
            ),
        )

    runtime.component("client", {"attempts": 0, "completed": False}, client)
    runtime.component("service", {"effects": 0, "requests": 0, "seen": []}, service)
    builder.wire("clock", "client", ("start",))
    builder.wire("client", "service", ("request",), capacity=1)
    builder.wire("service", "client", ("timeout", "response"), capacity=1)
    _seed(runtime, "clock->client", "clock", "client", "start")
    runtime.run()
    return runtime, [
        {
            "assertion": "retry preserves one committed side effect",
            "passed": runtime.states["service"]["effects"] == 1,
        },
        {
            "assertion": "declared bounded retry makes progress",
            "passed": runtime.states["client"]["completed"] and runtime.states["client"]["attempts"] == 2,
        },
    ]


_FACTORIES = {"storage": _storage, "request": _request, "dma": _dma, "boot": _boot, "retry": _retry}
_FAULTS = {
    "storage": "early-completion",
    "request": "correlation-loss",
    "dma": "interrupt-before-visibility",
    "boot": "live-boot-services",
    "retry": "missing-idempotency",
}


def run_campaign(
    name: str,
    *,
    negative_control: bool = False,
    fault: str | None = None,
    scheduler: str = "stable-event-id-v1",
) -> dict[str, Any]:
    """Execute one explicitly scoped semantic campaign and return its full trace."""
    if name not in _FACTORIES:
        raise ValueError(f"unknown campaign {name!r}; choose {', '.join(CAMPAIGNS)}")
    if negative_control:
        fault = _FAULTS[name]
    if fault is not None and fault != _FAULTS[name]:
        raise ValueError("fault is not admitted by this campaign")
    runtime, checks = _FACTORIES[name](fault, scheduler)
    passed = all(check["passed"] for check in checks)
    return {
        "schema_version": "1.0",
        "status": "completed",
        "campaign_id": name,
        "evidence_plane": "semantic-test",
        "target_kind": "reference",
        "claim_scope": "bounded declared transition system; no empirical timing or hardware claim",
        "outcome": "passed" if passed else "failed",
        "fault": fault,
        "negative_control": negative_control,
        "regression_adoption": "explicit-campaign-design",
        "assertions": checks,
        "states": runtime.states,
        **runtime.export(),
    }


def run_campaigns(*, include_negative_controls: bool = True) -> dict[str, Any]:
    positive = [run_campaign(name) for name in CAMPAIGNS]
    negative = (
        [run_campaign(name, negative_control=True) for name in CAMPAIGNS] if include_negative_controls else []
    )
    return {
        "schema_version": "1.0",
        "evidence_plane": "semantic-test",
        "campaigns": positive,
        "negative_controls": negative,
        "outcome": "passed"
        if all(x["outcome"] == "passed" for x in positive) and all(x["outcome"] == "failed" for x in negative)
        else "failed",
        "full_stack_qualified": False,
        "limitations": [
            "Finite semantic campaigns are independent of native guest campaigns and empirical qualification."
        ],
    }
