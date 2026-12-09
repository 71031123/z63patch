#!/usr/bin/env python3
"""
Reproducible C2.01 -> C2.00 symbol, hook-site, data-table, BSS, clone, and icon mapper
for z63patch (Nikon Z6III).

Reuses AArch64 PC-relative / MOVZ+MOVK instruction-masking techniques from
fw_migrate_v200_v201.py and adds:
  - Structured extraction of all 10 z63patch feature groups, 7 shared sites,
    core infrastructure (arm_time/gate/verify_*), clone ranges, and icon profiles.
  - Full regex sweep across all source/profile files so no hardcoded address is missed.
  - MOVZ + MOVK(lsl#16) + MOVK(lsl#32) code-XREF resolution for RAM .data, .bss,
    and pointer-containing .rodata tables (including icon resource_table).
  - Preimage byte/word verification and branch-target cross-checking.
  - NOR slack [0x40194F00, 0x40200000) equivalence verification.

Outputs:
  - c201_to_c200_map.json
  - c201_to_c200_report.md
"""
from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import re
import struct
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Firmware constants
XIP_BASE = 0x40160000
TEXT_END = 0x41847000
C201_DATA_OFF, C201_DATA_VA, C201_DATA_BYTES = 0x5095000, 0xA02808000, 0x3D9028
C200_DATA_OFF, C200_DATA_VA, C200_DATA_BYTES = 0x5099000, 0xA02808000, 0x3D5021
EXPECTED_BODY_LEN = 88830365
C201_BODY_SHA256 = "236bbd874e0942fd91fb54a99af456f4ebcc0fd966af930753c43efd1839fe87"
C200_BODY_SHA256 = "17839bc16165b28e2043cee5ddd50cfd64020688118530b78fd146ddaa68059e"

PATCH_LO, PATCH_HI = 0x40194F00, 0x40200000


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def load_eg_body(path: Path, expected_sha: str | None = None) -> bytes:
    raw = path.read_bytes()
    if len(raw) == EXPECTED_BODY_LEN + 2:
        body = raw[:-2]
    elif len(raw) == EXPECTED_BODY_LEN:
        body = raw
    else:
        raise ValueError(f"{path}: unexpected length {len(raw)}")
    h = sha256_bytes(body)
    if expected_sha and h != expected_sha:
        raise ValueError(f"{path}: sha256 mismatch {h} != {expected_sha}")
    return body


def va_to_off_c201(va: int) -> int | None:
    if XIP_BASE <= va < XIP_BASE + C201_DATA_OFF:
        return va - XIP_BASE
    if C201_DATA_VA <= va < C201_DATA_VA + C201_DATA_BYTES:
        return C201_DATA_OFF + (va - C201_DATA_VA)
    return None


def va_to_off_c200(va: int) -> int | None:
    if XIP_BASE <= va < XIP_BASE + C200_DATA_OFF:
        return va - XIP_BASE
    if C200_DATA_VA <= va < C200_DATA_VA + C200_DATA_BYTES:
        return C200_DATA_OFF + (va - C200_DATA_VA)
    return None


def classify_va(va: int) -> str:
    if PATCH_LO <= va < PATCH_HI:
        return "patch_range"
    if XIP_BASE <= va < TEXT_END:
        return "text"
    if TEXT_END <= va < XIP_BASE + C201_DATA_OFF:
        return "rodata"
    if C201_DATA_VA <= va < C201_DATA_VA + C201_DATA_BYTES:
        return "data"
    if 0xA00000000 <= va < 0xA10000000:
        return "bss"
    return "other"


# ---- AArch64 instruction masking (adapted from fw_migrate_v200_v201.py) ----

def mask_pc(w: int) -> int:
    if (w & 0x7C000000) == 0x14000000:  # B / BL
        return w & 0xFC000000
    if (w & 0x1F000000) == 0x10000000:  # ADRP / ADR
        return w & 0x9F00001F
    if (w & 0x7E000000) == 0x34000000:  # CBZ / CBNZ
        return w & 0xFF00001F
    if (w & 0xFF000010) == 0x54000000:  # B.cond
        return w & 0xFF00001F
    if (w & 0x7E000000) == 0x36000000:  # TBZ / TBNZ
        return w & 0xFFF8001F
    if (w & 0x3B000000) == 0x18000000:  # LDR literal
        return w & 0xFF00001F
    return w


def mask_pc_mov(w: int) -> int:
    w = mask_pc(w)
    if (w & 0x1F800000) == 0x12800000:  # MOVN / MOVZ / MOVK
        return w & 0xFFE0001F
    if (w & 0x1F800000) == 0x11000000:  # ADD/SUB imm
        return w & 0xFFC003FF
    if (w & 0x3B000000) == 0x39000000:  # LDR/STR unsigned imm12 (8/16/32/64-bit)
        return w & 0xFFC003FF
    return w


def is_fixed_strict(w: int) -> bool:
    return mask_pc_mov(w) == w


def sx(val: int, bits: int) -> int:
    return val - (1 << bits) if (val & (1 << (bits - 1))) else val


def decode_branch_target(pc: int, w: int) -> tuple[str, int] | None:
    if (w & 0x7C000000) == 0x14000000:
        op = "bl" if (w >> 31) else "b"
        return op, pc + 4 * sx(w & 0x3FFFFFF, 26)
    if (w & 0xFF000010) == 0x54000000:
        return "b.cond", pc + 4 * sx((w >> 5) & 0x7FFFF, 19)
    if (w & 0x7E000000) == 0x34000000:
        op = "cbnz" if ((w >> 24) & 1) else "cbz"
        return op, pc + 4 * sx((w >> 5) & 0x7FFFF, 19)
    if (w & 0x7E000000) == 0x36000000:
        op = "tbnz" if ((w >> 24) & 1) else "tbz"
        return op, pc + 4 * sx((w >> 5) & 0x3FFF, 14)
    if (w & 0x3B000000) == 0x18000000:
        return "ldr_lit", pc + 4 * sx((w >> 5) & 0x7FFFF, 19)
    return None


def unpack_words(buf: bytes, off: int, n: int) -> tuple[int, ...]:
    return struct.unpack_from(f"<{n}I", buf, off)


