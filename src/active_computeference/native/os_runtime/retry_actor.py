"""Fixed native JVM HTTP actor for request-correlated cross-layer campaigns."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import time
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from active_computeference.lab import is_guest
from active_computeference.native.language_trials import duration_ns
from active_computeference.paths import project_root

from .jfr_clock import instant_ns


def checksum(operation: str) -> int:
    if operation not in {"work", "gc"}:
        raise ValueError("fixed work/gc operation required")
    return 500000 * 499999 // 2 + (63 if operation == "gc" else 0)


@dataclass
class Actor:
    process: subprocess.Popen
    port: int
    directory: Path
    source_sha256: str
    launch_receipt: dict

    def request(self, request_id: str, operation: str, *, timeout: float = 3.0) -> dict:
        if (
            not is_guest()
            or str(uuid.UUID(request_id)) != request_id
            or operation not in {"work", "gc"}
            or not 0.001 <= timeout <= 5
        ):
            raise ValueError("fixed bounded guest actor request required")
        url = (
            "http://127.0.0.1:"
            + str(self.port)
            + "/work?"
            + urllib.parse.urlencode({"request_id": request_id, "op": operation})
        )
        begin = time.monotonic_ns()
        try:
            with urllib.request.urlopen(
                urllib.request.Request(url, data=b"", method="POST"), timeout=timeout
            ) as response:
                raw = response.read(4097)
                if len(raw) > 4096:
                    raise ValueError("actor response exceeds budget")
                value = json.loads(raw)
                if (
                    set(value) != {"request_id", "op", "checksum", "begin_ns", "end_ns"}
                    or value["request_id"] != request_id
                    or value["op"] != operation
                ):
                    raise ValueError("actor response correlation/schema mismatch")
                if any(
                    not isinstance(value[key], str) or not re.fullmatch(r"[0-9]{1,20}", value[key])
                    for key in ("checksum", "begin_ns", "end_ns")
                ) or int(value["end_ns"]) < int(value["begin_ns"]):
                    raise ValueError("actor exact integer/clock contract violated")
                return {
                    "status": "completed",
                    "response": value,
                    "reference_checksum": str(checksum(operation)),
                    "checksum_equal": int(value["checksum"]) == checksum(operation),
                    "outer_begin_ns": str(begin),
                    "outer_end_ns": str(time.monotonic_ns()),
                    "clock_contract": "within-JVM nanoTime and outer process brackets separate; no cross-clock subtraction",
                }
        except (OSError, ValueError) as error:
            return {
                "status": "timed-out" if isinstance(error, TimeoutError) else "failed",
                "request_id": request_id,
                "operation": operation,
                "error": type(error).__name__ + ": " + str(error),
                "outer_begin_ns": str(begin),
                "outer_end_ns": str(time.monotonic_ns()),
            }

    def finish(self, run: Callable) -> dict:
        graceful = None
        if self.process.poll() is None:
            try:
                url = "http://127.0.0.1:" + str(self.port) + "/finish"
                with urllib.request.urlopen(
                    urllib.request.Request(url, data=b"", method="POST"), timeout=5
                ) as response:
                    graceful = {"status": response.status, "body": response.read(1025).decode()}
            except OSError as error:
                graceful = {"error": type(error).__name__ + ": " + str(error)}
                os.killpg(self.process.pid, signal.SIGTERM)
        try:
            self.process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            os.killpg(self.process.pid, signal.SIGKILL)
            self.process.wait(timeout=2)
        recording = self.directory / "actor.jfr"
        exported = (
            run(
                [
                    shutil.which("jfr") or "/unavailable/jfr",
                    "print",
                    "--json",
                    "--events",
                    "computeference.RequestSpan,jdk.GCPhasePause,jdk.GarbageCollection,jdk.DataLoss",
                    str(recording),
                ],
                timeout=20,
            )
            if recording.is_file()
            else None
        )
        parsed = (
            parse_recording(json.loads(exported["stdout"]))
            if exported and exported.get("returncode") == 0
            else None
        )
        return {
            "launch": self.launch_receipt,
            "graceful_finish": graceful,
            "source_sha256": self.source_sha256,
            "process_returncode": self.process.returncode,
            "cleanup_confirmed": self.process.poll() is not None,
            "jfr_export": exported,
            "observations": parsed,
            "raw_recording": {
                "path": str(recording),
                "bytes": recording.stat().st_size,
                "sha256": hashlib.sha256(recording.read_bytes()).hexdigest(),
            }
            if recording.is_file()
            else None,
            "stdout": (self.directory / "actor.log").read_text(),
        }


def launch(directory: Path, run: Callable) -> Actor:
    if not is_guest():
        raise RuntimeError("native JVM actor requires dedicated VM")
    directory.mkdir(mode=0o700, parents=True, exist_ok=False)
    source = project_root() / "lab/native-assets/retry-jvm/Actor.java"
    body = source.read_bytes()
    (directory / "Actor.java").write_bytes(body)
    java, javac = shutil.which("java"), shutil.which("javac")
    if java is None or javac is None:
        raise RuntimeError("OpenJDK25 unavailable")
    version = run([java, "-version"], timeout=5)
    if re.search(r'version "25(?:\.|\")', version.get("stderr", "")) is None:
        raise RuntimeError("selected OpenJDK25 identity absent")
    built = run([javac, "--add-modules", "jdk.httpserver", str(directory / "Actor.java")], timeout=20)
    if built.get("returncode") != 0:
        raise RuntimeError("fixed actor compilation failed")
    argv = [
        java,
        "-Xms32m",
        "-Xmx32m",
        "-XX:+UseG1GC",
        "--add-modules",
        "jdk.httpserver",
        "-cp",
        str(directory),
        "Actor",
        str(directory / "actor.jfr"),
    ]
    with (directory / "actor.log").open("xb") as log:
        process = subprocess.Popen(
            argv, stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True
        )
    deadline = time.monotonic() + 15
    while process.poll() is None and time.monotonic() < deadline:
        text = (directory / "actor.log").read_text()
        matched = re.search(r"^ACTOR_READY=(\{[^\n]+\})$", text, re.M)
        if matched:
            ready = json.loads(matched[1])
            if type(ready.get("port")) is int and 1024 <= ready["port"] <= 65535:
                return Actor(
                    process,
                    ready["port"],
                    directory,
                    hashlib.sha256(body).hexdigest(),
                    {
                        "argv": argv,
                        "version": version,
                        "build": built,
                        "ready": ready,
                        "scope": "fixed local computation actor; standalone launch never qualifies composition",
                    },
                )
        time.sleep(0.02)
    if process.poll() is None:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=2)
    raise RuntimeError("fixed actor did not reach bounded ready state; raw log retained")


def parse_recording(document: dict) -> dict:
    events = document.get("recording", {}).get("events", [])
    if not isinstance(events, list) or len(events) > 20000:
        raise ValueError("bounded actor JFR event document required")
    requests, pauses, losses = [], [], []
    for event in events:
        value = event.get("values", {})
        if event.get("type") == "computeference.RequestSpan":
            begin = instant_ns(value["startTime"])
            operation = value["operation"]
            request = str(uuid.UUID(value["requestId"]))
            if (
                operation not in {"work", "gc"}
                or type(value.get("checksum")) is not int
                or type(value.get("beginNs")) is not int
                or type(value.get("endNs")) is not int
                or value["endNs"] < value["beginNs"]
            ):
                raise ValueError("actor request clock/checksum contract violated")
            requests.append(
                {
                    "request_id": request,
                    "operation": operation,
                    "checksum": str(value["checksum"]),
                    "reference_checksum": str(checksum(operation)),
                    "begin_ns": str(value["beginNs"]),
                    "end_ns": str(value["endNs"]),
                    "jfr_begin_ns": str(begin),
                    "jfr_end_ns": str(begin + duration_ns(value["duration"])),
                }
            )
        elif event.get("type") == "jdk.GCPhasePause":
            begin = instant_ns(value["startTime"])
            pauses.append(
                {
                    "gc_id": value.get("gcId"),
                    "begin_jfr_ns": str(begin),
                    "end_jfr_ns": str(begin + duration_ns(value["duration"])),
                    "duration_ns": str(duration_ns(value["duration"])),
                }
            )
        elif event.get("type") == "jdk.DataLoss":
            losses.append(value)
    for request in requests:
        request["intersecting_gc_pauses"] = [
            pause
            for pause in pauses
            if int(pause["begin_jfr_ns"]) < int(request["jfr_end_ns"])
            and int(pause["end_jfr_ns"]) > int(request["jfr_begin_ns"])
        ]
    return {
        "requests": requests,
        "gc_pauses": pauses,
        "data_loss_events": losses,
        "clock_contract": "GC/request intersection uses only exact JFR recording timestamps; JVM nanoTime and outer request clocks remain separate",
        "warmup": "completed before recording/server start; no warmup pause is manufactured as a request pause",
    }
