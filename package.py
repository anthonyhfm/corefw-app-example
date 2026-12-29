"""Build one thumbv7m ROPI/RWPI image and validate every live relocation."""

import argparse
import json
import re
import struct
import subprocess
from zlib import crc32

from elftools.elf.elffile import ELFFile
from elftools.elf.relocation import RelocationSection

from capp import CAPS, HEADER, ID, PROFILES, ROOT, compatibility, parse

ROM, RAM = 0x10000000, 0x20000000


def check(ok, message):
    if not ok:
        raise ValueError(message)


def image(elf):
    check(
        elf.little_endian
        and elf.elfclass == 32
        and elf["e_machine"] == "EM_ARM"
        and elf["e_type"] == "ET_EXEC"
        and elf["e_flags"] & 0x600 == 0x200,
        "expected little-endian ARM soft-float ELF32",
    )
    attrs = elf.get_section_by_name(".ARM.attributes")
    check(attrs is not None, "missing build attributes")
    tags = {
        a.tag: a.value
        for s in attrs.iter_subsections()
        for sub in s.iter_subsubsections()
        for a in sub.iter_attributes()
    }
    check(
        tags.get("TAG_CPU_ARCH") == 10
        and tags.get("TAG_CPU_ARCH_PROFILE") == 77
        and not tags.get("TAG_FP_ARCH")
        and not tags.get("TAG_ABI_VFP_ARGS"),
        "expected Cortex-M3 baseline without FPU",
    )
    segments = {}
    for seg in elf.iter_segments():
        addr = seg["p_vaddr"]
        check(
            seg["p_type"] == "PT_LOAD"
            and addr in (ROM, RAM)
            and addr not in segments
            and seg["p_paddr"] == addr
            and seg["p_flags"] == (5 if addr == ROM else 6)
            and seg["p_filesz"] <= seg["p_memsz"] <= 65535,
            "unexpected ELF segment",
        )
        segments[addr] = seg
    rx, rw = segments[ROM], segments.get(RAM)
    check(rx["p_filesz"] == rx["p_memsz"], "uninitialized code")
    code = rx.data()
    data = bytearray(rw.data() if rw else b"")
    data.extend(bytes(-len(data) % 4))
    state = max(len(data), rw["p_memsz"] if rw else 0)
    entry = elf["e_entry"] - ROM
    text = elf.get_section_by_name(".text")["sh_size"]
    check(entry & 1 and 0 < entry < text, "invalid Thumb entry")
    used = []
    for sec in elf.iter_sections():
        if not sec["sh_flags"] & 2 or not sec["sh_size"]:
            continue
        base = ROM if sec.name in (".text", ".rodata") else RAM
        a, b = sec["sh_addr"], sec["sh_addr"] + sec["sh_size"]
        check(
            sec.name in (".text", ".rodata", ".data", ".bss")
            and sec["sh_addralign"] <= 8
            and base in segments
            and segments[base].section_in_segment(sec)
            and all(b <= x or a >= y for x, y in used),
            f"unsupported section {sec.name}",
        )
        used.append((a, b))
    fixes = {}
    for rel in elf.iter_sections():
        if not isinstance(rel, RelocationSection):
            continue
        target = elf.get_section(rel["sh_info"])
        if not target["sh_flags"] & 2:
            continue
        symbols = elf.get_section(rel["sh_link"])
        for r in rel.iter_relocations():
            sym = symbols.get_symbol(r["r_info_sym"])
            typ, off = r["r_info_type"], r["r_offset"]
            check(isinstance(sym["st_shndx"], int), f"unresolved symbol {sym.name}")
            dest = elf.get_section(sym["st_shndx"]).name
            check(
                target["sh_addr"] <= off < target["sh_addr"] + target["sh_size"],
                "bad relocation offset",
            )
            if target.name in (".text", ".rodata"):
                # AAELF32: REL32, THM_CALL/JUMP24/JUMP19, PREL31, THM_MOVW/T_PREL.
                if typ in (3, 10, 30, 42, 49, 50, 51) and dest in (".text", ".rodata"):
                    continue
                if typ in (9, 87, 88, 89) and dest in (".data", ".bss"):
                    continue
            if target.name != ".data" or typ != 2:
                raise ValueError(
                    f"non-portable ARM relocation {typ} in {target.name} at {off:#x} to {sym.name}. Move pointer tables into mutable app state."
                )
            offset = off - RAM
            check(
                offset % 4 == 0 and offset not in fixes and offset + 4 <= len(data),
                "invalid or overlapping ABS32",
            )
            (ptr,) = struct.unpack_from("<I", data, offset)
            is_ram = dest in (".data", ".bss")
            ptr -= RAM if is_ram else ROM
            check(0 <= ptr < (state if is_ram else len(code)), "pointer outside image")
            struct.pack_into("<I", data, offset, ptr)
            fixes[offset] = offset | (0x8000 if is_ram else 0)
    return code, text, data, state - len(data), entry - 1, fixes