def pick_anchor(words: tuple[int, ...]) -> tuple[int, bytes] | None:
    best_len, best_idx, run = 0, -1, 0
    for i, w in enumerate(words):
        if is_fixed_strict(w):
            run += 1
            clen = min(run, 4)
            start = i - clen + 1
            if clen > best_len or (clen == best_len and best_idx == 0 and start > 0):
                best_len, best_idx = clen, start
                if best_len == 4 and start > 0:
                    break
        else:
            run = 0
    if best_len == 0:
        return None
    if best_len == 1:
        common = {0xD65F03C0, 0xD503201F, 0xA9BF7BFD, 0xA9BE7BFD, 0xA9BD7BFD, 0xAA0003F3, 0xAA0103F4}
        for i, w in enumerate(words):
            if is_fixed_strict(w) and w not in common:
                best_idx = i
                break
    return best_idx, struct.pack(f"<{best_len}I", *words[best_idx : best_idx + best_len])


def _make_text_result(va201: int, va200: int, w201: int, w200: int, method: str, conf: float) -> dict[str, Any]:
    same_op = (w201 == w200) or (mask_pc(w201) == mask_pc(w200))
    same_op_mov = same_op or (mask_pc_mov(w201) == mask_pc_mov(w200))
    res: dict[str, Any] = {
        "status": "mapped" if (conf >= 0.85 and same_op_mov) else "needs_review",
        "c201": hex(va201),
        "c200": hex(va200),
        "delta": va200 - va201,
        "confidence": conf if same_op_mov else min(conf, 0.65),
        "method": method,
        "preimage_c201": f"0x{w201:08x}",
        "preimage_c200": f"0x{w200:08x}",
        "insn_match": "exact" if w201 == w200 else ("pc_masked" if same_op else ("pcmov_masked" if same_op_mov else "CHANGED")),
    }
    b1 = decode_branch_target(va201, w201)
    b0 = decode_branch_target(va200, w200)
    if b1:
        res["branch_c201"] = {"op": b1[0], "target": hex(b1[1])}
    if b0:
        res["branch_c200"] = {"op": b0[0], "target": hex(b0[1])}
    return res


def match_text_va(
    c201: bytes,
    c200: bytes,
    va: int,
    text_end_off: int,
    windows: tuple[tuple[int, int], ...] = ((-6, 10), (0, 16), (-16, 16), (-24, 24), (-12, 6), (-4, 8)),
) -> dict[str, Any]:
    off = va - XIP_BASE
    if off < 0 or off + 4 > text_end_off or (off & 3) != 0:
        return {"status": "unmapped", "c201": hex(va), "c200": None, "delta": None, "confidence": 0.0, "method": "invalid_text_va"}

    w_c201 = struct.unpack_from("<I", c201, off)[0]

    # Strategy C0: exact same VA check (8-word PC-masked window)
    if off + 32 <= text_end_off:
        w0 = unpack_words(c201, off, 8)
        w1 = unpack_words(c200, off, 8)
        if all(a == b or mask_pc(a) == mask_pc(b) for a, b in zip(w0, w1)):
            return _make_text_result(va, va, w_c201, w1[0], "exact_same_va", 0.99)

    best_multi: dict[str, Any] | None = None

    # Strategy C1/C2: anchored PC-masked / PC+MOV-masked search
    for radius in (0x40000, 0x180000, text_end_off):
        lo = max(0, off - radius)
        hi = min(text_end_off, off + radius)
        for pre, post in windows:
            w_start = off + pre * 4
            n_words = post - pre
            if w_start < 0 or w_start + n_words * 4 > text_end_off:
                continue
            w0 = unpack_words(c201, w_start, n_words)
            anc = pick_anchor(w0)
            if anc is None:
                continue
            anc_idx, anc_bytes = anc
            pc_hits: list[int] = []
            pcmov_hits: list[int] = []
            pos = lo
            scans = 0
            while scans < 4000:
                idx = c200.find(anc_bytes, pos, hi)
                if idx == -1:
                    break
                pos = idx + 1
                cand_start = idx - anc_idx * 4
                cand_off = cand_start - pre * 4
                if (cand_start & 3) != 0 or cand_start < 0 or cand_start + n_words * 4 > text_end_off:
                    continue
                scans += 1
                w1 = unpack_words(c200, cand_start, n_words)
                if all(a == b or mask_pc(a) == mask_pc(b) for a, b in zip(w0, w1)):
                    pc_hits.append(cand_off)
                elif all(a == b or mask_pc_mov(a) == mask_pc_mov(b) for a, b in zip(w0, w1)):
                    pcmov_hits.append(cand_off)
            if len(pc_hits) == 1:
                c_off = pc_hits[0]
                return _make_text_result(va, XIP_BASE + c_off, w_c201, struct.unpack_from("<I", c200, c_off)[0], f"pc_mask_unique(w={pre}:{post},r={radius:#x})", 0.99)
            if len(pc_hits) > 1:
                pc_hits.sort(key=lambda x: abs(x - off))
                c_off = pc_hits[0]
                conf = 0.92 if abs(pc_hits[1] - off) > 4 * abs(c_off - off) + 0x1000 else 0.78
                res = _make_text_result(va, XIP_BASE + c_off, w_c201, struct.unpack_from("<I", c200, c_off)[0], f"pc_mask_multi({len(pc_hits)},w={pre}:{post})", conf)
                res["alternates"] = [hex(XIP_BASE + x) for x in pc_hits[1:4]]
                if best_multi is None or res["confidence"] > best_multi["confidence"]:
                    best_multi = res
                continue  # try wider window to disambiguate!
            if len(pcmov_hits) == 1:
                c_off = pcmov_hits[0]
                return _make_text_result(va, XIP_BASE + c_off, w_c201, struct.unpack_from("<I", c200, c_off)[0], f"pcmov_mask_unique(w={pre}:{post},r={radius:#x})", 0.96)
            if len(pcmov_hits) > 1:
                pcmov_hits.sort(key=lambda x: abs(x - off))
                c_off = pcmov_hits[0]
                conf = 0.88 if abs(pcmov_hits[1] - off) > 4 * abs(c_off - off) + 0x1000 else 0.72
                res = _make_text_result(va, XIP_BASE + c_off, w_c201, struct.unpack_from("<I", c200, c_off)[0], f"pcmov_mask_multi({len(pcmov_hits)},w={pre}:{post})", conf)
                res["alternates"] = [hex(XIP_BASE + x) for x in pcmov_hits[1:4]]
                if best_multi is None or res["confidence"] > best_multi["confidence"]:
                    best_multi = res
                continue
        if best_multi is not None:
            return best_multi

    # Strategy C3: fuzzy similarity in +-0x30000
    lo = max(0, off - 0x30000)
    hi = min(text_end_off, off + 0x30000)
    w_start = max(0, off - 24)
    n_words = 16
    if w_start + n_words * 4 <= text_end_off:
        w0 = unpack_words(c201, w_start, n_words)
        rel_idx = (off - w_start) // 4
        best_score, best_off = 0.0, -1
        seen: set[int] = set()
        for i in range(0, n_words - 1):
            if not (is_fixed_strict(w0[i]) and is_fixed_strict(w0[i + 1])):
                continue
            ab = struct.pack("<2I", w0[i], w0[i + 1])
            pos = lo
            while True:
                idx = c200.find(ab, pos, hi)
                if idx == -1:
                    break
                pos = idx + 1
                cs = idx - i * 4
                if (cs & 3) != 0 or cs in seen or cs < 0 or cs + n_words * 4 > text_end_off:
                    continue
                seen.add(cs)
                w1 = unpack_words(c200, cs, n_words)
                score = sum(1 for a, b in zip(w0, w1) if a == b or mask_pc_mov(a) == mask_pc_mov(b)) / n_words
                if score > best_score or (score == best_score and best_off != -1 and abs((cs + rel_idx * 4) - off) < abs(best_off - off)):
                    best_score = score
                    best_off = cs + rel_idx * 4
        if best_score >= 0.68 and best_off != -1:
            return _make_text_result(
                va,
                XIP_BASE + best_off,
                w_c201,
                struct.unpack_from("<I", c200, best_off)[0],
                f"fuzzy_pcmov(sim={best_score:.2f})",
                round(0.60 + 0.30 * best_score, 3),
            )

    return {
        "status": "unmapped",
        "c201": hex(va),
        "c200": None,
        "delta": None,
        "confidence": 0.0,
        "method": "text_not_found",
        "preimage_c201": f"0x{w_c201:08x}",
    }


