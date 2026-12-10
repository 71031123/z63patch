#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Build and verify the Z6III C2.00 Minimal Flash Card-Loader (S43).

Outputs (under $Z63PATCH_DIR/out/):
  - LOADER.DO_NOT_FLASH.raw
  - z6iii-cardloader-c200.zplugin
  - cardloader_manifest.json
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ["Z63_TARGET"] = "c200"
from z63patch.image import Image, require, sha, BASE, MAIN_BYTES, MAIN_SHA256  # noqa: E402
from z63patch.linker import link  # noqa: E402

LOADER_BASE = 0x40194180
LOADER_END = 0x40194EE0
LOADER_MAX_BYTES = LOADER_END - LOADER_BASE  # 3,424 B
STATUS_VA = 0x40194EE0
STATUS_BYTES = 32
GUARD_VA = 0x40194F00
GUARD_END = 0x40195000
PATCH_LO = 0x401A0000
PATCH_HI = 0x40200000
HOOK_VA = 0x4032768C
POLL_VA = 0x403277C0

NOR_BASE = 0x00160000
NOR_UNIT_BYTES = 0x20000  # 128 KiB
FW_VERSION_C200 = 0x00020000

DEFAULT_ORIG = Path(os.environ.get("Z63_STOCK_MAIN_RAW", str(Path(os.environ.get("Z63PATCH_DIR", str(ROOT))) / "tmp_fw" / "stock_c200_main.raw")))
DEFAULT_MKSAPPATCH = Path(os.environ.get("Z63_MKSAPPATCH", str(ROOT / "ZFlashCore" / "host" / "mksappatch.py")))
DEFAULT_PATCH_REGIONS_C = Path(os.environ.get("Z63_PATCH_REGIONS_C", str(ROOT / "ZFlashCore" / "payload" / "patch_regions.c")))
DEFAULT_LOADER_C = ROOT / "native" / "card_loader" / "loader.c"
DEFAULT_OUT_DIR = ROOT / "out"

CLANG_FLAGS = [
    "--target=aarch64-none-elf",
    "-Oz",
    "-ffreestanding",
    "-fno-builtin",
    "-ffixed-x18",
    "-fno-stack-protector",
    "-fno-unwind-tables",
    "-fno-asynchronous-unwind-tables",
    "-mgeneral-regs-only",
    "-mstrict-align",
    "-mno-outline-atomics",
    "-Wall",
    "-Wextra",
    "-Werror",
]


def bl_insn(at: int, to: int) -> int:
    d = to - at
    require(d % 4 == 0 and -(1 << 27) <= d < (1 << 27), "BL out of range")
    return 0x94000000 | ((d >> 2) & 0x3FFFFFF)


def win_to_wsl_path(p: Path) -> str:
    s = str(p.resolve())
    if len(s) >= 2 and s[1] == ":":
        drive = s[0].lower()
        rest = s[2:].replace("\\", "/")
        return f"/mnt/{drive}{rest}"
    return s.replace("\\", "/")


def compile_loader(src: Path, compiler: str = "clang") -> bytes:
    with tempfile.TemporaryDirectory(prefix="z63-cardloader-") as tmp:
        obj = Path(tmp) / "loader.o"
        if platform.system() == "Windows":
            wsl_user = os.environ.get("Z63_WSL_USER", "").strip()
            wsl_prefix = ["wsl", "-u", wsl_user, "--"] if wsl_user else ["wsl", "--"]
            cmd = [
                *wsl_prefix,
                compiler, *CLANG_FLAGS,
                "-c", win_to_wsl_path(src),
                "-o", win_to_wsl_path(obj),
            ]
        else:
            cmd = [compiler, *CLANG_FLAGS, "-c", str(src), "-o", str(obj)]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(f"clang failed (rc={proc.returncode}):\n{proc.stderr}\n{proc.stdout}")
        return obj.read_bytes()


