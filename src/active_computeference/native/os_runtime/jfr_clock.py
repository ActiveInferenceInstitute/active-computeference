"""Exact same-recording JFR phase attribution, independent of nanoTime."""

from __future__ import annotations

import re
from datetime import datetime, timezone

from active_computeference.native.language_trials import duration_ns


def instant_ns(value: str) -> int:
    matched = re.fullmatch(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?(?:Z|\+00:00)", value)
    if matched is None:
        raise ValueError("JFR clock admission requires explicit UTC with at most9 fractional digits")
    whole = datetime.fromisoformat(matched[1]).replace(tzinfo=timezone.utc)
    seconds = (
        (whole - datetime(1970, 1, 1, tzinfo=timezone.utc)).days * 86400
        + whole.hour * 3600
        + whole.minute * 60
        + whole.second
    )
    return seconds * 10**9 + int((matched[2] or "").ljust(9, "0"))


def measurement_pauses(document: dict) -> dict:
    events = document.get("recording", {}).get("events", [])
    if not isinstance(events, list) or len(events) > 10000:
        raise ValueError("bounded JFR event document required")
    windows, pauses, data_loss = [], [], []
    for event_index, event in enumerate(events):
        value = event.get("values", {})
        if event.get("type") == "computeference.Phase":
            begin = instant_ns(value["startTime"])
            end = begin + duration_ns(value["duration"])
            windows.append({"phase": value["phase"], "begin_jfr_ns": str(begin), "end_jfr_ns": str(end)})
        elif event.get("type") == "jdk.GCPhasePause":
            begin = instant_ns(value["startTime"])
            duration = duration_ns(value["duration"])
            pauses.append(
                {
                    "recording_event_index": event_index,
                    "gc_id": value.get("gcId"),
                    "start_time": value["startTime"],
                    "duration_ns": str(duration),
                    "begin_jfr_ns": str(begin),
                    "end_jfr_ns": str(begin + duration),
                }
            )
        elif event.get("type") == "jdk.DataLoss":
            data_loss.append(value)
    if len(windows) != 3 or [row["phase"] for row in windows] != ["warmup", "measurement", "measurement"]:
        raise ValueError("all three separate JFR phase windows required")
    admitted, excluded = [], []
    for pause in pauses:
        containing = [
            window
            for window in windows
            if int(window["begin_jfr_ns"]) <= int(pause["begin_jfr_ns"])
            and int(pause["end_jfr_ns"]) <= int(window["end_jfr_ns"])
        ]
        if len(containing) == 1 and containing[0]["phase"] == "measurement":
            admitted.append(pause)
        else:
            excluded.append(
                {
                    **pause,
                    "reason": "warmup"
                    if len(containing) == 1
                    else "outside/overlapping/ambiguous phase window",
                }
            )
    return {
        "measurement_gc_pauses": admitted,
        "excluded_gc_pauses": excluded,
        "jfr_phase_windows": windows,
        "data_loss_events": data_loss,
        "loss_contract": "jdk.DataLoss enabled in collector source and retained export; any observed loss prevents complete attribution",
        "clock_contract": "exact integer nanoseconds within JFR recording clock only; System.nanoTime remains separate, never subtracted or affinely mapped",
    }