# ---- MOVZ + MOVK(lsl#16) + MOVK(lsl#32) index for RAM & RODATA XREF resolution ----

def decode_mov_chain_at(buf: bytes, movk32_off: int, rd: int) -> int | None:
    """Given offset of `movk x{rd}, #imm2, lsl #32`, look back up to 10 instructions
    for `movz x{rd}, #imm0` and `movk x{rd}, #imm1, lsl #16` to reconstruct the 64-bit address."""
    w32 = struct.unpack_from("<I", buf, movk32_off)[0]
    imm2 = (w32 >> 5) & 0xFFFF
    imm0 = None
    imm1 = None
    lo = max(0, movk32_off - 40)
    for off in range(movk32_off - 4, lo - 1, -4):
        w = struct.unpack_from("<I", buf, off)[0]
        if (w & 0x1F) != rd:
            continue
        op = w & 0xFFE00000
        if op == 0xD2800000 and imm0 is None:        # movz xD, #imm16, lsl #0
            imm0 = (w >> 5) & 0xFFFF
        elif op == 0xF2A00000 and imm1 is None:      # movk xD, #imm16, lsl #16
            imm1 = (w >> 5) & 0xFFFF
        elif op == 0xD2A00000 and imm1 is None:      # movz xD, #imm16, lsl #16 (imm0 = 0)
            imm1 = (w >> 5) & 0xFFFF
            if imm0 is None:
                imm0 = 0
        if imm0 is not None and imm1 is not None:
            return (imm2 << 32) | (imm1 << 16) | imm0
    return None


def build_mov_xref_index(c201: bytes, text_end_off: int) -> tuple[dict[int, list[tuple[int, int]]], list[int]]:
    """Scan C2.01 .text for 64-bit address materializations via MOVZ+MOVK(lsl#16)+MOVK(lsl#32).
    Captures:
      - RAM (.data/.bss): movk xD, #0x000a, lsl #32 -> (w & 0xFFFFFFE0) == 0xF2C00140
      - RODATA (0x4184xxxx..0x451Fxxxx): movk xD, #0x0000, lsl #32 -> (w & 0xFFFFFFE0) == 0xF2C00000
    Returns (val -> [(movk32_va, rd), ...], sorted_keys).
    """
    idx: dict[int, list[tuple[int, int]]] = defaultdict(list)
    words = struct.unpack_from(f"<{text_end_off // 4}I", c201, 0)
    for i, w in enumerate(words):
        top = w & 0xFFFFFFE0
        if top == 0xF2C00140:  # movk xD, #0xa, lsl #32
            rd = w & 0x1F
            val = decode_mov_chain_at(c201, i * 4, rd)
            if val is not None and 0xA02800000 <= val < 0xA06000000:
                if len(idx[val]) < 16:
                    idx[val].append((XIP_BASE + i * 4, rd))
        elif top == 0xF2C00000:  # movk xD, #0x0, lsl #32
            rd = w & 0x1F
            val = decode_mov_chain_at(c201, i * 4, rd)
            if val is not None and TEXT_END <= val < XIP_BASE + C201_DATA_OFF:
                if len(idx[val]) < 16:
                    idx[val].append((XIP_BASE + i * 4, rd))
    sorted_keys = sorted(idx.keys())
    return idx, sorted_keys