def parse_vendor_pkg_sha256(patch_regions_c: Path) -> str:
    text = patch_regions_c.read_text(encoding="utf-8")
    row_pattern = re.compile(
        r'\{\s*PAYLOAD_VENDOR_NAME\s*,\s*"Z6III"\s*,\s*PATCH_EG\s*,\s*'
        r'0x[0-9a-fA-F]+\s*,\s*0x[0-9a-fA-F]+\s*,\s*0x[0-9a-fA-F]+\s*,\s*0x[0-9a-fA-F]+\s*,\s*'
        r'((?:"(?:\\x[0-9a-fA-F]{2})+"\s*)+),\s*'
        r'((?:"(?:\\x[0-9a-fA-F]{2})+"\s*)+)\s*\}',
        re.DOTALL,
    )
    m = row_pattern.search(text)
    require(m is not None, f"could not locate Z6III PATCH_EG row in {patch_regions_c}")
    hex_bytes = re.findall(r"\\x([0-9a-fA-F]{2})", m.group(1))
    digest = bytes(int(b, 16) for b in hex_bytes)
    require(len(digest) == 32, "expected 32-byte vendor_pkg_sha256")
    return digest.hex()


def load_stock_c200(path: Path) -> bytes:
    raw = path.read_bytes()
    if len(raw) == MAIN_BYTES + 2:
        raw = raw[:-2]
    require(len(raw) == MAIN_BYTES and sha(raw) == MAIN_SHA256,
            f"exact stock Z6III C2.00 EG required (got len={len(raw)}, sha256={sha(raw)})")
    return raw


def compute_nor_unit_diff(stock: bytes, patched: bytes) -> dict:
    require(len(stock) == len(patched) == MAIN_BYTES, "image length mismatch")
    unit_changes: dict[int, int] = {}
    for off in range(len(stock)):
        if stock[off] != patched[off]:
            chip_off = NOR_BASE + off
            unit = chip_off // NOR_UNIT_BYTES
            unit_changes[unit] = unit_changes.get(unit, 0) + 1
    changed_units = sorted(unit_changes.keys())
    protected_boot_bytes_changed = sum(v for u, v in unit_changes.items() if u <= 10)
    unit_11_bytes_changed = unit_changes.get(11, 0)
    return {
        "changed_physical_units": changed_units,
        "protected_boot_bytes_changed": protected_boot_bytes_changed,
        "unit_11_bytes_changed": unit_11_bytes_changed,
        "per_unit_changed_bytes": {str(u): unit_changes[u] for u in changed_units},
        "total_changed_bytes": sum(unit_changes.values()),
    }


