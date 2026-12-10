#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Isolated-QEMU Multi-State + Red->Green QA Harness for Z6III C2.00 Flash Card-Loader & SD Hot-Load.

Runs inside Linux / WSL under a non-root user, configured via environment variables:
  - `Z63_QEMU_BIN`: read-only QEMU binary (`qemu-system-aarch64`)
  - `/dev/shm/z63_qemu_slots` 5-slot `QemuSlotLock` (enforces `REAL_QEMU <= 5`)
  - `Z63_RUN_ROOT`: isolated run directory (or `--run-root`)
  - `qmp_client.poll_until(..., interval_s=0.1)` (no blind long sleeps)
  - Terminates ONLY child PIDs it spawns (never `pkill` / `killall`).

Verifies all 5 states + `--inject-fail` Red->Green against:
  - `out/LOADER.DO_NOT_FLASH.raw`
  - `out/sd_card_package/{Z63ARM.BIN,Z63PATCH.BIN}`
  - `ZH_FULL.HIF`

States:
  1. `state1_no_sd`:
     Empty Slot 2 (`B:\\`). Stock live view works, `0x401A0000` & `0x40194F00` stay all-zero,
     `HOOK` stays `BL(HOOK, LOADER)`, `Z63_UNMAPPED == 0`.
  2. `state2_patch_only`:
     SD (`B:\\`) has `Z63PATCH.BIN` only, NO `Z63ARM.BIN`. Silent stock fallback,
     `0x401A0000` & `0x40194F00` stay all-zero, status word at `0x40194EE0` records error, `Z63_UNMAPPED == 0`.
  3. `state3a_bad_crc`, `state3b_bad_build_id`, `state3c_bad_fw_ver`:
     - (3a) 1-byte flip in `Z63PATCH.BIN` payload -> CRC mismatch -> rejected, `0x401A0000` & `0x40194F00`
            zeroed back out, stock live view intact, status word at `0x40194EE0` records CRC error.
     - (3b) `build_id` mismatch between `Z63ARM.BIN` and `Z63PATCH.BIN` (valid header CRC) -> rejected, stock fallback.
     - (3c) `fw_version = 0x00020100` (C2.01, valid header CRC) -> rejected, stock fallback.
  4. `state4_valid_full`:
     Clean 64 GiB exFAT CFexpress (`A:\\`, zero patch files) + FAT32 SD (`B:\\` with `Z63ARM.BIN`,
     `Z63PATCH.BIN`, `FONTS/ZH_FULL.HIF`, `Z63PROBE.CFG`).
     - Loader loads RAM, switches `HOOK` to `GUARD`, `gate.c` reaches `P_LIVE`.
     - G14 Chinese font loads from `B:\\FONTS\\ZH_FULL.HIF` (`g14_state == 2`, `slot2_size == len(hif)`, 0 tofu).
     - G15 probe writes `B:\\Z63SNAP.TXT` (or `B:\\Z63DIFF.TXT`) on **SD (`B:\\`)** containing custom `Z63PROBE.CFG` entry.
     - H.265 10-bit 4K 3:2 Open Gate (`3840x2560 30p`) switches cleanly and real `PTP 0x920A` recording writes
       a valid 10-bit HEVC `.MOV` to **CFexpress (`A:\\`)** (verified with `ffprobe` + `media_verifier`).
  5. `state5_slot_isolation`:
     Valid SD (`B:\\`) + CFexpress (`A:\\`).
     - Hot-ejecting CFexpress (`qom-set /machine cfexpress-card false`) keeps `z63patch` `P_LIVE` (does NOT disarm).
     - Hot-ejecting SD (`qom-set /machine sd-card false`) triggers native `gate.c` `R_CARD` (14) safe disarm
       back to stock `HOOK == BL(HOOK, POLL)` (`0x9400004D`) and `P_STOCK` (`phase == 4`).
  - `--inject-fail`:
     Runs State 1's strict "no-SD must remain stock & zeroed" verifier against a boot where valid SD card
     files ARE deliberately inserted -> proves the harness genuinely inspects live guest RAM and FAILS (rc=1).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
import zlib
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ISO_ROOT = Path(__file__).resolve().parents[1]
WIN_TOOLS_DIR = Path(os.environ.get("Z63_WIN_TOOLS_DIR", str(ISO_ROOT / "tools")))
REGRESSION_DIR = WIN_TOOLS_DIR / "regression"
WEB_LAB_DIR = WIN_TOOLS_DIR / "web_lab"
C200_HARNESS_DIR = Path(os.environ.get("Z63_QEMU_HARNESS_DIR", str(ISO_ROOT / "qemu_harness")))
P11_DIR = C200_HARNESS_DIR / "results" / "phase11_zhfont_qa"

