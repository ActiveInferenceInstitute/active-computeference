"""Pure hardware campaign contracts and exact observation comparisons."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

PROFILES = frozenset({"H01", "H02", "H03", "H04", "H05", "H06", "H07", "H08", "S15"})
PARTITIONS = ("fit", "validation", "held-out")
U64 = (1 << 64) - 1


def digest(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError("evidence identity requires a regular, non-symlink file")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def exact_words(text: str, count: int) -> list[int]:
    """Admit fixed-width hex words without float conversion or loose matching."""
    if not isinstance(text, str) or len(text) > 65536 or not 0 < count <= 256:
        raise ValueError("invalid architectural transcript bounds")
    if not re.fullmatch(r"(?:[0-9a-f]{16}\n){" + str(count) + r"}", text):
        raise ValueError("architectural transcript is incomplete or malformed")
    return [int(word, 16) for word in text.splitlines()]


def integer_reference(a: int, b: int) -> list[int]:
    """Independent unsigned64 arithmetic/branch/little-endian byte reference.

    These mathematical values are independent of the emitted instruction text.
    The sixth value is sign-extension of the low stored byte, not Python's
    unbounded signed arithmetic accidentally leaking into the target width.
    """
    if any(type(value) is not int or not 0 <= value <= U64 for value in (a, b)):
        raise ValueError("operands must be exact unsigned64 integers")
    total = (a + b) & U64
    signed_a = a - (1 << 64) if a >> 63 else a
    signed_b = b - (1 << 64) if b >> 63 else b
    byte = total & 255
    return [
        total,
        (a ^ b) & U64,
        (a << 7) & U64,
        int(signed_a < signed_b),
        int.from_bytes(total.to_bytes(8, "little"), "little"),
        (byte - 256 if byte & 128 else byte) & U64,
    ]


def exact_comparison(expected: list[int], observed: list[int]) -> dict[str, Any]:
    if not expected or len(expected) != len(observed):
        raise ValueError("architectural observation extent differs from its contract")
    if any(type(value) is not int or not 0 <= value <= U64 for value in (*expected, *observed)):
        raise ValueError("architectural observations require exact unsigned64 integers")
    differences = [
        index for index, pair in enumerate(zip(expected, observed, strict=True)) if pair[0] != pair[1]
    ]
    corrupted = observed.copy()
    corrupted[0] ^= 1
    return {
        "metric": "exact architectural word mismatches",
        "units": "words",
        "threshold": 0,
        "mismatch_indices": differences,
        "value": len(differences),
        "accepted": not differences,
        "negative_control": {
            "intervention": "flip least-significant bit of the first independently retained word",
            "expected_detection": True,
            "detected": corrupted != expected,
            "original_observation_preserved": True,
        },
    }


def envelope(profile: str, observations: list[dict], *, gaps: list[str] | None = None) -> dict:
    if profile not in PROFILES:
        raise ValueError("unknown selected hardware profile")
    if any(item.get("partition") not in PARTITIONS for item in observations):
        raise ValueError("every measurement requires an explicit research partition")
    return {
        "schema_version": "1.0.0",
        "profile": profile,
        "target_scope": "dedicated Ubuntu ARM64 lab; declared QEMU/gem5 virtual or emulated targets",
        "observations": observations,
        "physical_coverage": "excluded: physical electrical, power-loss, silicon timing and PHY behavior",
        "qualification": "not-assigned-by-campaign",
        "remaining_capability_gaps": gaps or [],
        "calibration_contract": {
            "split": "prespecified disjoint workload operands/configurations; no held-out refitting",
            "deterministic_metric": "exact raw numerical state equality with zero mismatched words/events",
            "no_statistical_surrogate": "test success frequency does not calibrate architectural semantics",
        },
    }


def protocol_identity(document: dict) -> str:
    return hashlib.sha256(json.dumps(document, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def firmware_descriptors(text: str) -> dict:
    """Independent exact descriptor decoder/range oracle over raw UEFI output."""
    records = re.findall(r"(?m)^AC_MAP_RECORD=([0-9a-f]{64})\r?$", text)
    if not records or len(records) > 4096:
        raise ValueError("bounded complete EFI descriptor observations are required")
    descriptors = [[int(record[index : index + 16], 16) for index in range(0, 64, 16)] for record in records]
    regions = []
    for kind, physical, pages, attributes in descriptors:
        if kind > 15 or physical % 4096 or pages == 0 or physical + pages * 4096 > 1 << 64:
            raise ValueError("invalid descriptor type/address/page extent")
        regions.append((physical, physical + pages * 4096))
    ordered = sorted(regions)
    if any(a[1] > b[0] for a, b in zip(ordered, ordered[1:])):
        raise ValueError("EFI descriptor physical ranges overlap")
    return {
        "descriptors_uint64": [[str(value) for value in record] for record in descriptors],
        "descriptor_count": len(descriptors),
        "conventional_pages": sum(record[2] for record in descriptors if record[0] == 7),
        "runtime_pages": sum(record[2] for record in descriptors if record[3] >> 63),
        "range_errors": 0,
        "units": {"address": "guest physical bytes", "pages": "4096-byte pages"},
    }


def descriptor_layout(elf: bytes, count: int, buffer_bytes: int) -> dict:
    """Independent ELF64 symbol-table address oracle for guarded DMA buffers.

    The fixture's `buffers` symbol is eight packed guarded elements, each with
    32 guard bytes before/after its data. This decodes the linked image, not a
    pointer supplied by the running driver or device completion.
    """
    import base64
    import struct

    if (
        not isinstance(elf, bytes)
        or not 64 <= len(elf) <= 4 * 1024 * 1024
        or elf[:6] != b"\x7fELF\x02\x01"
        or type(count) is not int
        or not 1 <= count <= 8
        or type(buffer_bytes) is not int
        or not 1 <= buffer_bytes <= 4096
    ):
        raise ValueError("bounded ELF64 little-endian buffer layout required")
    try:
        header = struct.unpack_from("<16sHHIQQQIHHHHHH", elf)
        if header[1:4] != (2, 183, 1):
            raise ValueError("declared AArch64 ELF executable identity differs")
        offset, stride, total = header[6], header[11], header[12]
        if stride != 64 or not 1 <= total <= 4096 or offset + stride * total > len(elf):
            raise ValueError("ELF section table extent differs")
        sections = [struct.unpack_from("<IIQQQQIIQQ", elf, offset + i * stride) for i in range(total)]
        symbols = []
        for section in sections:
            if section[1] != 2:
                continue
            if section[9] != 24 or section[5] % 24 or section[5] > 24 * 65536:
                raise ValueError("ELF symbol table extent differs")
            strings = sections[section[6]]
            names = elf[strings[4] : strings[4] + strings[5]]
            if len(names) != strings[5] or section[4] + section[5] > len(elf):
                raise ValueError("ELF symbol/string payload incomplete")
            for at in range(section[4], section[4] + section[5], 24):
                name, _, _, _, value, size = struct.unpack_from("<IBBHQQ", elf, at)
                if names[name:].split(b"\0", 1)[0] == b"buffers":
                    symbols.append((value, size))
        if len(symbols) != 1 or symbols[0][1] != 8 * (buffer_bytes + 64):
            raise ValueError("unique guarded buffer symbol/extent is absent")
        base = symbols[0][0]
        if base % 64 or not 0x40000000 <= base < base + symbols[0][1] <= 0x48000000:
            raise ValueError("guarded buffer symbol is outside aligned admitted128MiB guest RAM")
        return {
            "buffer_base_address": str(base),
            "element_bytes": buffer_bytes + 64,
            "data_offset_bytes": 32,
            "symbol_bytes": symbols[0][1],
            "expected_addresses_uint64": [str(base + i * (buffer_bytes + 64) + 32) for i in range(count)],
            "elf_sha256": hashlib.sha256(elf).hexdigest(),
            "elf_base64": base64.b64encode(elf).decode("ascii"),
            "oracle_role": "independent ELF64 symbol decoding plus guarded-array address arithmetic",
        }
    except (struct.error, IndexError) as exc:
        raise ValueError("malformed ELF symbol/address oracle input") from exc
