"""Portable CAPP v1 header and device profiles. No build dependencies."""

import json
import re
import struct
from pathlib import Path
from zlib import crc32

ROOT = Path(__file__).resolve().parent
PROFILES = json.loads((ROOT / "framework/profiles/devices.json").read_text())
CAPS = {"surface": 1, "led.rgb": 2, "aftertouch": 4, "midi": 8, "sysex": 16}
HEADER = struct.Struct("<4s4B6H5B3sI")
ID = re.compile(r"[a-z0-9_-]{1,32}")


def parse(blob):
    if len(blob) < 32:
        raise ValueError("short CAPP header")
    magic, fmt, abi, models, required, image, text, data, bss, entry, fixes, *tail = (
        HEADER.unpack_from(blob)
    )
    lengths, optional, rgb, checksum = tail[:4], tail[4], tail[5], tail[6]
    start = (32 + sum(lengths) + 7) & ~7
    if (
        magic != b"CAPP"
        or fmt != 1
        or abi != 1
        or not 1 <= models <= 31
        or required & ~sum(CAPS.values())
        or not all(lengths)
        or not entry + 2 <= text <= image
        or entry % 2
        or data % 4
        or start + image + data + 2 * fixes != len(blob)
    ):
        raise ValueError("invalid CAPP layout or ABI")
    if crc32(blob[32:], crc32(blob[:28])) != checksum:
        raise ValueError("CAPP checksum mismatch")
    base = start + image
    next_offset = 0
    for (fix,) in struct.iter_unpack("<H", blob[base + data :]):
        offset = fix & 0x7FFF
        if offset < next_offset or offset % 4 or offset + 4 > data:
            raise ValueError("invalid CAPP relocation")
        (ptr,) = struct.unpack_from("<I", blob, base + offset)
        if ptr >= (data + bss if fix & 0x8000 else image):
            raise ValueError("pointer outside CAPP segment")
        next_offset = offset + 4
    pos = 32
    fields = {}
    for key, size in zip(("id", "name", "version", "author"), lengths):
        fields[key] = blob[pos : pos + size].decode()
        pos += size
    if not ID.fullmatch(fields["id"]):
        raise ValueError("invalid ID")
    return dict(
        **fields,
        color="#" + rgb.hex() if any(rgb) else "#00ffb0",
        root_collision=any(
            blob[i : i + 4] == b"ROOT" for i in range(0, len(blob), 2048)
        ),
        abi=abi,
        models=models,
        required=required,
        optional=optional,
        package=len(blob),
        code=text,
        constants=image - text,
        data=data,
        bss=bss,
        ram=data + bss,
        relocations=fixes,
        crc=crc32(blob),
    )


def compatibility(info, profile):
    index = next(i for i, p in enumerate(PROFILES) if p["id"] == profile["id"])
    errors = []
    if not (info["models"] >> index) & 1:
        errors.append("DEVICE_EXCLUDED")
    if info["required"] & ~profile["caps"]:
        errors.append("MISSING_CAPABILITY")
    if info["abi"] != profile.get("abi", 1):
        errors.append("ABI")
    if info["package"] > profile["package"]:
        errors.append("PACKAGE_LIMIT")
    if info["ram"] > profile["ram"]:
        errors.append("RAM_LIMIT")
    if profile["xip"] and info.get("root_collision"):
        errors.append("XIP_BLOCK_MARKER")
    return {
        "profile": profile,
        "errors": errors,
        "code_ram": 0 if profile["xip"] else info["code"] + info["constants"],
        "missing": [
            k for k, v in CAPS.items() if v & info["required"] & ~profile["caps"]
        ],
        "unavailable_optional": [
            k for k, v in CAPS.items() if v & info["optional"] & ~profile["caps"]
        ],
    }