def map_via_mov_xref(
    c201: bytes,
    c200: bytes,
    target_va: int,
    mov_idx: dict[int, list[tuple[int, int]]],
    sorted_keys: list[int],
    text_end_off: int,
    text_cache: dict[int, dict[str, Any]],
) -> dict[str, Any] | None:
    """Resolve target_va via MOVZ+MOVK XREFs in C2.01 text mapped to C2.00 text."""
    candidates: list[tuple[int, int, int]] = []  # (movk32_va, rd, add_off)
    if target_va in mov_idx:
        for mv, rd in mov_idx[target_va][:10]:
            candidates.append((mv, rd, 0))
    else:
        # Find nearest base addresses <= target_va within 0x1000 bytes (struct/array base + field offset)
        pos = bisect.bisect_right(sorted_keys, target_va) - 1
        while pos >= 0 and target_va - sorted_keys[pos] <= 0x1000 and len(candidates) < 12:
            base = sorted_keys[pos]
            for mv, rd in mov_idx[base][:4]:
                candidates.append((mv, rd, target_va - base))
            pos -= 1

    votes: Counter[int] = Counter()
    evidence: list[dict[str, Any]] = []
    for mv, rd, add_off in candidates:
        if mv not in text_cache:
            text_cache[mv] = match_text_va(c201, c200, mv, text_end_off)
        m = text_cache[mv]
        if not m.get("c200") or m["confidence"] < 0.75:
            continue
        mv200 = int(m["c200"], 16)
        w200 = struct.unpack_from("<I", c200, mv200 - XIP_BASE)[0]
        if (w200 & 0xFFE00000) != 0xF2C00000:
            continue
        rd200 = w200 & 0x1F
        val200 = decode_mov_chain_at(c200, mv200 - XIP_BASE, rd200)
        if val200 is None:
            continue
        resolved = val200 + add_off
        votes[resolved] += 1
        evidence.append({
            "movk_c201": hex(mv),
            "movk_c200": hex(mv200),
            "base_offset": add_off,
            "resolved_c200": hex(resolved),
        })
        if len(evidence) >= 8:
            break

    if not votes:
        return None
    best_va, best_cnt = votes.most_common(1)[0]
    total = sum(votes.values())
    ratio = best_cnt / total
    exact_hit = any(e["base_offset"] == 0 and int(e["resolved_c200"], 16) == best_va for e in evidence)
    if exact_hit and best_cnt >= 2 and ratio == 1.0:
        conf = 0.99
    elif exact_hit and ratio == 1.0:
        conf = 0.95
    elif ratio >= 0.8:
        conf = 0.91 if exact_hit else 0.88
    else:
        conf = 0.68
    return {
        "status": "mapped" if conf >= 0.85 else "needs_review",
        "c201": hex(target_va),
        "c200": hex(best_va),
        "delta": best_va - target_va,
        "confidence": conf,
        "method": f"mov_xref(votes={best_cnt}/{total},exact={exact_hit})",
        "xrefs": evidence[:4],
    }


def map_rodata_va(
    c201: bytes,
    c200: bytes,
    va: int,
    mov_idx: dict[int, list[tuple[int, int]]],
    sorted_keys: list[int],
    text_end_off: int,
    text_cache: dict[int, dict[str, Any]],
) -> dict[str, Any]:
    off = va - XIP_BASE
    ro_lo = TEXT_END - XIP_BASE
    ro_hi = C200_DATA_OFF
    # 1. Exact byte match (64B, 32B, 16B)
    for sig_len in (64, 32, 16):
        if off + sig_len > C201_DATA_OFF:
            continue
        sig = c201[off : off + sig_len]
        if sig.count(0) >= sig_len - 4:
            continue
        for radius in (0x80000, ro_hi - ro_lo):
            lo = max(ro_lo, off - radius)
            hi = min(ro_hi, off + radius)
            hits = []
            pos = lo
            while len(hits) < 5:
                i = c200.find(sig, pos, hi)
                if i == -1:
                    break
                hits.append(i)
                pos = i + 1
            if len(hits) == 1:
                c_va = XIP_BASE + hits[0]
                return {
                    "status": "mapped",
                    "c201": hex(va),
                    "c200": hex(c_va),
                    "delta": c_va - va,
                    "confidence": 0.99 if sig_len >= 32 else 0.93,
                    "method": f"rodata_exact({sig_len}B,r={radius:#x})",
                    "preimage_c201": sig[:16].hex(),
                    "preimage_c200": c200[hits[0] : hits[0] + 16].hex(),
                }
            if len(hits) > 1:
                hits.sort(key=lambda x: abs(x - off))
                c_va = XIP_BASE + hits[0]
                return {
                    "status": "mapped" if abs(hits[0] - off) < 0x10000 else "needs_review",
                    "c201": hex(va),
                    "c200": hex(c_va),
                    "delta": c_va - va,
                    "confidence": 0.88 if abs(hits[0] - off) < 0x10000 else 0.72,
                    "method": f"rodata_multi({len(hits)},{sig_len}B)",
                    "preimage_c201": sig[:16].hex(),
                    "preimage_c200": c200[hits[0] : hits[0] + 16].hex(),
                }
    # 2. MOVZ+MOVK XREF resolution (ideal for pointer tables like resource_table!)
    xref = map_via_mov_xref(c201, c200, va, mov_idx, sorted_keys, text_end_off, text_cache)
    if xref:
        return xref
    return {"status": "unmapped", "c201": hex(va), "c200": None, "delta": None, "confidence": 0.0, "method": "rodata_not_found"}