def mode_color(manifest):
    color = manifest.get("color", "#00ffb0")
    check(
        isinstance(color, str)
        and re.fullmatch(r"#[a-fA-F0-9]{6}", color)
        and color != "#000000",
        "color must be a visible #RRGGBB value",
    )
    return bytes.fromhex(color[1:])


def package(elf, manifest):
    compat = manifest["compatibility"]
    check(
        manifest["schema"] == 1 and compat["abi"] == 1 and ID.fullmatch(manifest["id"]),
        "invalid schema, ID or ABI",
    )
    fields = [manifest[k].encode() for k in ("id", "name", "version", "author")]
    check(all(0 < len(s) <= 255 for s in fields), "empty or oversized metadata")

    def mask(names, bits):
        check(
            isinstance(names, list) and set(names) <= bits.keys(),
            f"unknown requirements {names}",
        )
        return sum(bits[n] for n in set(names))

    devices = {p["model"]: 1 << i for i, p in enumerate(PROFILES)}
    models = mask(compat.get("devices", list(devices)), devices)
    required = mask(compat["requires"], CAPS)
    optional = mask(compat.get("optional", []), CAPS)
    code, text, data, bss, entry, fixes = image(elf)
    meta = b"".join(fields)
    body = meta + bytes(-len(meta) % 8) + code + data
    body += b"".join(struct.pack("<H", fixes[k]) for k in sorted(fixes))
    header = HEADER.pack(
        b"CAPP",
        1,
        1,
        models,
        required,
        len(code),
        text,
        len(data),
        bss,
        entry,
        len(fixes),
        *map(len, fields),
        optional,
        mode_color(manifest),
        0,
    )[:28]
    return header + struct.pack("<I", crc32(body, crc32(header))) + body


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--probe", action="store_true", help="build the ABI test fixture"
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--all", action="store_true", help="check all profiles (default)"
    )
    args = parser.parse_args()
    manifest = json.loads((ROOT / "manifest.json").read_text())
    cmd = [
        "cargo",
        "build",
        "--release",
        "--locked",
        "--message-format=json-render-diagnostics",
    ]
    if args.probe:
        cmd += ["--features", "probe", "--bin", "probe"]
        manifest.update(id="probe", name="Probe", color="#ff0080")
    output = subprocess.check_output(cmd, cwd=ROOT, text=True)
    (binary,) = [
        v["executable"]
        for v in map(json.loads, output.splitlines())
        if v.get("executable") and "bin" in v["target"]["kind"]
    ]
    with open(binary, "rb") as f:
        blob = package(ELFFile(f), manifest)
    info = parse(blob)
    report = {"app": info, "devices": [compatibility(info, p) for p in PROFILES]}
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    encoded = json.dumps(report, indent=2)
    (dist / "compatibility.json").write_text(encoded + "\n")
    if args.json:
        print(encoded)
    else:
        print(
            "CoreFW App Packager\n\n{name} v{version}   {color}   Code {code} B   Constants {constants} B   Data {data} B   BSS {bss} B   Fixups {relocations}".format(
                **info
            )
        )
        print(f"{'Device':17} {'Package':14} {'Code RAM':10} {'Data RAM':13} Status")
        for d in report["devices"]:
            p = d["profile"]
            status = ", ".join(d["errors"] + d["missing"]) or "OK"
            if d["unavailable_optional"]:
                status += (
                    " (optional unavailable: "
                    + ", ".join(d["unavailable_optional"])
                    + ")"
                )
            print(
                f"{p['name']:17} {info['package']:5}/{p['package']:<8} {d['code_ram']:<10} {info['ram']:5}/{p['ram']:<7} {status}"
            )
    check(any(not d["errors"] for d in report["devices"]), "no compatible profile")
    (dist / (info["id"] + ".capp")).write_bytes(blob)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, struct.error) as error:
        raise SystemExit(f"package: {error}")