def run_mksappatch(mksappatch: Path, args: list[str]) -> list[str]:
    cmd = [sys.executable, str(mksappatch), *args]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"mksappatch.py failed (rc={proc.returncode}):\nCMD: {' '.join(cmd)}\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return proc.stdout.strip().splitlines()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build Z6III C2.00 Minimal Flash Card-Loader (S43)")
    ap.add_argument("--orig", type=Path, default=DEFAULT_ORIG, help="Stock Z6III C2.00 EG binary")
    ap.add_argument("--loader-c", type=Path, default=DEFAULT_LOADER_C, help="Path to loader.c")
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="Output directory")
    ap.add_argument("--mksappatch", type=Path, default=DEFAULT_MKSAPPATCH, help="Path to mksappatch.py")
    ap.add_argument("--patch-regions-c", type=Path, default=DEFAULT_PATCH_REGIONS_C, help="Path to patch_regions.c")
    ap.add_argument("--compiler", default="clang", help="Clang binary name")
    args = ap.parse_args(argv)

    # 1. Compile & link loader.c at 0x40194180..0x40194EE0
    obj_bytes = compile_loader(args.loader_c, compiler=args.compiler)
    code, sections, symbols, relocations = link(obj_bytes, base=LOADER_BASE, end=LOADER_END)

    require(len(code) <= LOADER_MAX_BYTES,
            f"loader exceeds {LOADER_MAX_BYTES} B limit: {len(code)} B")
    require("z63_loader_entry" in symbols, "missing z63_loader_entry symbol")
    entry_va = int(symbols["z63_loader_entry"]["va"], 16)
    require(entry_va == LOADER_BASE,
            f"z63_loader_entry VA {entry_va:#x} != {LOADER_BASE:#x}")

    # 2. Load stock C2.00 EG and patch ONLY loader + 4-byte HOOK
    stock_bytes = load_stock_c200(args.orig)
    img = Image(stock_bytes)

    # Verify target regions in stock are untouched/zero
    require(not any(img.read(LOADER_BASE, LOADER_MAX_BYTES)), "loader region not zero in stock")
    require(not any(img.read(STATUS_VA, STATUS_BYTES)), "status region not zero in stock")
    require(not any(img.read(GUARD_VA, GUARD_END - GUARD_VA)), "GUARD..0x40195000 not zero in stock")
    require(not any(img.read(PATCH_LO, PATCH_HI - PATCH_LO)), "PATCH_LO..PATCH_HI not zero in stock")

    stock_hook = struct.pack("<I", bl_insn(HOOK_VA, POLL_VA))
    new_hook = struct.pack("<I", bl_insn(HOOK_VA, LOADER_BASE))

    img.put(LOADER_BASE, code, "card-loader code+rodata", zero=True)
    img.put(HOOK_VA, new_hook, "HOOK bl POLL -> bl z63_loader_entry", expected=stock_hook)
    patched_bytes = img.finalize()

    # 3. Hard assertions on patched Flash image
    require(not any(patched_bytes[STATUS_VA - BASE : STATUS_VA - BASE + STATUS_BYTES]),
            "0x40194EE0..0x40194F00 must be all-zero in Flash")
    require(not any(patched_bytes[GUARD_VA - BASE : GUARD_END - BASE]),
            "0x40194F00..0x40195000 must be all-zero in Flash")
    require(not any(patched_bytes[PATCH_LO - BASE : PATCH_HI - BASE]),
            "0x401A0000..0x40200000 must be all-zero in Flash")

    nor_diff = compute_nor_unit_diff(stock_bytes, patched_bytes)
    require(nor_diff["protected_boot_bytes_changed"] == 0,
            f"protected_boot_bytes_changed={nor_diff['protected_boot_bytes_changed']} != 0")
    require(nor_diff["unit_11_bytes_changed"] == 0,
            f"unit_11_bytes_changed={nor_diff['unit_11_bytes_changed']} != 0")
    require(nor_diff["changed_physical_units"] == [12, 25],
            f"changed_physical_units={nor_diff['changed_physical_units']} != [12, 25]")

    # 4. Write outputs
    args.out_dir.mkdir(parents=True, exist_ok=True)
    raw_out = args.out_dir / "LOADER.DO_NOT_FLASH.raw"
    zplugin_out = args.out_dir / "z6iii-cardloader-c200.zplugin"
    manifest_out = args.out_dir / "cardloader_manifest.json"

    raw_out.write_bytes(patched_bytes)

    # Ensure mksappatch receives a clean 88,830,365-byte orig file
    with tempfile.TemporaryDirectory(prefix="z63-mks-") as tmp:
        orig_for_mks = args.orig
        if len(args.orig.read_bytes()) != MAIN_BYTES:
            orig_for_mks = Path(tmp) / "stock_c200_main.raw"
            orig_for_mks.write_bytes(stock_bytes)

        vendor_pkg = parse_vendor_pkg_sha256(args.patch_regions_c)
        common_args = [
            "--vendor", "Nikon",
            "--model", "z6iii",
            "--region", "nor-eg",
            "--fw-version", f"0x{FW_VERSION_C200:08x}",
            "--vendor-pkg", vendor_pkg,
            "--orig", str(orig_for_mks),
            "--patched", str(raw_out),
        ]
        build_out = run_mksappatch(args.mksappatch, [*common_args, "--out", str(zplugin_out)])
        check_out = run_mksappatch(args.mksappatch, [*common_args, "--check", str(zplugin_out)])

    zplugin_bytes = zplugin_out.read_bytes()
    manifest = {
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "target": {
            "vendor": "Nikon",
            "model": "Z6III",
            "firmware": "C2.00",
            "fw_version_hex": f"0x{FW_VERSION_C200:08x}",
            "region": "nor-eg",
            "stock_eg_sha256": MAIN_SHA256,
            "vendor_pkg_sha256": vendor_pkg,
        },
        "loader": {
            "source": str(args.loader_c),
            "base_va": hex(LOADER_BASE),
            "end_va": hex(LOADER_BASE + len(code)),
            "limit_va": hex(LOADER_END),
            "bytes": len(code),
            "max_bytes": LOADER_MAX_BYTES,
            "headroom_bytes": LOADER_MAX_BYTES - len(code),
            "entry_symbol": "z63_loader_entry",
            "entry_va": hex(entry_va),
            "code_sha256": sha(code),
            "status_va": hex(STATUS_VA),
            "status_bytes": STATUS_BYTES,
            "hook_va": hex(HOOK_VA),
            "hook_stock_word": hex(bl_insn(HOOK_VA, POLL_VA)),
            "hook_loader_word": hex(bl_insn(HOOK_VA, LOADER_BASE)),
            "hook_guard_word": hex(bl_insn(HOOK_VA, GUARD_VA)),
            "shutdown_hook_va": "0x40d70a44",
            "shutdown_stock_word": hex(bl_insn(0x40D70A44, 0x416684F0)),
            "wake_hook_va": "0x40d71300",
            "wake_stock_word": hex(bl_insn(0x40D71300, 0x41186A54)),
            "sections": sections,
            "symbols": symbols,
        },
        "flash_safety": {
            "protected_boot_bytes_changed": nor_diff["protected_boot_bytes_changed"],
            "unit_11_bytes_changed": nor_diff["unit_11_bytes_changed"],
            "changed_physical_units": nor_diff["changed_physical_units"],
            "per_unit_changed_bytes": nor_diff["per_unit_changed_bytes"],
            "total_changed_bytes": nor_diff["total_changed_bytes"],
            "status_zero_in_flash": True,
            "guard_and_patch_zero_in_flash": True,
        },
        "artifacts": {
            "raw_image": {
                "path": str(raw_out),
                "bytes": len(patched_bytes),
                "sha256": sha(patched_bytes),
            },
            "zplugin": {
                "path": str(zplugin_out),
                "bytes": len(zplugin_bytes),
                "sha256": sha(zplugin_bytes),
            },
        },
        "mksappatch": {
            "build_stdout": build_out,
            "check_stdout": check_out,
            "check_status": "PASS",
        },
    }
    manifest_out.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    print(f"PASS build_card_loader:")
    print(f"  loader size  = {len(code)} / {LOADER_MAX_BYTES} B (headroom {LOADER_MAX_BYTES - len(code)} B)")
    print(f"  entry VA     = {entry_va:#x} (z63_loader_entry)")
    print(f"  NOR units    = {nor_diff['changed_physical_units']} (boot 0..10={nor_diff['protected_boot_bytes_changed']}, unit 11={nor_diff['unit_11_bytes_changed']})")
    print(f"  raw image    = {raw_out} (sha256={sha(patched_bytes)})")
    print(f"  zplugin      = {zplugin_out} ({len(zplugin_bytes)} B, sha256={sha(zplugin_bytes)})")
    print(f"  manifest     = {manifest_out}")
    print(f"  mksappatch   = {' | '.join(check_out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