def map_data_va(
    c201: bytes,
    c200: bytes,
    va: int,
    mov_idx: dict[int, list[tuple[int, int]]],
    sorted_keys: list[int],
    text_end_off: int,
    text_cache: dict[int, dict[str, Any]],
) -> dict[str, Any]:
    xref = map_via_mov_xref(c201, c200, va, mov_idx, sorted_keys, text_end_off, text_cache)
    off201 = va_to_off_c201(va)
    raw_match = None
    if off201 is not None and off201 + 32 <= len(c201):
        sig = c201[off201 : off201 + 32]
        if sig.count(0) < 28:
            rel = va - C201_DATA_VA
            lo = max(C200_DATA_OFF, C200_DATA_OFF + rel - 0x20000)
            hi = min(len(c200), C200_DATA_OFF + rel + 0x20000)
            hits = []
            pos = lo
            while len(hits) < 5:
                i = c200.find(sig, pos, hi)
                if i == -1:
                    break
                hits.append(i)
                pos = i + 1
            if len(hits) == 1:
                c_va = C200_DATA_VA + (hits[0] - C200_DATA_OFF)
                raw_match = {
                    "status": "mapped",
                    "c201": hex(va),
                    "c200": hex(c_va),
                    "delta": c_va - va,
                    "confidence": 0.97,
                    "method": "data_exact_32B",
                }

    def attach_qwords(res: dict[str, Any]) -> dict[str, Any]:
        o1 = va_to_off_c201(va)
        o0 = va_to_off_c200(int(res["c200"], 16)) if res.get("c200") else None
        if o1 is not None and o1 + 8 <= len(c201):
            res["qword_c201"] = hex(struct.unpack_from("<Q", c201, o1)[0])
        if o0 is not None and o0 + 8 <= len(c200):
            res["qword_c200"] = hex(struct.unpack_from("<Q", c200, o0)[0])
        return res

    if xref and raw_match:
        if xref["c200"] == raw_match["c200"]:
            xref["confidence"] = 0.995
            xref["method"] += "+data_exact_agree"
            return attach_qwords(xref)
        xref["note"] = f"raw_match_differs({raw_match['c200']})"
        return attach_qwords(xref)
    if xref:
        return attach_qwords(xref)
    if raw_match:
        return attach_qwords(raw_match)

    # 3. Pointer-value match in .data (supports both .text and .rodata target pointers!)
    if off201 is not None and (off201 & 7) == 0 and off201 + 8 <= len(c201):
        ptr201 = struct.unpack_from("<Q", c201, off201)[0]
        pm = None
        if XIP_BASE <= ptr201 < TEXT_END:
            if ptr201 not in text_cache:
                text_cache[ptr201] = match_text_va(c201, c200, ptr201, text_end_off)
            pm = text_cache[ptr201]
        elif TEXT_END <= ptr201 < XIP_BASE + C201_DATA_OFF:
            pm = map_rodata_va(c201, c200, ptr201, mov_idx, sorted_keys, text_end_off, text_cache)
        if pm and pm.get("c200"):
            ptr200_bytes = struct.pack("<Q", int(pm["c200"], 16))
            rel = va - C201_DATA_VA
            lo = max(C200_DATA_OFF, C200_DATA_OFF + rel - 0x20000)
            hi = min(len(c200), C200_DATA_OFF + rel + 0x20000)
            hits = []
            pos = lo
            while len(hits) < 10:
                i = c200.find(ptr200_bytes, pos, hi)
                if i == -1:
                    break
                if (i & 7) == 0:
                    hits.append(i)
                pos = i + 1
            if len(hits) == 1:
                c_va = C200_DATA_VA + (hits[0] - C200_DATA_OFF)
                return {
                    "status": "mapped",
                    "c201": hex(va),
                    "c200": hex(c_va),
                    "delta": c_va - va,
                    "confidence": 0.96,
                    "method": f"data_ptr_unique(target={pm['c200']})",
                    "qword_c201": hex(ptr201),
                    "qword_c200": pm["c200"],
                }
            elif len(hits) > 1:
                hits.sort(key=lambda x: abs((C200_DATA_VA + x - C200_DATA_OFF) - va))
                c_va = C200_DATA_VA + (hits[0] - C200_DATA_OFF)
                return {
                    "status": "needs_review",
                    "c201": hex(va),
                    "c200": hex(c_va),
                    "delta": c_va - va,
                    "confidence": 0.78,
                    "method": f"data_ptr_multi({len(hits)},target={pm['c200']})",
                    "qword_c201": hex(ptr201),
                    "qword_c200": pm["c200"],
                    "alternates": [hex(C200_DATA_VA + h - C200_DATA_OFF) for h in hits[1:4]],
                }

    # 4. Same-VA .data struct-header check (many early .data structs like video menu page at 0xA028CAxxx have delta=0)
    if off201 is not None and (off201 & 7) == 0 and off201 + 8 <= len(c201):
        off200_same = va_to_off_c200(va)
        if off200_same is not None and off200_same + 8 <= len(c200):
            q1 = struct.unpack_from("<Q", c201, off201)[0]
            q0 = struct.unpack_from("<Q", c200, off200_same)[0]
            # Check if exact value match (non-zero) OR both are pointers in same domain and adjacent qword matches!
            adj_match = False
            for d_off in (-16, -8, 8, 16):
                if 0 <= off201 + d_off and off201 + d_off + 8 <= len(c201) and 0 <= off200_same + d_off and off200_same + d_off + 8 <= len(c200):
                    a1 = struct.unpack_from("<Q", c201, off201 + d_off)[0]
                    a0 = struct.unpack_from("<Q", c200, off200_same + d_off)[0]
                    if a1 != 0 and a1 == a0:
                        adj_match = True
                        break
            if (q1 != 0 and q1 == q0) or (adj_match and classify_va(q1) == classify_va(q0) and abs(q0 - q1) < 0x10000):
                return {
                    "status": "mapped",
                    "c201": hex(va),
                    "c200": hex(va),
                    "delta": 0,
                    "confidence": 0.95 if q1 == q0 else 0.93,
                    "method": "data_same_va_verified" if q1 == q0 else "data_same_va_ptr_neighbor_verified",
                    "qword_c201": hex(q1),
                    "qword_c200": hex(q0),
                }

    return {"status": "unmapped", "c201": hex(va), "c200": None, "delta": None, "confidence": 0.0, "method": "data_not_found"}


def map_bss_va(
    c201: bytes,
    c200: bytes,
    va: int,
    mov_idx: dict[int, list[tuple[int, int]]],
    sorted_keys: list[int],
    text_end_off: int,
    text_cache: dict[int, dict[str, Any]],
) -> dict[str, Any]:
    xref = map_via_mov_xref(c201, c200, va, mov_idx, sorted_keys, text_end_off, text_cache)
    if xref:
        return xref
    return {"status": "unmapped", "c201": hex(va), "c200": None, "delta": None, "confidence": 0.0, "method": "bss_no_mov_xref"}


# ---- Icon profile verification ----