for _p in (str(C200_HARNESS_DIR), str(WIN_TOOLS_DIR), str(REGRESSION_DIR), str(WEB_LAB_DIR), str(P11_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import mkexfat_card as exfat  # type: ignore[import-not-found]
import verify_deep_record_c200 as deep  # type: ignore[import-not-found]
import verify_h265_og_qa as p7  # type: ignore[import-not-found]
import verify_phase8_stress_qa as p8  # type: ignore[import-not-found]
import verify_phase11_zhfont_qa as p11  # type: ignore[import-not-found]
import verify_phase12_qa as p12  # type: ignore[import-not-found]
import verify_z63patch_qemu as base  # type: ignore[import-not-found]
from ptp_remote import open_ptp_with_retry  # type: ignore[import-not-found]
from qmp_client import (  # type: ignore[import-not-found]
    DEFAULT_SLOTS_DIR,
    MAX_QEMU_SLOTS,
    QMPClient,
    QemuSlotLock,
    poll_until,
    read_live_frame,
    terminate_process,
    wait_for_socket,
)
from web_lab.camera import (  # type: ignore[import-not-found]
    DEFAULT_CARD_SIZE_BYTES,
    ensure_sparse_fat32_template,
    fast_sparse_copy,
)
from web_lab.peripherals import inject_files_into_fat32  # type: ignore[import-not-found]

# ---------------------------------------------------------------------------
# Constants (C2.00 Card-Loader & Gate ABI)
# ---------------------------------------------------------------------------

DEFAULT_QEMU_BIN = Path(os.environ.get("Z63_QEMU_BIN", "qemu-system-aarch64"))
DEFAULT_STAGE_ASSETS = base.DEFAULT_STAGE_ASSETS
DEFAULT_RUN_ROOT = Path(os.environ.get("Z63_RUN_ROOT", "/tmp/z63_card_loader_qa"))
DEFAULT_LOADER_RAW = ISO_ROOT / "out" / "LOADER.DO_NOT_FLASH.raw"
DEFAULT_SD_PKG_DIR = ISO_ROOT / "out" / "sd_card_package"
DEFAULT_HIF = Path(os.environ.get("Z63_FONT_HIF", str(ISO_ROOT / "out" / "ZH_FULL.HIF")))
DEFAULT_OUT_DIR = ISO_ROOT / "out" / "qa_results"

LOADER_VA = 0x40194180
LOADER_STATUS_VA = 0x40194EE0
LOADER_MAGIC = 0x5A36434C  # "Z6CL"
LDR_STATE_IDLE = 0
LDR_STATE_LOADED = 1
LDR_STATE_ERR_NO_ARM = 2
LDR_STATE_ERR_ARM_BAD = 3
LDR_STATE_ERR_NO_PATCH = 4
LDR_STATE_ERR_HDR_BAD = 5
LDR_STATE_ERR_READ = 6
LDR_STATE_ERR_PAYLOAD_CRC = 7
LDR_STATE_ERR_MAP = 8
LDR_STATE_ERR_HOOK = 9
LDR_HDR_DETAIL_FW_VER = 2
LDR_HDR_DETAIL_BUILD_ID = 4

GUARD_VA = 0x40194F00
GUARD_BYTES = 112
PATCH_VA = 0x401A0000
PATCH_BYTES = 0x60000  # 393,216 B
HOOK_VA = 0x4032768C
POLL_VA = 0x403277C0

# C2.00 Card-detect table (`0xA03059AA0`, verified in S43 #245)
DETECT_CF_PRESENT = 0xA03059AA5  # Slot 0 presence byte (1=present, 0=absent)
DETECT_CF_EVENT = 0xA03059AAC    # Slot 0 event_sent byte (1=settled)
DETECT_SD_PRESENT = 0xA03059AB1  # Slot 1 presence byte (1=present, 0=absent)
DETECT_SD_EVENT = 0xA03059AB8    # Slot 1 event_sent byte (1=settled)

Z63_STATE_G15_OFF = 0x918
R_CARD = 14
P_LIVE = 1
P_STOCK = 4

EXFAT_CARD_SIZE_BYTES = 64 * 1024 * 1024 * 1024  # 64 GiB sparse
PROBE_CFG_CONTENT = b"# S43 SD probe test\ns43_ft 0xa03f0aee0 4\n"

ALL_STATES = [
    "state1_no_sd",
    "state2_patch_only",
    "state3a_bad_crc",
    "state3b_bad_build_id",
    "state3c_bad_fw_ver",
    "state4_valid_full",
    "state5_slot_isolation",
    "state6_shutdown_wake",
]

SHUTDOWN_HOOK_VA = 0x40D70A44
SHUTDOWN_STOCK_WORD = 0x9423DEAB  # bl 0x416684F0
WAKE_HOOK_VA = 0x40D71300
WAKE_STOCK_WORD = 0x941055D5      # bl 0x41186A54
GATE_HEADER_VA = 0x401FFF00
PATCH_L3_IDX = 0x1A0
PATCH_PAGES = 96


def encode_aarch64_bl(pc: int, target: int) -> int:
    delta = target - pc
    assert (delta & 3) == 0, f"Unaligned BL delta: 0x{delta:x}"
    imm26 = (delta >> 2) & 0x03FFFFFF
    return 0x94000000 | imm26


BL_HOOK_POLL = encode_aarch64_bl(HOOK_VA, POLL_VA)      # 0x9400004D
BL_HOOK_LOADER = encode_aarch64_bl(HOOK_VA, LOADER_VA)  # 0x97F9B2BD
BL_HOOK_GUARD = encode_aarch64_bl(HOOK_VA, GUARD_VA)    # 0x97F9B61D


# ---------------------------------------------------------------------------
# Helpers: Patch Mutation, Guest Memory Inspection, FAT32 Extraction
# ---------------------------------------------------------------------------

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fp:
        for chunk in iter(lambda: fp.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_loader_status_codes(loader_c: Path) -> Dict[str, int]:
    """Read status code #defines from native/card_loader/loader.c if present."""
    codes: Dict[str, int] = {}
    if not loader_c.is_file():
        return codes
    text = loader_c.read_text(encoding="utf-8", errors="replace")
    for m in re.finditer(
        r"^\s*#define\s+((?:STATUS|ERR|LDR|Z63_LDR)[A-Z0-9_]*)\s+(0x[0-9a-fA-F]+|\d+)u?\b",
        text,
        re.MULTILINE,
    ):
        codes[m.group(1)] = int(m.group(2), 0)
    return codes


def mutate_patch_payload_1byte(patch_bytes: bytes, flip_offset: int = 0xB0 + 0x100) -> bytes:
    """State 3a: Flip 1 byte in patch_blob (header & header_crc32 remain valid -> payload CRC mismatch)."""
    if len(patch_bytes) < flip_offset + 1:
        raise ValueError(f"Z63PATCH.BIN too short ({len(patch_bytes)} B) for flip at 0x{flip_offset:x}")
    buf = bytearray(patch_bytes)
    buf[flip_offset] ^= 0x01
    return bytes(buf)


def mutate_patch_header(
    patch_bytes: bytes,
    *,
    fw_version: Optional[int] = None,
    xor_build_id: int = 0,
) -> bytes:
    """State 3b / 3c: Mutate header field and recompute header_crc32 (+0x3C) so header CRC passes."""
    if len(patch_bytes) < 64:
        raise ValueError(f"Z63PATCH.BIN too short ({len(patch_bytes)} B)")
    buf = bytearray(patch_bytes)
    if fw_version is not None:
        struct.pack_into("<I", buf, 0x08, fw_version)
    if xor_build_id:
        old_bid = struct.unpack_from("<Q", buf, 0x10)[0]
        struct.pack_into("<Q", buf, 0x10, old_bid ^ xor_build_id)
    hdr_crc = zlib.crc32(bytes(buf[:0x3C])) & 0xFFFFFFFF
    struct.pack_into("<I", buf, 0x3C, hdr_crc)
    return bytes(buf)


def qmp_read_u32(qmp: QMPClient, addr: int) -> Optional[int]:
    return deep.qmp_xp_u32(qmp, addr)


def qmp_read_u8(qmp: QMPClient, addr: int) -> Optional[int]:
    return p7.qmp_xp_u8(qmp, addr)


def qmp_read_u64_words(qmp: QMPClient, addr: int, count: int) -> List[int]:
    return base.qmp_xp_u64(qmp, addr, count)


MMU_ROOT_PA = 0xA04F08000
MMU_OA_MASK = 0x0000FFFFFFFFF000


def qmp_va_to_pa(qmp: QMPClient, va: int) -> Optional[int]:
    """Walk C2.00 TTBR0_EL1 (ROOT=0xA04F08000, 39-bit 4KB granule) to translate code VA -> DRAM PA."""
    if va >= 0xA00000000:
        return va
    t = MMU_ROOT_PA
    for level in (1, 2, 3):
        idx = (va >> (39 - 9 * level)) & 0x1FF
        try:
            d = qmp_read_u64_words(qmp, t + idx * 8, 1)[0]
        except Exception:
            return None
        if not (d & 1):
            return None
        if level == 3:
            if (d & 3) != 3:
                return None
            return (d & MMU_OA_MASK) | (va & 0xFFF)
        if (d & 3) == 1:
            bits = 30 if level == 1 else 21
            mask = (1 << bits) - 1
            return (d & MMU_OA_MASK & ~mask) | (va & mask)
        t = d & MMU_OA_MASK
    return None


def qmp_read_va_u32(qmp: QMPClient, va: int) -> Optional[int]:
    pa = qmp_va_to_pa(qmp, va)
    if pa is None:
        return None
    return qmp_read_u32(qmp, pa)


def qmp_read_va_u64_words(qmp: QMPClient, va: int, count: int) -> List[int]:
    pa = qmp_va_to_pa(qmp, va)
    if pa is None:
        return [0] * count
    return qmp_read_u64_words(qmp, pa, count)


def read_loader_telemetry(qmp: QMPClient) -> Dict[str, Any]:
    """Read HOOK instruction, loader diagnostic status block (0x40194EE0..0x40194F00), GUARD/PATCH sample words."""
    hook_word = qmp_read_va_u32(qmp, HOOK_VA)
    status_words = [qmp_read_va_u32(qmp, LOADER_STATUS_VA + i * 4) for i in range(8)]
    guard_words = qmp_read_va_u64_words(qmp, GUARD_VA, 14)  # 112 B = 14 x u64
    patch_head = qmp_read_va_u64_words(qmp, PATCH_VA, 8)    # 64 B at 0x401A0000
    patch_mid = qmp_read_va_u64_words(qmp, PATCH_VA + 0x30000, 4)
    patch_tail = qmp_read_va_u64_words(qmp, PATCH_VA + PATCH_BYTES - 0x100, 8)  # Z63GATE1 header at 0x401FFF00

    guard_all_zero = all(w == 0 for w in guard_words)
    patch_all_zero = all(w == 0 for w in patch_head) and all(w == 0 for w in patch_mid) and all(w == 0 for w in patch_tail)
    hook_bl_target: Optional[int] = None
    if hook_word is not None and (hook_word & 0xFC000000) == 0x94000000:
        imm26 = hook_word & 0x03FFFFFF
        if imm26 & 0x02000000:
            imm26 -= 0x04000000
        hook_bl_target = HOOK_VA + (imm26 << 2)
    hook_state = (
        "POLL" if hook_word == BL_HOOK_POLL else
        "LOADER" if hook_word == BL_HOOK_LOADER else
        "GUARD" if hook_word == BL_HOOK_GUARD else
        "ARMED" if (hook_bl_target is not None and PATCH_VA <= hook_bl_target < PATCH_VA + PATCH_BYTES) else
        f"OTHER(0x{hook_word:08x})" if hook_word is not None else "NONE"
    )
    return {
        "hook_word": f"0x{hook_word:08x}" if hook_word is not None else None,
        "hook_state": hook_state,
        "status_magic": status_words[0],
        "status_magic_hex": f"0x{status_words[0]:08x}" if status_words[0] is not None else None,
        "status_state": status_words[1],
        "status_settle": status_words[2],
        "status_tries": status_words[3],
        "status_detail": status_words[4],
        "status_detail_hex": f"0x{status_words[4]:08x}" if status_words[4] is not None else None,
        "status_expected_crc": f"0x{status_words[5]:08x}" if status_words[5] is not None else None,
        "status_polls": status_words[6],
        "status_block": [f"0x{w:08x}" if w is not None else None for w in status_words],
        "guard_all_zero": guard_all_zero,
        "patch_all_zero": patch_all_zero,
        "patch_head_hex": [f"0x{w:016x}" for w in patch_head[:2]],
        "patch_gate_hdr_hex": [f"0x{w:016x}" for w in patch_tail[:2]],
        "detect_cf_present": qmp_read_u8(qmp, DETECT_CF_PRESENT),
        "detect_cf_event": qmp_read_u8(qmp, DETECT_CF_EVENT),
        "detect_sd_present": qmp_read_u8(qmp, DETECT_SD_PRESENT),
        "detect_sd_event": qmp_read_u8(qmp, DETECT_SD_EVENT),
    }


def extract_file_via_cfread(img_path: Path, card_rel_path: str, out_dir: Path) -> Optional[Path]:
    """Read-only extraction of a file from FAT32/exFAT image using tools/cfread.py."""
    cfread = WIN_TOOLS_DIR / "cfread.py"
    out_dir.mkdir(parents=True, exist_ok=True)
    fname = Path(card_rel_path).name
    proc = subprocess.run(
        [sys.executable, str(cfread), "get", str(img_path), "--dest", str(out_dir), "--glob", fname],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        return None
    for p in out_dir.rglob("*"):
        if p.is_file() and p.name.upper() == fname.upper():
            return p
    return None


def list_card_via_cfread(img_path: Path) -> List[str]:
    cfread = WIN_TOOLS_DIR / "cfread.py"
    proc = subprocess.run(
        [sys.executable, str(cfread), "ls", str(img_path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=30,
    )
    if proc.returncode != 0:
        return []
    return [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]


def _gdb_pkt(payload: bytes) -> bytes:
    ck = sum(payload) & 0xFF
    return b"$" + payload + f"#{ck:02x}".encode("ascii")


def gdb_write_mem(gdb_sock: Path, addr: int, data: bytes, timeout_s: float = 5.0) -> None:
    import socket as _sock
    with _sock.socket(_sock.AF_UNIX, _sock.SOCK_STREAM) as s:
        s.settimeout(timeout_s)
        s.connect(str(gdb_sock))
        s.sendall(_gdb_pkt(f"M{addr:x},{len(data):x}:{data.hex()}".encode("ascii")))
        resp = b""
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            chunk = s.recv(256)
            if not chunk:
                break
            resp += chunk
            if b"$OK#" in resp or b"$E" in resp:
                break
        if b"$OK#" not in resp:
            raise RuntimeError(f"GDB write at 0x{addr:x} failed: {resp!r}")


def read_gate_table_records(qmp: QMPClient) -> List[Dict[str, int]]:
    """Read all records from Z63GATE1 install table at 0x401FFF00 while PATCH_VA is mapped."""
    hdr = qmp_read_va_u64_words(qmp, GATE_HEADER_VA, 8)
    if hdr[0] != 0x314554414733365A:
        raise RuntimeError(f"Z63GATE1 header magic mismatch: 0x{hdr[0]:016x}")
    tbl_va = hdr[4] & 0xFFFFFFFF
    cnt = (hdr[4] >> 32) & 0xFFFFFFFF
    recs: List[Dict[str, int]] = []
    for i in range(cnt):
        w = qmp_read_va_u64_words(qmp, tbl_va + i * 40, 5)
        recs.append({
            "idx": i,
            "kind": w[0] & 0xFF,
            "flags": (w[1] >> 8) & 0xFF,
            "addr": w[2],
            "old": w[3],
            "new": w[4],
        })
    return recs


def build_s43_qemu_cmd(
    qemu_bin: Path,
    stage_assets: Path,
    run_dir: Path,
    run_label: str,
    *,
    attach_sd: bool,
    usb_sock: Optional[Path] = None,
    enable_movie_pipeline: bool = False,
    pwr_wake: bool = False,
    gdb_sock: Optional[Path] = None,
) -> List[str]:
    cmd = deep.build_movie_qemu_cmd(
        qemu_bin,
        stage_assets,
        run_dir,
        run_label,
        usb_sock=usb_sock,
        enable_movie_pipeline=enable_movie_pipeline,
    )
    if attach_sd:
        m_idx = cmd.index("-machine")
        cmd[m_idx + 1] = cmd[m_idx + 1] + ",sd-card=on"
        cmd.extend(["-drive", f"if=sd,format=raw,file={run_dir / 'sd.raw'}"])
    if pwr_wake:
        m_idx = cmd.index("-machine")
        cmd[m_idx + 1] = cmd[m_idx + 1] + ",pwr-wake=on"
    if gdb_sock is not None:
        cmd.extend(["-gdb", f"unix:{gdb_sock},server=on,wait=off"])
    return cmd


def prepare_s43_run(
    run_dir: Path,
    loader_raw: Path,
    stage_assets: Path,
    snor_src: Path,
    *,
    cf_fs: str = "fat32",
    cf_files: Optional[Dict[str, bytes]] = None,
    sd_files: Optional[Dict[str, bytes]] = None,
) -> Dict[str, Any]:
    run_dir.mkdir(parents=True, exist_ok=True)
    bios_dst = run_dir / "bios.bi"
    nand_dst = run_dir / "nand.img"
    snor_dst = run_dir / "snor_user.bin"
    cf_dst = run_dir / "cf.raw"

    shutil.copy2(loader_raw, bios_dst)
    os.chmod(bios_dst, 0o644)
    shutil.copy2(stage_assets / "nand.img", nand_dst)
    os.chmod(nand_dst, 0o644)
    shutil.copy2(snor_src, snor_dst)
    os.chmod(snor_dst, 0o644)

    tmpl_dir = run_dir.parent / "_s43_templates"
    if cf_fs == "exfat":
        tmpl = exfat.ensure_sparse_exfat_template(tmpl_dir, size_bytes=EXFAT_CARD_SIZE_BYTES, label="Z63EXFAT")
        fast_sparse_copy(tmpl, cf_dst, mode=0o644)
        if cf_files:
            exfat.inject_files_into_exfat(cf_dst, cf_files)
    else:
        tmpl = ensure_sparse_fat32_template(tmpl_dir, size_bytes=DEFAULT_CARD_SIZE_BYTES)
        fast_sparse_copy(tmpl, cf_dst, mode=0o644)
        if cf_files:
            inject_files_into_fat32(cf_dst, cf_files)

    info: Dict[str, Any] = {
        "run_dir": str(run_dir),
        "cf_fs": cf_fs,
        "cf_files": {k: len(v) for k, v in (cf_files or {}).items()},
        "sd_attached": sd_files is not None,
    }
    if sd_files is not None:
        sd_dst = run_dir / "sd.raw"
        sd_tmpl = ensure_sparse_fat32_template(tmpl_dir, size_bytes=DEFAULT_CARD_SIZE_BYTES)
        fast_sparse_copy(sd_tmpl, sd_dst, mode=0o644)
        if sd_files:
            inject_files_into_fat32(sd_dst, sd_files)
        info["sd_files"] = {k: len(v) for k, v in sd_files.items()}
    return info


def wait_first_non_black(live_path: Path, proc: subprocess.Popen, timeout_s: float = 45.0) -> Dict[str, Any]:
    def _nb() -> Optional[Dict[str, Any]]:
        if proc.poll() is not None:
            raise RuntimeError(f"QEMU exited early rc={proc.returncode}")
        lf = read_live_frame(live_path, include_pixels=True)
        if not lf or lf.get("frames", 0) < 1:
            return None
        m = base.analyze_live_pixels(int(lf["width"]), int(lf["height"]), lf["pixels"])
        return lf if (m.get("valid") and m.get("non_black")) else None

    lf0 = poll_until(_nb, timeout_s=timeout_s, interval_s=0.1, desc="first non-black frame")
    if lf0 is None:
        raise RuntimeError(f"Boot timed out after {timeout_s:.1f}s waiting for first non-black frame")
    return lf0


# ---------------------------------------------------------------------------
# Individual State Runners
# ---------------------------------------------------------------------------

def run_state(
    *,
    state_name: str,
    loader_raw: Path,
    arm_bytes: bytes,
    patch_bytes: bytes,
    hif_bytes: Optional[bytes],
    qemu_bin: Path,
    stage_assets: Path,
    snor_src: Path,
    run_root: Path,
    out_dir: Path,
    pub_word_addr: int = base.Z63_DEFAULT_PUB_WORD,
    rec_wait_s: float = 18.0,
    inject_fail: bool = False,
    keep_run_dir: bool = False,
) -> Dict[str, Any]:
    t0 = time.monotonic()
    run_dir = run_root / f"s43_{os.getpid()}_{state_name}{'_injfail' if inject_fail else ''}"
    case_out = out_dir / f"{state_name}{'_inject_fail' if inject_fail else ''}"
    case_out.mkdir(parents=True, exist_ok=True)

    # Determine card contents for this state
    cf_fs = "fat32"
    cf_files: Dict[str, bytes] = {}
    sd_files: Optional[Dict[str, bytes]] = None
    enable_movie_pipeline = False
    usb_sock: Optional[Path] = None

    if state_name == "state1_no_sd":
        if inject_fail:
            # Deliberate Red->Green fault injection: insert valid SD card while running State 1's
            # "must remain stock & zeroed" verifier -> verifier MUST catch the violation and fail!
            sd_files = {"Z63ARM.BIN": arm_bytes, "Z63PATCH.BIN": patch_bytes}
        else:
            sd_files = None
    elif state_name == "state2_patch_only":
        sd_files = {"Z63PATCH.BIN": patch_bytes}
    elif state_name == "state3a_bad_crc":
        sd_files = {"Z63ARM.BIN": arm_bytes, "Z63PATCH.BIN": mutate_patch_payload_1byte(patch_bytes)}
    elif state_name == "state3b_bad_build_id":
        sd_files = {"Z63ARM.BIN": arm_bytes, "Z63PATCH.BIN": mutate_patch_header(patch_bytes, xor_build_id=1)}
    elif state_name == "state3c_bad_fw_ver":
        sd_files = {"Z63ARM.BIN": arm_bytes, "Z63PATCH.BIN": mutate_patch_header(patch_bytes, fw_version=0x00020100)}
    elif state_name == "state4_valid_full":
        if hif_bytes is None:
            raise FileNotFoundError("ZH_FULL.HIF is required for state4_valid_full")
        cf_fs = "exfat"
        cf_files = {}  # Strictly empty CFexpress: proves all patch/font/probe inputs come from SD B:\
        sd_files = {
            "Z63ARM.BIN": arm_bytes,
            "Z63PATCH.BIN": patch_bytes,
            "FONTS/ZH_FULL.HIF": hif_bytes,
            "Z63PROBE.CFG": PROBE_CFG_CONTENT,
        }
        enable_movie_pipeline = True
        usb_sock = run_dir / "usb.sock"
    elif state_name == "state5_slot_isolation":
        sd_files = {"Z63ARM.BIN": arm_bytes, "Z63PATCH.BIN": patch_bytes}
    elif state_name == "state6_shutdown_wake":
        sd_files = {"Z63ARM.BIN": arm_bytes, "Z63PATCH.BIN": patch_bytes}
    else:
        raise ValueError(f"Unknown state: {state_name}")

    gdb_sock = (run_dir / "gdb.sock") if state_name == "state6_shutdown_wake" else None
    prep_info = prepare_s43_run(
        run_dir,
        loader_raw,
        stage_assets,
        snor_src,
        cf_fs=cf_fs,
        cf_files=cf_files,
        sd_files=sd_files,
    )
    cmd = build_s43_qemu_cmd(
        qemu_bin,
        stage_assets,
        run_dir,
        f"z63-{state_name}",
        attach_sd=(sd_files is not None),
        usb_sock=usb_sock,
        enable_movie_pipeline=enable_movie_pipeline,
        pwr_wake=(state_name == "state6_shutdown_wake"),
        gdb_sock=gdb_sock,
    )

    stderr_path = run_dir / "stderr.log"
    qmp_sock = run_dir / "qmp.sock"
    live_path = run_dir / "live.bin"

    extra: Dict[str, Any] = {"prep": prep_info, "inject_fail": inject_fail}
    captures: List[Dict[str, Any]] = []
    loader_tel_final: Dict[str, Any] = {}
    gate_final: Dict[str, Any] = {}
    font_final: Dict[str, Any] = {}
    err_msg: Optional[str] = None
    exit_rc: Optional[int] = None
    first_frame_s: Optional[float] = None

    with QemuSlotLock(slots_dir=DEFAULT_SLOTS_DIR, max_slots=MAX_QEMU_SLOTS, label=f"s43-{state_name}") as slot:
        proc: Optional[subprocess.Popen] = None
        qmp: Optional[QMPClient] = None
        with stderr_path.open("wb") as err_fp:
            try:
                t_boot = time.monotonic()
                proc = slot.popen(cmd, cwd=str(run_dir), stdout=subprocess.DEVNULL, stderr=err_fp)
                wait_for_socket(qmp_sock, timeout_s=15.0, proc=proc)
                qmp = QMPClient(qmp_sock, timeout_s=10.0)

                lf0 = wait_first_non_black(live_path, proc, timeout_s=45.0)
                first_frame_s = round(time.monotonic() - t_boot, 3)
                base.save_live_frame_png(lf0, case_out / "00_boot_lv.png")
                cur_seq = int(lf0.get("seq", 0))

                # ----------------------------------------------------------
                # Negative / Fallback States (1, 2, 3a, 3b, 3c)
                # ----------------------------------------------------------
                if state_name in ("state1_no_sd", "state2_patch_only", "state3a_bad_crc", "state3b_bad_build_id", "state3c_bad_fw_ver"):
                    if sd_files is not None:
                        # Wait for SD card detect to settle AND loader to latch status (or arm in inject_fail)
                        poll_until(
                            lambda: (
                                (qmp_read_u8(qmp, DETECT_SD_PRESENT) == 1)
                                and (qmp_read_u8(qmp, DETECT_SD_EVENT) == 1)
                            ),
                            timeout_s=20.0,
                            interval_s=0.1,
                            desc="SD detect settle",
                        )
                        poll_until(
                            lambda: (
                                (st := qmp_read_va_u32(qmp, LOADER_STATUS_VA + 4)) is not None and st != LDR_STATE_IDLE
                            ),
                            timeout_s=25.0,
                            interval_s=0.1,
                            desc="loader status.state != IDLE",
                        )
                        # Let a few more poll cycles run to verify stability / rollback completion
                        t_settle = time.monotonic()
                        poll_until(
                            lambda: (time.monotonic() - t_settle >= 2.0) or (proc.poll() is not None),
                            timeout_s=3.0,
                            interval_s=0.1,
                            desc="post-latch settle",
                        )
                    else:
                        # State 1 (no SD): wait for CFexpress settle + 3s stock liveview stability
                        poll_until(
                            lambda: (qmp_read_u8(qmp, DETECT_CF_EVENT) == 1),
                            timeout_s=15.0,
                            interval_s=0.1,
                            desc="CF detect settle",
                        )
                        t_settle = time.monotonic()
                        poll_until(
                            lambda: (time.monotonic() - t_settle >= 3.0) or (proc.poll() is not None),
                            timeout_s=4.0,
                            interval_s=0.1,
                            desc="no-sd stock settle",
                        )

                    lf_end = read_live_frame(live_path, include_pixels=True) or lf0
                    extra["live_end_metrics"] = base.save_live_frame_png(lf_end, case_out / "01_stock_lv_end.png")
                    loader_tel_final = read_loader_telemetry(qmp)
                    gate_final = base.read_gate_status(qmp, pub_word_addr)

                # ----------------------------------------------------------
                # State 4: Full Valid SD Hot-Load + G14 Font + G15 Probe + H.265 3:2 OG PTP Recording
                # ----------------------------------------------------------
                elif state_name == "state4_valid_full":
                    # Wait for loader to switch HOOK -> GUARD and gate.c to reach P_LIVE
                    polled_hook = poll_until(
                        lambda: qmp_read_va_u32(qmp, HOOK_VA) == BL_HOOK_GUARD,
                        timeout_s=30.0,
                        interval_s=0.1,
                        desc="HOOK -> GUARD",
                    )
                    extra["hook_switched_to_guard"] = bool(polled_hook)
                    polled_gate = poll_until(
                        lambda: (st if (st := base.read_gate_status(qmp, pub_word_addr)).get("gate_armed") else None),
                        timeout_s=35.0,
                        interval_s=0.1,
                        desc="gate P_LIVE",
                    )
                    gate_init = polled_gate if polled_gate is not None else base.read_gate_status(qmp, pub_word_addr)
                    extra["gate_init"] = gate_init
                    if not gate_init.get("gate_armed"):
                        loader_tel_final = read_loader_telemetry(qmp)
                        raise RuntimeError(f"State 4 gate did not reach P_LIVE: {gate_init} | loader={loader_tel_final}")
                    gate_page_va = int(str(gate_init.get("pub_word_value") or "0"), 16)
                    extra["loader_after_arm"] = read_loader_telemetry(qmp)

                    # Switch mode dial U2 -> M Photo before menu config
                    qmp.qom_set("/machine", "mcu-keys", "mode=M:lever=photo")
                    poll_until(lambda: False, timeout_s=1.2, interval_s=0.1, desc="mode dial settle")
                    qmp.qom_set("/machine", "mcu-keys", "")
                    lf_m = read_live_frame(live_path, include_pixels=True)
                    if lf_m is not None:
                        cur_seq = int(lf_m.get("seq", cur_seq))
                    tel0 = p12.read_p12_telemetry(qmp)
                    init_ft = tel0.get("file_type_raw")
                    extra["telemetry_init"] = tel0

                    # 4A: Open MENU -> verify G14 Chinese font loads from B:\FONTS\ZH_FULL.HIF
                    cur_seq, _ = deep.send_key_sequence(qmp, live_path, [("menu", None)], case_out, cur_seq, run_tofu=False)
                    poll_until(
                        lambda: p11.read_font_table_state(qmp, gate_page_va).get("g14_state") == 2,
                        timeout_s=15.0,
                        interval_s=0.1,
                        desc="g14 zh_full load from B:\\",
                    )
                    poll_until(lambda: False, timeout_s=0.5, interval_s=0.1, desc="menu post-g14 settle")
                    font_final = p11.read_font_table_state(qmp, gate_page_va)
                    font_final["g14_cache_cnt"] = qmp_read_u32(qmp, p12.G14_CACHE_CNT_ADDR)
                    extra["font_after_menu"] = font_final

                    # 4B: Navigate to Video Shooting Menu -> H.265 10-bit (ft=3) -> N-Log -> 3840x2560 30p (0x3118)
                    cur_seq, recs_vm = deep.send_key_sequence(
                        qmp, live_path, deep.enter_video_menu_steps()[1:], case_out, cur_seq, run_tofu=True
                    )
                    captures.extend(recs_vm)
                    ft_nav = deep._filetype_nav_steps(init_ft, 3, "01a_ft_h265_10bit")
                    steps_h265 = [("down", None)] * 4 + [("right", None)] + ft_nav + [
                        ("right", None), ("down", None), ("down", None),  # HLG -> N-Log
                        ("ok", "01b_h265_nlog_confirmed"),
                        ("down", None),  # row 5: 画面尺寸/帧频
                    ]
                    cur_seq, recs_ft = deep.send_key_sequence(qmp, live_path, steps_h265, case_out, cur_seq, run_tofu=True)
                    captures.extend(recs_ft)
                    poll_until(lambda: False, timeout_s=0.4, interval_s=0.1, desc="framesize row settle")
                    cur_seq, nav_rec = p12.select_framesize_row_p12(
                        qmp, live_path, case_out, cur_seq, ft=3, target_row_id=0x3118,
                        tag_prefix="02_h265_og_30p", captures=captures,
                    )
                    extra["nav_h265_og_30p"] = nav_rec

                    # 4C: Navigate from Video Shooting Menu (Tab 1) -> Setup Menu (Tab 4) -> Row 50 (G15 Probe) -> SNAP
                    # In snor.bin, Setup Menu cursor starts at row 4 (时区和日期); 4x `up` reaches row 0 (格式化存储卡), 5th `up` wraps to row 50 (诊断探针).
                    steps_g15: List[Tuple[str, Optional[str]]] = [
                        ("left", None),
                        ("down", None),
                        ("down", None),
                        ("down", None),
                        ("right", None),
                        ("up", None),
                        ("up", None),
                        ("up", None),
                        ("up", None),
                        ("up", "03a_setup_probe_row"),
                        ("right", "03b_probe_submenu"),
                        ("down", "03c_probe_snap_focus"),
                        ("ok", "03d_probe_snap_selected"),
                    ]
                    cur_seq, recs_g15 = deep.send_key_sequence(qmp, live_path, steps_g15, case_out, cur_seq, run_tofu=True)
                    captures.extend(recs_g15)

                    # Poll G15 state word (p + Z63_STATE_G15) until snap_cnt >= 1 (bits 16..23)
                    g15_word = poll_until(
                        lambda: (
                            w if ((w := qmp_read_u32(qmp, gate_page_va + Z63_STATE_G15_OFF)) is not None and ((w >> 16) & 0xFF) >= 1)
                            else None
                        ),
                        timeout_s=15.0,
                        interval_s=0.1,
                        desc="G15 SNAP write to B:\\Z63SNAP.TXT",
                    )
                    extra["g15_state_word"] = f"0x{g15_word:08x}" if g15_word is not None else None
                    extra["g15_snap_cnt"] = ((g15_word >> 16) & 0xFF) if g15_word is not None else 0

                    # Close menu back to Live View (2x menu from inside Setup Menu)
                    cur_seq, _ = deep.send_key_sequence(qmp, live_path, [("menu", None), ("menu", None)], case_out, cur_seq, run_tofu=False)
                    p12.wait_non_black_lv(live_path, timeout_s=12.0)

                    # 4D: Attach USB & open PTP -> Movie LV -> real PTP 0x920A recording onto CFexpress (A:\)
                    qmp.qom_set("/machine", "usb-cable", True)
                    poll_until(lambda: False, timeout_s=2.5, interval_s=0.1, desc="usb attach")
                    ptp = open_ptp_with_retry(usb_sock, poll_int=True, retries=3, import_retries=15, retry_delay_s=2.0)
                    z9_path = deep.find_z9lab_qom_path(qmp)
                    try:
                        lv_ok = p8.enter_movie_lv(qmp, z9_path)
                        extra["ptp_movie_lv_ready"] = lv_ok
                        extra["telemetry_in_movie_lv"] = p12.read_p12_telemetry(qmp)
                        extra["clip_rec"] = p8.record_one_clip_ptp(
                            ptp, qmp, z9_path, proc, live_path, case_out, "04_h265_og_recording.png",
                            rec_wait_s=rec_wait_s, min_pics=35,
                        )
                    finally:
                        try:
                            ptp.close_session()
                        except Exception:
                            pass
                        ptp.close()

                    loader_tel_final = read_loader_telemetry(qmp)
                    gate_final = base.read_gate_status(qmp, pub_word_addr)
                    font_final = p11.read_font_table_state(qmp, gate_page_va)
                    font_final["g14_cache_cnt"] = qmp_read_u32(qmp, p12.G14_CACHE_CNT_ADDR)

                # ----------------------------------------------------------
                # State 5: Slot Isolation (CFexpress eject keeps P_LIVE) & SD Removal Disarm (R_CARD)
                # ----------------------------------------------------------
                elif state_name == "state5_slot_isolation":
                    polled_gate = poll_until(
                        lambda: (st if (st := base.read_gate_status(qmp, pub_word_addr)).get("gate_armed") else None),
                        timeout_s=35.0,
                        interval_s=0.1,
                        desc="state5 gate P_LIVE",
                    )
                    gate_init = polled_gate if polled_gate is not None else base.read_gate_status(qmp, pub_word_addr)
                    extra["gate_init"] = gate_init
                    extra["loader_init"] = read_loader_telemetry(qmp)
                    if not gate_init.get("gate_armed"):
                        loader_tel_final = read_loader_telemetry(qmp)
                        raise RuntimeError(f"State 5 gate did not arm: {gate_init} | loader={loader_tel_final}")
                    gate_page_va = int(str(gate_init.get("pub_word_value") or "0"), 16)

                    # Step 5a: Hot-eject CFexpress (A:\) alone -> MUST stay P_LIVE!
                    qmp.qom_set("/machine", "cfexpress-card", False)
                    cf_gone = poll_until(
                        lambda: qmp_read_u8(qmp, DETECT_CF_PRESENT) == 0,
                        timeout_s=15.0,
                        interval_s=0.1,
                        desc="CFexpress detect == 0",
                    )
                    # Wait 2.5s across multiple card-detect polls to prove gate.c does NOT disarm
                    t_cf = time.monotonic()
                    poll_until(
                        lambda: (time.monotonic() - t_cf >= 2.5) or (proc.poll() is not None),
                        timeout_s=3.5,
                        interval_s=0.1,
                        desc="CFexpress-out stability",
                    )
                    gate_after_cf = base.read_gate_status(qmp, pub_word_addr)
                    loader_after_cf = read_loader_telemetry(qmp)
                    extra["step5a_cf_ejected"] = {
                        "detect_cf_dropped": bool(cf_gone),
                        "gate": gate_after_cf,
                        "loader": loader_after_cf,
                    }

                    # Step 5b: Hot-eject SD (B:\) -> MUST trigger native gate.c R_CARD (14) disarm to BL(HOOK, POLL)!
                    qmp.qom_set("/machine", "sd-card", False)
                    disarmed = poll_until(
                        lambda: (
                            (qmp_read_u8(qmp, DETECT_SD_PRESENT) == 0)
                            and (qmp_read_va_u32(qmp, HOOK_VA) == BL_HOOK_POLL)
                            and (not base.read_gate_status(qmp, pub_word_addr).get("in_dram_page"))
                        ),
                        timeout_s=20.0,
                        interval_s=0.1,
                        desc="SD eject -> R_CARD disarm to stock POLL",
                    )
                    old_g_word = qmp_read_u32(qmp, gate_page_va + base.Z63_GATE_OFF + 4)
                    extra["step5b_sd_disarmed_polled"] = bool(disarmed)
                    extra["step5b_old_gate_page"] = {
                        "gate_page_va": f"0x{gate_page_va:x}",
                        "g_word": f"0x{old_g_word:08x}" if old_g_word is not None else None,
                        "phase": (old_g_word & 0xF) if old_g_word is not None else None,
                        "reason": ((old_g_word >> 8) & 0xFF) if old_g_word is not None else None,
                    }
                    lf_end = read_live_frame(live_path, include_pixels=True) or lf0
                    extra["live_end_metrics"] = base.save_live_frame_png(lf_end, case_out / "02_after_sd_disarm_lv.png")
                    loader_tel_final = read_loader_telemetry(qmp)
                    gate_final = base.read_gate_status(qmp, pub_word_addr)

                # ----------------------------------------------------------
                # State 6: S44 Soft Power-Off / Standby-Wake Clean Restore & Multi-Cycle Re-Arm
                # ----------------------------------------------------------
                elif state_name == "state6_shutdown_wake":
                    manifest_path = loader_raw.parent / "cardloader_manifest.json"
                    manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
                    cleanup_va = int(manifest_data["loader"]["symbols"]["z63_cleanup_all"]["va"], 16)
                    assert gdb_sock is not None
                    wait_for_socket(gdb_sock, timeout_s=10.0, proc=proc)

                    polled_gate0 = poll_until(
                        lambda: (st if (st := base.read_gate_status(qmp, pub_word_addr)).get("gate_armed") else None),
                        timeout_s=35.0,
                        interval_s=0.1,
                        desc="state6 boot0 P_LIVE",
                    )
                    gate0 = polled_gate0 if polled_gate0 is not None else base.read_gate_status(qmp, pub_word_addr)
                    if not gate0.get("gate_armed"):
                        raise RuntimeError(f"State 6 boot0 did not arm: {gate0}")

                    recs = read_gate_table_records(qmp)
                    k_code_recs = [r for r in recs if r["kind"] == 2]
                    k_data_recs = [r for r in recs if r["kind"] in (1, 3, 4)]
                    sd_hook0 = qmp_read_va_u32(qmp, SHUTDOWN_HOOK_VA)
                    wk_hook0 = qmp_read_va_u32(qmp, WAKE_HOOK_VA)
                    extra["boot0"] = {
                        "gate": gate0,
                        "loader": read_loader_telemetry(qmp),
                        "sd_hook": f"0x{sd_hook0:08x}" if sd_hook0 is not None else None,
                        "wk_hook": f"0x{wk_hook0:08x}" if wk_hook0 is not None else None,
                        "k_code_count": len(k_code_recs),
                        "rf_pin_count": sum(1 for r in k_code_recs if r["flags"] & 4),
                    }

                    # Walk L3 table of PATCH_VA once so Cycle 2 can simulate Option B (PTEs already reset to XIP NOR)
                    l1_d = qmp_read_u64_words(qmp, MMU_ROOT_PA + ((PATCH_VA >> 30) & 511) * 8, 1)[0]
                    l2_d = qmp_read_u64_words(qmp, (l1_d & MMU_OA_MASK) + ((PATCH_VA >> 21) & 511) * 8, 1)[0]
                    patch_l3_pa = l2_d & MMU_OA_MASK
                    pte0_attr = qmp_read_u64_words(qmp, patch_l3_pa + PATCH_L3_IDX * 8, 1)[0] & ~MMU_OA_MASK

                    cycle_reports: List[Dict[str, Any]] = []
                    for cyc_idx in (1, 2):
                        qmp.command("stop")
                        hook_alias_va = qmp_va_to_pa(qmp, HOOK_VA)
                        assert hook_alias_va is not None
                        bl_cleanup = encode_aarch64_bl(HOOK_VA, cleanup_va)
                        gdb_write_mem(gdb_sock, hook_alias_va + 0x400000000, struct.pack("<I", bl_cleanup))
                        qmp.command("cont")

                        cleaned = poll_until(
                            lambda: (
                                qmp_read_va_u32(qmp, HOOK_VA) == BL_HOOK_LOADER
                                and qmp_read_va_u32(qmp, SHUTDOWN_HOOK_VA) == SHUTDOWN_STOCK_WORD
                                and qmp_read_va_u32(qmp, WAKE_HOOK_VA) == WAKE_STOCK_WORD
                            ),
                            timeout_s=10.0,
                            interval_s=0.1,
                            desc=f"cycle{cyc_idx} z63_cleanup_all complete",
                        )
                        qmp.command("stop")
                        tel_clean = read_loader_telemetry(qmp)
                        k_code_mismatches = []
                        for r in k_code_recs:
                            live_w = qmp_read_va_u32(qmp, r["addr"])
                            if live_w != (r["old"] & 0xFFFFFFFF):
                                k_code_mismatches.append((hex(r["addr"]), hex(live_w or 0), hex(r["old"] & 0xFFFFFFFF)))
                        for r in k_data_recs:
                            if r["kind"] == 4:
                                gdb_write_mem(gdb_sock, r["addr"], struct.pack("<H", r["old"] & 0xFFFF))
                            else:
                                gdb_write_mem(gdb_sock, r["addr"], struct.pack("<Q", r["old"]))
                        qmp.command("cont")

                        gate_re = poll_until(
                            lambda: (st if (st := base.read_gate_status(qmp, pub_word_addr)).get("gate_armed") else None),
                            timeout_s=35.0,
                            interval_s=0.1,
                            desc=f"cycle{cyc_idx} re-arm P_LIVE",
                        )
                        gate_re = gate_re if gate_re is not None else base.read_gate_status(qmp, pub_word_addr)
                        sd_re = qmp_read_va_u32(qmp, SHUTDOWN_HOOK_VA)
                        wk_re = qmp_read_va_u32(qmp, WAKE_HOOK_VA)
                        cycle_reports.append({
                            "cycle": cyc_idx,
                            "mode": "option_a_pre_shutdown",
                            "cleanup_polled": bool(cleaned),
                            "post_cleanup_hook": tel_clean["hook_state"],
                            "post_cleanup_status_zero": (
                                tel_clean["status_state"] == 0
                                and tel_clean["status_block"][7] == "0x00000000"
                            ),
                            "post_cleanup_guard_zero": bool(tel_clean["guard_all_zero"]),
                            "post_cleanup_patch_zero": bool(tel_clean["patch_all_zero"]),
                            "k_code_mismatches": k_code_mismatches,
                            "rearmed_gate_live": bool(gate_re.get("gate_armed") and gate_re.get("phase") == P_LIVE and gate_re.get("fault") == 0),
                            "rearmed_sd_hook_armed": sd_re is not None and sd_re != SHUTDOWN_STOCK_WORD,
                            "rearmed_wk_hook_armed": wk_re is not None and wk_re != WAKE_STOCK_WORD,
                        })
                    extra["live_cleanup_cycles"] = cycle_reports

                    # Option B (ALIAS_L1 + sp[7] post-PTE-reset fallback proof):
                    # Eject SD so gate.c disarms to POLL while leaving the 2 RF_PIN deny hooks + sp[7] + sd/wk hooks,
                    # then reset all 96 L3 PTEs to stock XIP NOR and invoke z63_cleanup_all()!
                    qmp.qom_set("/machine", "sd-card", False)
                    poll_until(
                        lambda: qmp_read_va_u32(qmp, HOOK_VA) == BL_HOOK_POLL,
                        timeout_s=20.0,
                        interval_s=0.1,
                        desc="option_b pre-disarm to POLL",
                    )
                    qmp.command("stop")
                    stock_ptes = b"".join(
                        struct.pack("<Q", pte0_attr | (PATCH_VA + (i << 12)))
                        for i in range(PATCH_PAGES)
                    )
                    gdb_write_mem(gdb_sock, patch_l3_pa + PATCH_L3_IDX * 8, stock_ptes)
                    hook_alias_va = qmp_va_to_pa(qmp, HOOK_VA)
                    assert hook_alias_va is not None
                    gdb_write_mem(gdb_sock, hook_alias_va + 0x400000000, struct.pack("<I", encode_aarch64_bl(HOOK_VA, cleanup_va)))
                    qmp.command("cont")
                    optb_cleaned = poll_until(
                        lambda: (
                            qmp_read_va_u32(qmp, HOOK_VA) == BL_HOOK_LOADER
                            and qmp_read_va_u32(qmp, SHUTDOWN_HOOK_VA) == SHUTDOWN_STOCK_WORD
                            and qmp_read_va_u32(qmp, WAKE_HOOK_VA) == WAKE_STOCK_WORD
                        ),
                        timeout_s=10.0,
                        interval_s=0.1,
                        desc="option_b z63_cleanup_all complete",
                    )
                    tel_optb = read_loader_telemetry(qmp)
                    rf_pin_mismatches = []
                    for r in k_code_recs:
                        if r["flags"] & 4:
                            live_w = qmp_read_va_u32(qmp, r["addr"])
                            if live_w != (r["old"] & 0xFFFFFFFF):
                                rf_pin_mismatches.append((hex(r["addr"]), hex(live_w or 0), hex(r["old"] & 0xFFFFFFFF)))
                    extra["option_b_fallback"] = {
                        "cleanup_polled": bool(optb_cleaned),
                        "hook_state": tel_optb["hook_state"],
                        "status_zero": all(w == "0x00000000" for w in tel_optb["status_block"]),
                        "guard_zero": bool(tel_optb["guard_all_zero"]),
                        "patch_zero": bool(tel_optb["patch_all_zero"]),
                        "rf_pin_mismatches": rf_pin_mismatches,
                    }

                    # Re-insert SD so camera re-arms to live P_LIVE BEFORE hardware pwr-standby -> pwr-key!
                    qmp.qom_set("/machine", "sd-card", True)
                    gate_pre_pwr = poll_until(
                        lambda: (st if (st := base.read_gate_status(qmp, pub_word_addr)).get("gate_armed") else None),
                        timeout_s=35.0,
                        interval_s=0.1,
                        desc="re-arm P_LIVE before armed pwr-wake",
                    )
                    extra["armed_before_pwr_wake"] = bool(gate_pre_pwr and gate_pre_pwr.get("gate_armed"))

                    # Run Option A pre-shutdown cleanup (matching real WaitShutdownPhase 0x40D70A44)
                    # right before QEMU pwr-standby -> pwr-key cycles (Cycle 1: SD kept; Cycle 2: SD ejected)
                    qmp.command("stop")
                    hook_alias_va = qmp_va_to_pa(qmp, HOOK_VA)
                    assert hook_alias_va is not None
                    gdb_write_mem(gdb_sock, hook_alias_va + 0x400000000, struct.pack("<I", encode_aarch64_bl(HOOK_VA, cleanup_va)))
                    qmp.command("cont")
                    poll_until(
                        lambda: (
                            qmp_read_va_u32(qmp, HOOK_VA) == BL_HOOK_LOADER
                            and qmp_read_va_u32(qmp, SHUTDOWN_HOOK_VA) == SHUTDOWN_STOCK_WORD
                            and qmp_read_va_u32(qmp, WAKE_HOOK_VA) == WAKE_STOCK_WORD
                        ),
                        timeout_s=10.0,
                        interval_s=0.1,
                        desc="pre-pwr-wake Option A cleanup",
                    )

                    pwr_cycles: List[Dict[str, Any]] = []
                    for pcyc in (1, 2):
                        poll_until(lambda: qmp.qom_get("/machine", "pwr-ready") is True, timeout_s=15.0, interval_s=0.1, desc=f"pwr-ready-{pcyc}")
                        qmp.qom_set("/machine", "pwr-standby", True)
                        sb_ok = poll_until(lambda: qmp.qom_get("/machine", "pwr-standby") is True, timeout_s=5.0, interval_s=0.1, desc=f"pwr-standby-{pcyc}")
                        if pcyc == 2:
                            qmp.qom_set("/machine", "sd-card", False)
                        qmp.qom_set("/machine", "pwr-key", True)
                        settled_ok = poll_until(lambda: qmp.qom_get("/machine", "pwr-ready") is True, timeout_s=20.0, interval_s=0.1, desc=f"pwr-settled-{pcyc}")
                        pwr_cycles.append({"cycle": pcyc, "sd_kept": (pcyc == 1), "standby_ok": bool(sb_ok), "wake_settled_ok": bool(settled_ok)})
                    extra["pwr_wake_cycles"] = pwr_cycles
                    loader_tel_final = read_loader_telemetry(qmp)
                    gate_final = base.read_gate_status(qmp, pub_word_addr)

            except Exception as exc:
                err_msg = f"{type(exc).__name__}: {exc}"
            finally:
                if qmp is not None:
                    try:
                        qmp.close()
                    except Exception:
                        pass
                if proc is not None:
                    exit_rc = terminate_process(proc)

    # Post-shutdown artifact extraction (BEFORE cleaning up run_dir)
    if state_name == "state4_valid_full":
        if (run_dir / "cf.raw").is_file():
            clips_dir = case_out / "clips_cf"
            extracted = exfat.extract_exfat_files(run_dir / "cf.raw", clips_dir, prefix="DCIM", exts=(".mov", ".mp4", ".nev"))
            probes = []
            for cp in extracted:
                pr = deep.probe_recorded_clip(cp)
                pr["nctg_strings"] = p7.extract_nctg_strings(cp)
                probes.append(pr)
            extra["cf_clip_probes"] = probes
        if (run_dir / "sd.raw").is_file():
            sd_out = case_out / "sd_extracted"
            extra["sd_root_listing"] = list_card_via_cfread(run_dir / "sd.raw")
            snap_file = extract_file_via_cfread(run_dir / "sd.raw", "Z63SNAP.TXT", sd_out)
            diff_file = extract_file_via_cfread(run_dir / "sd.raw", "Z63DIFF.TXT", sd_out)
            probe_file = snap_file or diff_file
            if probe_file is not None and probe_file.is_file():
                txt = probe_file.read_text(encoding="utf-8", errors="replace")
                extra["sd_probe_file"] = {
                    "path": str(probe_file),
                    "name": probe_file.name,
                    "bytes": probe_file.stat().st_size,
                    "lines": len(txt.splitlines()),
                    "has_header": ("Z63SNAP #" in txt) or ("Z63DIFF" in txt),
                    "has_cfg_entry": "s43_ft" in txt,
                    "head": txt[:400],
                }
            else:
                extra["sd_probe_file"] = None

    if stderr_path.is_file():
        shutil.copy2(stderr_path, case_out / "stderr.log")
    unmapped_all, unmapped_non_audio, unmapped_sample = p11.count_unmapped_in_file(case_out / "stderr.log")

    if not keep_run_dir:
        shutil.rmtree(run_dir, ignore_errors=True)

    # ------------------------------------------------------------------
    # Strict Pass/Fail Evaluation
    # ------------------------------------------------------------------
    checks: Dict[str, bool] = {
        "no_exception": err_msg is None,
        "first_frame_ok": first_frame_s is not None,
        "zero_non_audio_unmapped": unmapped_non_audio == 0,
    }

    if state_name == "state1_no_sd":
        lv_ok = bool((extra.get("live_end_metrics") or {}).get("non_black"))
        checks.update({
            "stock_live_view_ok": lv_ok,
            "patch_ram_all_zero": bool(loader_tel_final.get("patch_all_zero")),
            "guard_ram_all_zero": bool(loader_tel_final.get("guard_all_zero")),
            "hook_unchanged_loader": loader_tel_final.get("hook_state") == "LOADER",
            "gate_not_armed": not bool(gate_final.get("gate_armed")),
        })

    elif state_name in ("state2_patch_only", "state3a_bad_crc", "state3b_bad_build_id", "state3c_bad_fw_ver"):
        lv_ok = bool((extra.get("live_end_metrics") or {}).get("non_black"))
        st_magic = loader_tel_final.get("status_magic")
        st_state = loader_tel_final.get("status_state")
        st_detail = loader_tel_final.get("status_detail")
        if state_name == "state2_patch_only":
            status_exact_ok = (st_magic == LOADER_MAGIC and st_state == LDR_STATE_ERR_NO_ARM)
        elif state_name == "state3a_bad_crc":
            status_exact_ok = (st_magic == LOADER_MAGIC and st_state == LDR_STATE_ERR_PAYLOAD_CRC)
        elif state_name == "state3b_bad_build_id":
            status_exact_ok = (st_magic == LOADER_MAGIC and st_state == LDR_STATE_ERR_HDR_BAD and st_detail == LDR_HDR_DETAIL_BUILD_ID)
        else:  # state3c_bad_fw_ver
            status_exact_ok = (st_magic == LOADER_MAGIC and st_state == LDR_STATE_ERR_HDR_BAD and st_detail == LDR_HDR_DETAIL_FW_VER)
        checks.update({
            "stock_live_view_ok": lv_ok,
            "patch_ram_all_zero": bool(loader_tel_final.get("patch_all_zero")),
            "guard_ram_all_zero": bool(loader_tel_final.get("guard_all_zero")),
            "hook_unchanged_loader": loader_tel_final.get("hook_state") == "LOADER",
            "gate_not_armed": not bool(gate_final.get("gate_armed")),
            "status_word_exact_error": status_exact_ok,
        })

    elif state_name == "state4_valid_full":
        tofu_total = sum(int((c.get("tofu") or {}).get("tofu_count", 0)) for c in captures if isinstance(c.get("tofu"), dict))
        clip_rec = extra.get("clip_rec") or {}
        probes = extra.get("cf_clip_probes") or []
        hevc_ok = False
        for pr in probes:
            vs = pr.get("vstream_summary") or {}
            nb_f = int(vs.get("nb_frames") or 0)
            if (
                vs.get("codec_name") == "hevc"
                and vs.get("width") == 3840
                and vs.get("height") == 2560
                and vs.get("pix_fmt") == "yuv420p10le"
                and nb_f > 0
                and pr.get("media_verifier_video_only_pass") is True
            ):
                hevc_ok = True
                break
        pf = extra.get("sd_probe_file") or {}
        def _rc_ok(val: Any) -> bool:
            return val == 0x2001 or str(val).strip().lower() == "0x2001"

        checks.update({
            "loader_status_loaded": (
                loader_tel_final.get("status_magic") == LOADER_MAGIC
                and loader_tel_final.get("status_state") == LDR_STATE_LOADED
            ),
            "hook_switched_to_guard_then_armed": (
                bool(extra.get("hook_switched_to_guard"))
                and loader_tel_final.get("hook_state") == "ARMED"
            ),
            "gate_live_0_fault": bool(
                gate_final.get("gate_armed")
                and gate_final.get("phase") == P_LIVE
                and gate_final.get("fault") == 0
                and gate_final.get("broken_groups") == 0
            ),
            "g14_zh_font_from_sd": bool(
                font_final.get("switched_from_stock")
                and font_final.get("g14_state") == 2
                and hif_bytes is not None
                and font_final.get("slot2_size") == len(hif_bytes)
                and (font_final.get("g14_cache_cnt") or 0) < 23
            ),
            "zero_tofu": tofu_total == 0,
            "g15_probe_written_to_sd": bool(pf.get("has_header") and pf.get("has_cfg_entry") and (pf.get("bytes") or 0) > 100),
            "ptp_movie_lv_ready": bool(extra.get("ptp_movie_lv_ready")),
            "ptp_rc_all_2001": (
                _rc_ok(clip_rec.get("rc_mode"))
                and _rc_ok(clip_rec.get("rc_start"))
                and _rc_ok(clip_rec.get("rc_stop"))
            ),
            "cf_hevc_10bit_3840x2560_valid": hevc_ok,
        })

    elif state_name == "state5_slot_isolation":
        s5a = extra.get("step5a_cf_ejected") or {}
        g5a = s5a.get("gate") or {}
        l5a = s5a.get("loader") or {}
        old_gp = extra.get("step5b_old_gate_page") or {}
        lv_ok = bool((extra.get("live_end_metrics") or {}).get("non_black"))
        checks.update({
            "cf_eject_detected": bool(s5a.get("detect_cf_dropped")),
            "cf_eject_keeps_gate_live": bool(
                g5a.get("gate_armed")
                and g5a.get("phase") == P_LIVE
                and g5a.get("fault") == 0
                and g5a.get("reason") == 0
                and l5a.get("hook_state") in ("GUARD", "ARMED")
            ),
            "sd_eject_triggers_r_card_stock": bool(
                (not gate_final.get("in_dram_page"))
                and str(gate_final.get("pub_word_value")).lower() == "0x43cb31e8"
                and old_gp.get("phase") == P_STOCK
                and old_gp.get("reason") == R_CARD
            ),
            "sd_eject_restores_hook_poll": loader_tel_final.get("hook_state") == "POLL",
            "live_view_alive_after_disarm": lv_ok,
        })

    elif state_name == "state6_shutdown_wake":
        b0 = extra.get("boot0") or {}
        cycs = extra.get("live_cleanup_cycles") or []
        optb = extra.get("option_b_fallback") or {}
        pcycs = extra.get("pwr_wake_cycles") or []
        stderr_txt = (case_out / "stderr.log").read_text(encoding="utf-8", errors="replace") if (case_out / "stderr.log").is_file() else ""
        checks.update({
            "boot0_sd_and_wake_hooks_armed": (
                b0.get("sd_hook") not in (None, f"0x{SHUTDOWN_STOCK_WORD:08x}")
                and b0.get("wk_hook") not in (None, f"0x{WAKE_STOCK_WORD:08x}")
            ),
            "two_consecutive_cleanup_rearm_cycles_ok": (
                len(cycs) == 2
                and all(
                    c.get("cleanup_polled")
                    and c.get("post_cleanup_hook") == "LOADER"
                    and c.get("post_cleanup_status_zero")
                    and c.get("post_cleanup_guard_zero")
                    and c.get("post_cleanup_patch_zero")
                    and len(c.get("k_code_mismatches") or []) == 0
                    and c.get("rearmed_gate_live")
                    and c.get("rearmed_sd_hook_armed")
                    and c.get("rearmed_wk_hook_armed")
                    for c in cycs
                )
            ),
            "option_b_alias_l1_rf_pin_fallback_ok": (
                bool(optb.get("cleanup_polled"))
                and optb.get("hook_state") == "LOADER"
                and bool(optb.get("status_zero"))
                and bool(optb.get("guard_zero"))
                and bool(optb.get("patch_zero"))
                and len(optb.get("rf_pin_mismatches") or []) == 0
            ),
            "two_pwr_wake_cycles_zero_crash": (
                bool(extra.get("armed_before_pwr_wake"))
                and len(pcycs) == 2
                and all(p.get("standby_ok") and p.get("wake_settled_ok") for p in pcycs)
                and stderr_txt.count("Z63_NOR: erased") == 0
                and stderr_txt.count("PG12 = 0") == 0
            ),
        })

    passed = all(checks.values())
    elapsed_s = round(time.monotonic() - t0, 2)
    result: Dict[str, Any] = {
        "state": state_name,
        "pass": passed,
        "elapsed_s": elapsed_s,
        "first_frame_s": first_frame_s,
        "qemu_exit_rc": exit_rc,
        "error": err_msg,
        "checks": checks,
        "loader_telemetry": loader_tel_final,
        "gate_final": gate_final,
        "font_final": font_final if font_final else None,
        "unmapped_all": unmapped_all,
        "unmapped_non_audio": unmapped_non_audio,
        "unmapped_sample": unmapped_sample[:5],
        "out_dir": str(case_out),
        "stderr_log": str(case_out / "stderr.log"),
        "extra": extra,
    }
    (case_out / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return result


# ---------------------------------------------------------------------------
# Main CLI
# ---------------------------------------------------------------------------

def main() -> int:
    base.ensure_non_root_wsl()

    ap = argparse.ArgumentParser(description="S43 Z6III C2.00 Flash Card-Loader 5-State + Red->Green QA Harness")
    ap.add_argument("--loader-raw", type=str, default=str(DEFAULT_LOADER_RAW), help="Path to LOADER.DO_NOT_FLASH.raw")
    ap.add_argument("--sd-pkg-dir", type=str, default=str(DEFAULT_SD_PKG_DIR), help="Dir with Z63ARM.BIN + Z63PATCH.BIN")
    ap.add_argument("--hif", type=str, default=str(DEFAULT_HIF), help="Path to ZH_FULL.HIF")
    ap.add_argument("--qemu", type=str, default=str(DEFAULT_QEMU_BIN), help="Read-only QEMU binary")
    ap.add_argument("--run-root", type=str, default=str(DEFAULT_RUN_ROOT), help="Isolated WSL run directory")
    ap.add_argument("--out-dir", type=str, default=str(DEFAULT_OUT_DIR), help="Output JSON/logs/screenshots directory")
    ap.add_argument("--states", nargs="+", choices=ALL_STATES, default=ALL_STATES, help="Subset of states to run")
    ap.add_argument("--parallel", type=int, default=4, help="Max concurrent QEMU workers (capped at 4)")
    ap.add_argument("--rec-wait-s", type=float, default=18.0, help="Recording duration in State 4")
    ap.add_argument("--inject-fail", action="store_true", help="Red->Green check: inject valid SD into State 1 so harness MUST fail (rc=1)")
    ap.add_argument("--keep-run-dir", action="store_true", help="Keep temporary WSL run dirs for debugging")
    args = ap.parse_args()

    loader_raw = base.normalize_wsl_path(args.loader_raw)
    sd_pkg_dir = base.normalize_wsl_path(args.sd_pkg_dir)
    hif_path = base.normalize_wsl_path(args.hif)
    qemu_bin = base.normalize_wsl_path(args.qemu)
    run_root = base.normalize_wsl_path(args.run_root)
    out_dir = base.normalize_wsl_path(args.out_dir)

    arm_path = sd_pkg_dir / "Z63ARM.BIN"
    patch_path = sd_pkg_dir / "Z63PATCH.BIN"
    for req in (loader_raw, arm_path, patch_path, qemu_bin):
        if not req.is_file():
            print(f"[FATAL] Required file missing: {req}", file=sys.stderr)
            return 2

    arm_bytes = arm_path.read_bytes()
    patch_bytes = patch_path.read_bytes()
    hif_bytes = hif_path.read_bytes() if hif_path.is_file() else None
    stage_assets = DEFAULT_STAGE_ASSETS
    snor_src = base.resolve_default_snor(stage_assets)

    run_root.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    loader_codes = parse_loader_status_codes(ISO_ROOT / "native" / "card_loader" / "loader.c")

    if args.inject_fail:
        res = run_state(
            state_name="state1_no_sd",
            loader_raw=loader_raw,
            arm_bytes=arm_bytes,
            patch_bytes=patch_bytes,
            hif_bytes=hif_bytes,
            qemu_bin=qemu_bin,
            stage_assets=stage_assets,
            snor_src=snor_src,
            run_root=run_root,
            out_dir=out_dir,
            rec_wait_s=args.rec_wait_s,
            inject_fail=True,
            keep_run_dir=args.keep_run_dir,
        )
        summary = {
            "mode": "inject_fail",
            "expected": "FAIL (non-zero exit)",
            "result": res,
        }
        (out_dir / "inject_fail_summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"[INJECT-FAIL] state1_no_sd pass={res['pass']} checks={res['checks']} ({res['elapsed_s']}s)")
        return 0 if res["pass"] else 1

    workers = max(1, min(int(args.parallel), 4))
    t_all = time.monotonic()
    results: Dict[str, Dict[str, Any]] = {}

    if workers == 1 or len(args.states) == 1:
        for st in args.states:
            results[st] = run_state(
                state_name=st,
                loader_raw=loader_raw,
                arm_bytes=arm_bytes,
                patch_bytes=patch_bytes,
                hif_bytes=hif_bytes,
                qemu_bin=qemu_bin,
                stage_assets=stage_assets,
                snor_src=snor_src,
                run_root=run_root,
                out_dir=out_dir,
                rec_wait_s=args.rec_wait_s,
                inject_fail=False,
                keep_run_dir=args.keep_run_dir,
            )
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {
                ex.submit(
                    run_state,
                    state_name=st,
                    loader_raw=loader_raw,
                    arm_bytes=arm_bytes,
                    patch_bytes=patch_bytes,
                    hif_bytes=hif_bytes,
                    qemu_bin=qemu_bin,
                    stage_assets=stage_assets,
                    snor_src=snor_src,
                    run_root=run_root,
                    out_dir=out_dir,
                    rec_wait_s=args.rec_wait_s,
                    inject_fail=False,
                    keep_run_dir=args.keep_run_dir,
                ): st
                for st in args.states
            }
            for fut in concurrent.futures.as_completed(futs):
                st = futs[fut]
                results[st] = fut.result()

    ordered = [results[st] for st in args.states]
    n_pass = sum(1 for r in ordered if r["pass"])
    all_pass = (n_pass == len(ordered))
    summary = {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "all_pass": all_pass,
        "passed": n_pass,
        "total": len(ordered),
        "elapsed_s": round(time.monotonic() - t_all, 2),
        "inputs": {
            "loader_raw": str(loader_raw),
            "loader_raw_sha256": sha256_file(loader_raw),
            "arm_sha256": sha256_file(arm_path),
            "patch_sha256": sha256_file(patch_path),
            "qemu_bin": str(qemu_bin),
        },
        "loader_status_codes": loader_codes,
        "states": ordered,
    }
    summary_path = out_dir / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    for r in ordered:
        tag = "PASS" if r["pass"] else "FAIL"
        lt = r.get("loader_telemetry") or {}
        st_str = f"magic={lt.get('status_magic_hex')},state={lt.get('status_state')},detail={lt.get('status_detail_hex')}"
        hook_st = lt.get("hook_state")
        print(f"[{tag}] {r['state']:22s} {r['elapsed_s']:6.2f}s hook={hook_st} {st_str} unmapped={r['unmapped_non_audio']}")
        if not r["pass"]:
            failed_checks = [k for k, v in r["checks"].items() if not v]
            print(f"       failed_checks={failed_checks} err={r['error']}")

    print(f"[SUMMARY] {n_pass}/{len(ordered)} PASS in {summary['elapsed_s']}s -> {summary_path}")
    return 0 if all_pass else 1


if __name__ == "__main__":
    raise SystemExit(main())
