#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 RdWing
"""Generate native/arm_time/groups/probe_targets.h
from PROBECAP.TXT (129 verified SAFE_RO C2.00 targets) merged with
v1 probe.c & C2.00 H.265 3:2 TENC/YUVCMP/ISP hardware tables.
"""
from __future__ import annotations

import os
import pathlib
import re
import sys

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
PROBE_BASE = 0xA02800000
PROBE_END = 0xA05000000
PROBE_FLAG_CORE = 0x01

PROBECAP_PATH = pathlib.Path(
    os.environ.get("Z63_PROBECAP_PATH", str(REPO_ROOT / "PROBECAP.TXT"))
)
OUT_HEADER = REPO_ROOT / "native" / "arm_time" / "groups" / "probe_targets.h"

# Core fast-poll subset (matched by name)
CORE_NAMES = {
    "og.pipe_state",
    "og.pipe_class",
    "og.movie_word",
    "og.movie_work",
    "og.movie_out",
    "og.capture_work",
    "vid.lv_ft_byte",   # A_FILE_TYPE (0xA03437ED0)
    "slot.file_type",
    "og.stored_word",
    "h265.tenc_slots",  # A_TENC_SLOTS (0xA02B5AFF4)
    "h265.yuvcmp_sz",   # A_YUVCMP_SIZE (0xA02B5A5E0)
    "h265.isp_h0",      # A_ISP_H0 (0xA02BC026E)
}

# Extra C2.00 targets from v1 probe.c & open_gate.c H.265 3:2 tables
# (Note: ps/pc/mv/mw/mo/cw/ft/nd/nb from probe.c v1 are already covered by PROBECAP.TXT:
#  og.pipe_state, og.pipe_class, og.movie_word, og.movie_work, og.movie_out,
#  og.capture_work, vid.lv_ft_byte, nraw.global_row.)
EXTRA_TARGETS: list[tuple[str, int, int, str]] = [
    ("og.stored_word",    0x0A03F0AEF4,  4, "v1 probe.c cf / OG_STORED_WORD"),
    ("ui.app_page",       0x0A0282EF90,  4, "v1 probe.c ap"),
    ("ui.hold_flags",     0x0A0282EF48,  4, "v1 probe.c hl (bit 2 = i-menu closed)"),
    ("key.switches",      0x0A03367DB0,  4, "v1 probe.c sw / Z63G_SWITCHES"),
    ("h265.tenc_pool",    0x0A02B5AFEC,  4, "H.265 3:2 TENC ring pool size"),
    ("h265.tenc_stride",  0x0A02B5AFF0,  4, "H.265 3:2 TENC ring slot stride"),
    ("h265.tenc_slots",   0x0A02B5AFF4,  4, "H.265 3:2 TENC ring slot count"),
    ("h265.yuvcmp_sz",    0x0A02B5A5E0,  4, "H.265 3:2 YUVCMP main-surface backing size"),
    ("h265.isp_h0",       0x0A02BC026E,  2, "H.265 3:2 ISP main-output h0"),
    ("h265.isp_h1",       0x0A02BC028E,  2, "H.265 3:2 ISP main-output h1"),
    ("h265.isp_route_a",  0x0A02BC2F18, 42, "H.265 3:2 ISP 4K route words 0x2F18..0x2F40 (8 u16s)"),
    ("h265.isp_route_b",  0x0A02BC317C, 50, "H.265 3:2 ISP 4K route words 0x317C..0x31AC (10 u16s)"),
    ("geom.rect_rows_4a", 0x0A02BC357E,  2, "C2.00 size fn rectangle rows (+0x4A)"),
    ("lv.shutter_h",      0x0A03D7D09C,  4, "v1 probe.c sh"),
    ("sys.sr_qword",      0x0A03D43AC8,  8, "v1 probe.c sr"),
]

LINE_RE = re.compile(
    r"^([a-zA-Z0-9_.-]+)\s+va=0x([0-9a-fA-F]+)\s+size=(\d+)\s+SAFE_RO\s*$"
)