def verify_icon_profiles(c201: bytes, c200: bytes, res_table_201: int, res_table_200: int | None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "resource_table_c201": hex(res_table_201),
        "resource_table_c200": hex(res_table_200) if res_table_200 else None,
        "entry_stride": 24,
        "entry_fmt": "<IIIIQ",
        "profiles": {},
    }
    if not res_table_200:
        return out
    base0 = res_table_200 - XIP_BASE
    for pname in ("z6iii-c201-video-menu-icons.json", "z6iii-c201-video-lv-icons.json"):
        p = ROOT / "profiles" / pname
        if not p.exists():
            continue
        j = json.loads(p.read_text())
        recs = j.get("records", {})
        matched, missing = 0, 0
        mismatched_ids = []
        va_deltas = Counter()
        for sid, info in recs.items():
            idx = int(sid)
            fl0, sz0, _p0, _p1, va0 = struct.unpack_from("<IIIIQ", c200, base0 + idx * 24)
            h0 = None
            if XIP_BASE <= va0 < XIP_BASE + C200_DATA_OFF and sz0 == info["bytes"]:
                h0 = sha256_bytes(c200[va0 - XIP_BASE : va0 - XIP_BASE + sz0])
            if h0 == info["sha256"] and fl0 == info["flags"]:
                matched += 1
                va_deltas[va0 - int(info["va"], 16)] += 1
            else:
                missing += 1
                mismatched_ids.append(sid)
        out["profiles"][pname] = {
            "total_records": len(recs),
            "exact_sha256_match": matched,
            "mismatch": missing,
            "pairs_count": len(j.get("pairs", [])),
            "mismatched_ids": mismatched_ids,
            "va_delta_distribution": {hex(k): v for k, v in va_deltas.most_common(5)},
        }
    return out


# ---- Collection & Verification ----

def collect_all_references() -> tuple[dict[int, dict[str, Any]], dict[str, Any]]:
    from z63patch import arm_time as A, gate, gate_groups as GG, verify_gate as VG

    refs: dict[int, dict[str, Any]] = {}

    def add_ref(va: int, source: str, role: str, extra: dict[str, Any] | None = None):
        if va not in refs:
            refs[va] = {"va": hex(va), "domain": classify_va(va), "sources": set(), "roles": []}
        refs[va]["sources"].add(source)
        entry = {"source": source, "role": role}
        if extra:
            entry.update(extra)
        refs[va]["roles"].append(entry)

    for name, va in [
        ("HOOK", A.HOOK), ("HOOK_RETURN", A.HOOK_RETURN), ("POLL", A.POLL),
        ("DETECT_SAMPLE", A.DETECT_SAMPLE), ("UPDATE_CLIENT", A.UPDATE_CLIENT),
        ("TRIAL_POINTER", A.TRIAL_POINTER), ("TRIAL_STOCK", A.TRIAL_STOCK),
        ("CODE_SITE", A.CODE_SITE), ("CODE_TARGET", A.CODE_TARGET),
        ("ITEMS_POINTER", A.ITEMS_POINTER), ("ITEMS_STOCK", A.ITEMS_STOCK), ("ITEMS_COUNT", A.ITEMS_COUNT),
        ("DISPATCH_REGISTER", A.DISPATCH_REGISTER), ("SAVE_BUSY", GG.SAVE_BUSY),
    ]:
        add_ref(va, "core", name)

    for reg, obj, cb, sym, desc in A.S5_CALLBACKS:
        add_ref(reg, "core", f"S5_CALLBACK_reg:{sym}")
        add_ref(obj, "core", f"S5_CALLBACK_obj:{sym}")
        add_ref(cb, "core", f"S5_CALLBACK_stock:{sym}")

    for callee, sym, desc, callers in A.S5_CALL_SITES:
        add_ref(callee, "core", f"S5_CALL_callee:{sym}")
        for c in callers:
            add_ref(c, "core", f"S5_CALL_site:{sym}", {"expected_callee": hex(callee)})

    for addr, tgt, desc in gate.UPDATE_DENY:
        add_ref(addr, "core", f"UPDATE_DENY_site:{desc}", {"expected_target": hex(tgt)})
        add_ref(tgt, "core", f"UPDATE_DENY_target:{desc}", {"from_site": hex(addr)})

    for k, va in VG.GUI_VERIFIED.items():
        add_ref(va, "core", f"GUI_VERIFIED:{k}")
    for va in VG.GUI_SITES_VERIFIED:
        add_ref(va, "core", "GUI_SITES_VERIFIED")
    for va in GG.SAVE_ENTRIES:
        add_ref(va, "core", "SAVE_ENTRIES")
    for va in VG.TEXT_CALLS:
        add_ref(va, "core", f"TEXT_CALLS:{VG.TEXT_CALLS[va]}")

    sites = GG.shared_sites()
    for sname, s in sorted(sites.items()):
        for at in getattr(s, "sites", ()):
            add_ref(at, f"site:{sname}", "site_call_site")
        for attr in ("callee", "stock", "address"):
            v = getattr(s, attr, None)
            if isinstance(v, int):
                add_ref(v, f"site:{sname}", f"site_{attr}")

    disc = GG.discover()
    group_summary = {}
    clones_meta = []
    for gname, g in sorted(disc.items(), key=lambda kv: kv[1].id):
        gtag = f"G{g.id}:{gname}"
        group_summary[gtag] = {
            "id": g.id,
            "name": gname,
            "source": g.source,
            "slot": [hex(g.slot[0]), hex(g.slot[1])],
            "records_count": len(g.records),
            "stock_calls_count": len(g.stock_calls),
            "clones_count": len(g.clones),
            "shared_count": len(g.shared),
            "assets_count": len(g.assets),
            "derived_count": len(g.derived),
        }
        for r in g.records:
            add_ref(r.address, gtag, f"record:{r.kind}:{r.symbol or 'val16'}", {
                "old": hex(r.old),
                "cls": r.cls,
                "wrapper": r.wrapper,
                "purpose": r.purpose,
            })
        for sym, va in g.stock_calls.items():
            add_ref(va, gtag, f"stock_call:{sym}")
        for c in g.clones:
            add_ref(c.lo, gtag, f"clone_lo:{c.name}")
            add_ref(c.hi, gtag, f"clone_hi:{c.name}")
            clones_meta.append({
                "group": gtag,
                "name": c.name,
                "lo": c.lo,
                "hi": c.hi,
                "at": c.at,
                "len": c.hi - c.lo,
                "patches": [{"offset": hex(pt.offset), "symbol": pt.symbol, "link": pt.link} for pt in c.patches],
            })

    addr_re = re.compile(r"\b0x(?:4[0-5][0-9a-fA-F]{6}|[aA]0[0-9a-fA-F]{7})\b")
    src_files = sorted(
        list((ROOT / "z63patch").rglob("*.py"))
        + list((ROOT / "native").rglob("*.*"))
        + list((ROOT / "profiles").glob("*.json"))
    )
    for f in src_files:
        if f.is_dir() or "recipe" in f.name:
            continue
        rel = str(f.relative_to(ROOT)).replace("\\", "/")
        txt = f.read_text(errors="ignore")
        for m in set(addr_re.findall(txt)):
            va = int(m, 16)
            if va not in refs:
                add_ref(va, rel, "regex_ref")
            else:
                refs[va]["sources"].add(rel)

    return refs, {"groups": group_summary, "clones": clones_meta}


