"""Bounded JSON-only profile readers. No pickle, execution or inferred timings."""

import json
import math
import statistics


def summarize_timings(samples: list[dict]) -> dict:
    if not samples or len(samples) > 15:
        raise ValueError("timing summaries require 1..15 raw samples")
    for sample in samples:
        if set(sample) != {"iterations", "wall_ns", "process_cpu_ns"} or any(
            type(value) is not int or value <= 0 for value in sample.values()
        ):
            raise ValueError("timing samples require positive exact integer counts and nanoseconds")
    values = [s["wall_ns"] / s["iterations"] for s in samples]
    median = statistics.median(values)
    return {
        "repetitions": len(values),
        "unit": "ns/workload-invocation",
        "median": median,
        "minimum": min(values),
        "maximum": max(values),
        "median_absolute_deviation": statistics.median(abs(x - median) for x in values),
        "interval_kind": "observed range; no population confidence interval claimed",
    }


def sampling_summary(payload: str) -> dict:
    if len(payload.encode()) > 16_000_000:
        raise ValueError("sampler JSONL exceeds 16 MB")
    rows = [json.loads(line) for line in payload.splitlines() if line.strip()]
    if not rows or any(not isinstance(row, dict) for row in rows):
        raise ValueError("sampler records must be JSON objects")
    if not rows or len(rows) > 100000 or rows[0].get("type") != "meta" or rows[-1].get("type") != "end":
        raise ValueError("sampler stream lacks complete meta/end boundaries")
    run_id = rows[0].get("run_id")
    if (
        not isinstance(run_id, str)
        or not run_id
        or any(
            type(r.get("v")) is not int
            or r["v"] != 0
            or r.get("run_id") != run_id
            or not isinstance(r.get("type"), str)
            for r in rows
        )
    ):
        raise ValueError("sampler schema or run identity mismatch")
    if sum(r.get("type") == "meta" for r in rows) != 1 or sum(r.get("type") == "end" for r in rows) != 1:
        raise ValueError("sampler boundaries must be unique")
    strings, frames, entries = {}, {}, {}

    def identifier(value):
        if type(value) is not int or value < 0:
            raise ValueError("sampler IDs/counts must be nonnegative exact integers")
        return value

    def table(row, field):
        items = row.get(field)
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            raise ValueError("sampler tables require arrays of objects")
        return items

    total = identifier(rows[-1].get("samples_total"))
    for row in rows:
        if row["type"] == "string_table":
            for item in table(row, "strings"):
                key = identifier(item.get("str_id"))
                if key in strings or not isinstance(item.get("value"), str):
                    raise ValueError("duplicate/invalid sampler string")
                strings[key] = item["value"]
        elif row["type"] == "frame_table":
            for item in table(row, "frames"):
                key = identifier(item.get("frame_id"))
                for field in ("path_str_id", "func_str_id"):
                    identifier(item.get(field))
                if type(item.get("line")) is not int or item["line"] < -1:
                    raise ValueError("sampler source line must be exact; -1/0 retain unavailable locations")
                if key in frames:
                    raise ValueError("duplicate sampler frame")
                frames[key] = item
        elif row["type"] == "agg":
            if (
                row.get("kind") != "frame"
                or row.get("scope") != "final"
                or identifier(row.get("samples_total")) != total
            ):
                raise ValueError("unsupported sampler aggregate or denominator mismatch")
            for item in table(row, "entries"):
                key = identifier(item.get("frame_id"))
                own, cumulative = identifier(item.get("self")), identifier(item.get("cumulative"))
                if key in entries or not own <= cumulative <= total:
                    raise ValueError("duplicate or inconsistent sampler counts")
                entries[key] = item
        # Unknown record types/fields are ignored according to CPython's v0 contract.
    if set(entries) != set(frames) or sum(e["self"] for e in entries.values()) != total:
        raise ValueError("sampler frame coverage or leaf counts are inconsistent")
    result = []
    for key, entry in entries.items():
        frame = frames[key]
        try:
            path, function = strings[frame["path_str_id"]], strings[frame["func_str_id"]]
        except KeyError as error:
            raise ValueError("sampler frame references an unknown string") from error
        result.append(
            {
                "file": path,
                "function": function,
                "line": frame["line"],
                "source_location_available": frame["line"] > 0,
                "self_samples": entry["self"],
                "cumulative_samples": entry["cumulative"],
                "self_fraction": entry["self"] / total if total else None,
            }
        )
    interval = rows[0].get("sample_interval_usec")
    if type(interval) is not int or interval < 1 or not math.isfinite(interval):
        raise ValueError("sampler interval missing or invalid")
    return {
        "complete": True,
        "samples_total": total,
        "mode": rows[0].get("mode"),
        "requested_interval_us": interval,
        "frames": sorted(result, key=lambda r: (-r["self_samples"], r["file"], r["line"])),
        "interpretation": "observed stack counts; requested frequency is not achieved frequency; cumulative counts overlap",
    }