def parse_probecap(path: pathlib.Path) -> list[tuple[str, int, int]]:
    targets: list[tuple[str, int, int]] = []
    in_section = False
    for lineno, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if line == "[ro_mem_targets]":
            in_section = True
            continue
        if not in_section:
            continue
        if line.startswith("["):
            break
        if not line or line.startswith(("target_count=", "skipped_unsafe_va=")):
            continue
        m = LINE_RE.match(line)
        if not m:
            raise ValueError(f"Unrecognized line {lineno} in {path}: {raw!r}")
        name = m.group(1)
        va = int(m.group(2), 16)
        size = int(m.group(3))
        targets.append((name, va, size))
    return targets


def main() -> int:
    probecap_targets = parse_probecap(PROBECAP_PATH)
    if len(probecap_targets) != 129:
        raise RuntimeError(
            f"Expected 129 PROBECAP targets, got {len(probecap_targets)}"
        )

    merged: list[tuple[str, int, int, int]] = []  # (name, va, size, flags)
    seen_va_size: set[tuple[int, int]] = set()
    seen_names: set[str] = set()

    for name, va, size in probecap_targets:
        key = (va, size)
        if key in seen_va_size:
            raise RuntimeError(f"Duplicate (va, size) in PROBECAP: {name} {key}")
        if name in seen_names:
            raise RuntimeError(f"Duplicate name in PROBECAP: {name}")
        seen_va_size.add(key)
        seen_names.add(name)
        flags = PROBE_FLAG_CORE if name in CORE_NAMES else 0
        merged.append((name, va, size, flags))

    extra_added = 0
    for name, va, size, _desc in EXTRA_TARGETS:
        key = (va, size)
        if key in seen_va_size:
            continue
        if name in seen_names:
            raise RuntimeError(f"Duplicate name in EXTRA_TARGETS: {name}")
        seen_va_size.add(key)
        seen_names.add(name)
        flags = PROBE_FLAG_CORE if name in CORE_NAMES else 0
        merged.append((name, va, size, flags))
        extra_added += 1

    # Validate every target
    for name, va, size, flags in merged:
        if not (PROBE_BASE <= va < PROBE_END):
            raise RuntimeError(f"VA out of range: {name} 0x{va:010x}")
        if not (1 <= size <= 64):
            raise RuntimeError(f"Size out of range 1..64: {name} size={size}")
        if va + size > PROBE_END:
            raise RuntimeError(f"End VA out of range: {name} 0x{va+size:010x}")
        if size == 2 and (va % 2) != 0:
            raise RuntimeError(f"Unaligned 2B target: {name} 0x{va:010x}")
        if size == 4 and (va % 4) != 0:
            raise RuntimeError(f"Unaligned 4B target: {name} 0x{va:010x}")
        if size == 8 and (va % 4) != 0:
            raise RuntimeError(f"Unaligned 8B target (<4B): {name} 0x{va:010x}")

    # Verify 100% PROBECAP coverage
    merged_keys = {(va, size) for _, va, size, _ in merged}
    for name, va, size in probecap_targets:
        if (va, size) not in merged_keys:
            raise RuntimeError(f"Missing PROBECAP target: {name} 0x{va:010x} size={size}")

    # Build packed string pool
    name_offsets: list[int] = []
    cur_off = 0
    for name, _, _, _ in merged:
        if cur_off > 0xFFFF:
            raise RuntimeError("g_probe_names exceeds uint16_t offset limit")
        name_offsets.append(cur_off)
        cur_off += len(name.encode("ascii")) + 1  # NUL-terminated

    total_name_bytes = cur_off
    total_table_bytes = len(merged) * 8
    total_rodata = total_table_bytes + total_name_bytes
    core_count = sum(1 for _, _, _, f in merged if f & PROBE_FLAG_CORE)

    # Emit probe_targets.h
    lines: list[str] = [
        "// SPDX-License-Identifier: AGPL-3.0-only",
        "// SPDX-FileCopyrightText: 2026 RdWing",
        "/**",
        " * z63patch - Nikon Z6III Modifications",
        " * AGPLv3 Open Source. Use is subject to license terms.",
        " * DO NOT ALTER OR REMOVE COPYRIGHT NOTICES OR THIS FILE HEADER.",
        " *",
        " * @package z63patch",
        " * @license AGPLv3 License (https://opensource.org/licenses/AGPL-3.0)",
        " *",
        " *   Copyright (C) 2026 RdWing",
        " *",
        " */",
        "/* Auto-generated by scripts/gen_probe_targets.py — do not hand-edit.",
        f" * C2.00 read-only probe target table: {len(probecap_targets)} PROBECAP SAFE_RO",
        f" * + {extra_added} v1 probe.c & H.265 3:2 TENC/YUVCMP/ISP tables = {len(merged)} targets.",
        f" * Core fast-poll subset: {core_count} targets (PROBE_FLAG_CORE).",
        f" * Rodata footprint: {total_table_bytes} B table + {total_name_bytes} B names = {total_rodata} B.",
        " */",
        "#ifndef Z63_PROBE_TARGETS_H",
        "#define Z63_PROBE_TARGETS_H",
        "",
        "#include <stdint.h>",
        "",
        f"#define PROBE_BASE         0x{PROBE_BASE:09X}ULL",
        f"#define PROBE_FLAG_CORE    0x{PROBE_FLAG_CORE:02X}u",
        f"#define PROBE_TARGET_COUNT {len(merged)}u",
        f"#define PROBE_CORE_COUNT   {core_count}u",
        "",
        "typedef struct {",
        "    uint32_t off;      /* byte offset from PROBE_BASE */",
        "    uint8_t  size;     /* read length in bytes (1..64) */",
        "    uint8_t  flags;    /* bit 0 = PROBE_FLAG_CORE */",
        "    uint16_t name_off; /* byte offset into g_probe_names[] */",
        "} probe_target_t;",
        "",
        "_Static_assert(sizeof(probe_target_t) == 8u, \"probe_target_t must be 8 bytes\");",
        "",
        "#ifndef PROBE_RODATA",
        "#define PROBE_RODATA",
        "#endif",
        "",
        f"PROBE_RODATA static const char g_probe_names[{total_name_bytes}] =",
    ]

    # Pack string literals cleanly (4 per line, explicit NUL except trailing compiler NUL)
    # Wait: using char array with explicit size total_name_bytes and NUL-terminated entries.
    # Remember a C string literal adds one implicit trailing '\0', so omit '\0' on the very last entry.
    chunk = []
    for idx, (name, _, _, _) in enumerate(merged):
        is_last = (idx == len(merged) - 1)
        lit = f'"{name}"' if is_last else f'"{name}\\0"'
        chunk.append(lit)
        if len(chunk) == 4 or is_last:
            suffix = ";" if is_last else ""
            lines.append("    " + " ".join(chunk) + suffix)
            chunk = []

    lines.append("")
    lines.append("PROBE_RODATA static const probe_target_t g_probe_targets[PROBE_TARGET_COUNT] = {")
    for idx, ((name, va, size, flags), noff) in enumerate(zip(merged, name_offsets)):
        off = va - PROBE_BASE
        fstr = "PROBE_FLAG_CORE" if (flags & PROBE_FLAG_CORE) else "0u             "
        lines.append(
            f"    {{ 0x{off:08X}u, {size:2d}u, {fstr}, {noff:4d}u }}, /* [{idx:3d}] {name} (0x{va:010X}) */"
        )
    lines.append("};")
    lines.append("")
    lines.append("static inline const char *probe_target_name(uint32_t idx)")
    lines.append("{")
    lines.append("    return &g_probe_names[g_probe_targets[idx].name_off];")
    lines.append("}")
    lines.append("")
    lines.append("#endif /* Z63_PROBE_TARGETS_H */")
    lines.append("")

    OUT_HEADER.write_text("\n".join(lines), encoding="utf-8", newline="\n")

    print(f"OK: generated {OUT_HEADER}")
    print(f"  PROBECAP targets : {len(probecap_targets)} (100% present)")
    print(f"  Extra H265/v1    : {extra_added}")
    print(f"  Total targets    : {len(merged)}")
    print(f"  Core targets     : {core_count}")
    print(f"  sizeof(targets)  : {total_table_bytes} B")
    print(f"  sizeof(names)    : {total_name_bytes} B")
    print(f"  Total rodata     : {total_rodata} B")
    return 0


if __name__ == "__main__":
    sys.exit(main())