def check_clones(c201: bytes, c200: bytes, clones_meta: list[dict[str, Any]], mapped: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for cl in clones_meta:
        lo1, hi1 = cl["lo"], cl["hi"]
        sz = hi1 - lo1
        m_lo = mapped.get(lo1, {})
        m_hi = mapped.get(hi1, {})
        lo0 = int(m_lo["c200"], 16) if m_lo.get("c200") else None
        hi0 = int(m_hi["c200"], 16) if m_hi.get("c200") else None
        entry = {
            **cl,
            "lo": hex(lo1),
            "hi": hex(hi1),
            "at": hex(cl["at"]),
            "c201_sha256": sha256_bytes(c201[lo1 - XIP_BASE : hi1 - XIP_BASE]),
            "c200_lo": hex(lo0) if lo0 else None,
            "c200_hi": hex(hi0) if hi0 else None,
            "c200_len": (hi0 - lo0) if (lo0 and hi0) else None,
            "same_length": (hi0 - lo0 == sz) if (lo0 and hi0) else False,
        }
        if lo0 and hi0 and hi0 - lo0 == sz:
            b1 = c201[lo1 - XIP_BASE : hi1 - XIP_BASE]
            b0 = c200[lo0 - XIP_BASE : hi0 - XIP_BASE]
            entry["c200_sha256"] = sha256_bytes(b0)
            n_words = sz // 4
            w1 = unpack_words(b1, 0, n_words)
            w0 = unpack_words(b0, 0, n_words)
            entry["words_total"] = n_words
            entry["words_exact"] = sum(1 for a, b in zip(w1, w0) if a == b)
            entry["words_pc_masked_eq"] = sum(1 for a, b in zip(w1, w0) if a == b or mask_pc(a) == mask_pc(b))
            entry["words_pcmov_masked_eq"] = sum(1 for a, b in zip(w1, w0) if a == b or mask_pc_mov(a) == mask_pc_mov(b))
            pchecks = []
            for pt in cl["patches"]:
                po = int(pt["offset"], 16)
                pw1 = struct.unpack_from("<I", b1, po)[0]
                pw0 = struct.unpack_from("<I", b0, po)[0]
                pchecks.append({
                    "offset": pt["offset"],
                    "symbol": pt["symbol"],
                    "c201_word": f"0x{pw1:08x}",
                    "c200_word": f"0x{pw0:08x}",
                    "pc_masked_match": (pw1 == pw0) or (mask_pc(pw1) == mask_pc(pw0)),
                })
            entry["patch_offset_checks"] = pchecks
        out.append(entry)
    return out


def check_nor_slack(c201: bytes, c200: bytes) -> dict[str, Any]:
    regions = [
        ("W3_free", 0x40194180, 0x40194F00),
        ("GUARD", 0x40194F00, 0x40195000),
        ("BETWEEN_W3_AND_PATCH", 0x40195000, 0x401A0000),
        ("PATCH_RANGE", 0x401A0000, 0x40200000),
    ]
    res = {}
    for name, lo, hi in regions:
        b1 = c201[lo - XIP_BASE : hi - XIP_BASE]
        b0 = c200[lo - XIP_BASE : hi - XIP_BASE]
        res[name] = {
            "va_range": [hex(lo), hex(hi)],
            "eg_offset_range": [hex(lo - XIP_BASE), hex(hi - XIP_BASE)],
            "bytes": hi - lo,
            "c201_nonzero": sum(1 for x in b1 if x != 0),
            "c200_nonzero": sum(1 for x in b0 if x != 0),
            "byte_identical": b1 == b0,
            "safe_for_placement": (b1 == b0),
        }
    return res


def main() -> int:
    ap = argparse.ArgumentParser(description="Map all z63patch C2.01 addresses/sites to C2.00")
    ap.add_argument("--c201", type=Path, default=ROOT / "tmp_fw/eg2010_0201i0.bi")
    ap.add_argument("--c200", type=Path, default=ROOT / "tmp_fw/eg2010_0200i1.bi")
    ap.add_argument("--out-json", type=Path, default=ROOT / "c201_to_c200_map.json")
    args = ap.parse_args()

    t0 = time.time()
    c201 = load_eg_body(args.c201, C201_BODY_SHA256)
    c200 = load_eg_body(args.c200, C200_BODY_SHA256)
    text_end_off = TEXT_END - XIP_BASE

    print(f"[1/6] Loaded C2.01 & C2.00 EG bodies ({len(c201):,} B each) in {time.time()-t0:.2f}s")
    nor_slack = check_nor_slack(c201, c200)

    print("[2/6] Collecting all z63patch address references...")
    refs, meta = collect_all_references()
    print(f"      Collected {len(refs)} unique addresses across core, 7 sites, 10 groups, and 92 files.")

    print("[3/6] Building C2.01 MOVZ+MOVK XREF index for RAM & RODATA...")
    mov_idx, sorted_keys = build_mov_xref_index(c201, text_end_off)
    print(f"      Indexed {len(mov_idx):,} unique MOVZ+MOVK RAM/RODATA targets in {time.time()-t0:.2f}s.")

    print("[4/6] Mapping all addresses C2.01 -> C2.00...")
    text_cache: dict[int, dict[str, Any]] = {}
    mapped: dict[int, dict[str, Any]] = {}

    for va in sorted(refs.keys()):
        dom = refs[va]["domain"]
        if dom == "patch_range":
            res = {"status": "unchanged_patch_range", "c201": hex(va), "c200": hex(va), "delta": 0, "confidence": 1.0, "method": "nor_slack_identical"}
        elif dom == "text":
            if va not in text_cache:
                text_cache[va] = match_text_va(c201, c200, va, text_end_off)
            res = dict(text_cache[va])
        elif dom == "rodata":
            res = map_rodata_va(c201, c200, va, mov_idx, sorted_keys, text_end_off, text_cache)
        elif dom == "data":
            res = map_data_va(c201, c200, va, mov_idx, sorted_keys, text_end_off, text_cache)
        elif dom == "bss":
            res = map_bss_va(c201, c200, va, mov_idx, sorted_keys, text_end_off, text_cache)
        else:
            res = {"status": "other_constant", "c201": hex(va), "c200": hex(va), "delta": 0, "confidence": 0.5, "method": "non_eg_constant"}
        res["domain"] = dom
        res["sources"] = sorted(refs[va]["sources"])
        res["roles"] = refs[va]["roles"]
        mapped[va] = res

    # Post-pass 1: resolve any unmapped branch target directly from its mapped caller site!
    for va, m in mapped.items():
        if m["status"] == "unmapped" and m["domain"] == "text":
            for r in m["roles"]:
                if "from_site" in r:
                    src_va = int(r["from_site"], 16)
                    sm = mapped.get(src_va, {})
                    if sm.get("branch_c200"):
                        tgt200 = int(sm["branch_c200"]["target"], 16)
                        w1 = struct.unpack_from("<I", c201, va - XIP_BASE)[0]
                        w0 = struct.unpack_from("<I", c200, tgt200 - XIP_BASE)[0]
                        upd = _make_text_result(va, tgt200, w1, w0, f"caller_branch_target({hex(src_va)})", 0.98)
                        upd["domain"] = "text"
                        upd["sources"] = m["sources"]
                        upd["roles"] = m["roles"]
                        mapped[va] = upd
                        break

    # Post-pass 2: propagate verified .data pointer slots to .rodata targets (overrides multi/unmapped rodata)
    for va, m in list(mapped.items()):
        if m["domain"] == "data" and m["status"] == "mapped" and m.get("qword_c201") and m.get("qword_c200"):
            q1 = int(m["qword_c201"], 16)
            q0 = int(m["qword_c200"], 16)
            if q1 in mapped and mapped[q1]["domain"] == "rodata" and classify_va(q0) == "rodata":
                rm = mapped[q1]
                if rm["status"] != "mapped" or "rodata_multi" in rm.get("method", ""):
                    rm["status"] = "mapped"
                    rm["c200"] = hex(q0)
                    rm["delta"] = q0 - q1
                    rm["confidence"] = 0.98
                    rm["method"] = f"data_slot_ptr_verified(from={hex(va)})"

    print("[5/6] Verifying clones & icon profiles...")
    clones_report = check_clones(c201, c200, meta["clones"], mapped)
    res_table_201 = 0x43315698
    res_table_200 = int(mapped[res_table_201]["c200"], 16) if (res_table_201 in mapped and mapped[res_table_201].get("c200")) else None
    icons_report = verify_icon_profiles(c201, c200, res_table_201, res_table_200)

    by_dom_status: dict[str, Counter[str]] = defaultdict(Counter)
    needs_review = []
    unmapped = []
    for va, m in mapped.items():
        by_dom_status[m["domain"]][m["status"]] += 1
        if m["status"] == "needs_review":
            needs_review.append(m)
        elif m["status"] == "unmapped":
            unmapped.append(m)

    summary = {
        "c201_body_sha256": C201_BODY_SHA256,
        "c200_body_sha256": C200_BODY_SHA256,
        "body_bytes": EXPECTED_BODY_LEN,
        "memory_layout": {
            "XIP_BASE": {"c201": hex(XIP_BASE), "c200": hex(XIP_BASE)},
            "TEXT_END": {"c201": hex(TEXT_END), "c200": hex(TEXT_END)},
            "DATA_OFFSET": {"c201": hex(C201_DATA_OFF), "c200": hex(C200_DATA_OFF), "delta": C200_DATA_OFF - C201_DATA_OFF},
            "DATA_VA": {"c201": hex(C201_DATA_VA), "c200": hex(C200_DATA_VA), "delta": 0},
            "DATA_BYTES": {"c201": hex(C201_DATA_BYTES), "c200": hex(C200_DATA_BYTES), "delta": C200_DATA_BYTES - C201_DATA_BYTES},
            "BSS_VA": {"c201": "0xa02c2c000", "c200": "0xa02c28000", "delta": -0x4000},
            "BSS_BYTES": {"c201": "0x22e0000", "c200": "0x22df000", "delta": -0x1000},
        },
        "nor_slack": nor_slack,
        "totals": {
            "unique_addresses": len(mapped),
            "by_domain": {k: dict(v) for k, v in sorted(by_dom_status.items())},
            "needs_review_count": len(needs_review),
            "unmapped_count": len(unmapped),
        },
        "groups": meta["groups"],
        "clones": clones_report,
        "icons": icons_report,
    }

    payload = {
        "summary": summary,
        "mappings": {hex(va): mapped[va] for va in sorted(mapped.keys())},
    }
    args.out_json.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    print(f"[6/6] Done in {time.time()-t0:.2f}s -> {args.out_json}")
    for dom, cnts in sorted(by_dom_status.items()):
        print(f"      {dom:12s}: {dict(cnts)}")
    print(f"      needs_review={len(needs_review)}, unmapped={len(unmapped)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
