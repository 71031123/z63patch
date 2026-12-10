#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
"""Verify that every Simplified Chinese UI string injected for Z6III C2.00 uses
only characters present in either the external full Chinese HIF font
(ZH_FULL.HIF, 6,897 glyphs) or stock Z6III C2.00's native Simplified Chinese UI
table, and fits within Nikon's 12-char (24-byte) UTF-16LE slot limit (0x404068F0).
"""
import argparse
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

SC_START_ANCHOR = "当前无法执行所要求的操".encode("utf-16-le")
TC_START_ANCHOR = "目前無法執行要求的動".encode("utf-16-le")
MAX_UTF16_CHARS = 12


def extract_sc_charset(fw_path: Path):
    data = fw_path.read_bytes()
    sc_start = data.find(SC_START_ANCHOR)
    if sc_start < 0:
        raise RuntimeError("Simplified Chinese anchor not found in firmware")
    tc_start = data.find(TC_START_ANCHOR, sc_start)
    if tc_start < 0:
        raise RuntimeError("Traditional Chinese end anchor not found in firmware")
    sc_text = data[sc_start:tc_start].decode("utf-16-le", errors="ignore")
    chars = set(sc_text)
    cjk_count = sum(1 for c in chars if 0x4E00 <= ord(c) <= 0x9FFF)
    return sc_start, tc_start, chars, cjk_count


def extract_hif_charset(hif_path: Path):
    """Parse a Nikon TAKUMI OpenVG HIF (hif\\x01) binary cmap and return supported chars."""
    b = hif_path.read_bytes()
    if len(b) < 52 or b[:4] != b"hif\x01":
        raise RuntimeError(f"Invalid HIF header in {hif_path}")
    _ver_lo, flags = struct.unpack_from("<HH", b, 4)
    off_cmap, _off_loca, _off_glyf = struct.unpack_from("<3I", b, 0x28)
    if flags != 0:
        raise RuntimeError(f"Unsupported HIF flags={flags:#x} in {hif_path}")
    cnt = struct.unpack_from("<H", b, off_cmap)[0]
    cmap_start = off_cmap + 2
    chars = set()
    total_glyphs = 1  # gid 0
    for idx in range(1, cnt):
        u0, g0, n = struct.unpack_from("<HHH", b, cmap_start + idx * 6)
        for k in range(n):
            cp = u0 + k
            if cp <= 0xFFFF:
                chars.add(chr(cp))
        total_glyphs = max(total_glyphs, g0 + n)
    cjk_count = sum(1 for c in chars if 0x4E00 <= ord(c) <= 0x9FFF)
    sha256 = hashlib.sha256(b).hexdigest()
    return chars, total_glyphs, cjk_count, len(b), sha256


def extract_c200_strings(menu_c: Path):
    text = menu_c.read_text(encoding="utf-8")
    m = re.search(
        r"/\*\s*Z63_ZH_C200_STRINGS_BEGIN\s*\*/(.*?)/\*\s*Z63_ZH_C200_STRINGS_END\s*\*/",
        text,
        flags=re.S,
    )
    if not m:
        raise RuntimeError("Z63_ZH_C200_STRINGS markers not found in menu.c")
    block = m.group(1)
    pairs = re.findall(r'STR\(\s*([A-Za-z0-9_]+)\s*,\s*"([^"]*)"\s*\)', block)
    if not pairs:
        raise RuntimeError("No STR(...) definitions found in C200 Chinese block")
    return pairs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--hif",
        type=Path,
        default=None,
        help="Path to external ZH_FULL.HIF font binary (recommended for Phase 11+)",
    )
    ap.add_argument(
        "--fw",
        type=Path,
        default=Path("eg2010_0200i1.bi"),
        help="Path to stock Z6III C2.00 firmware .bi file (used when --hif is not set)",
    )
    ap.add_argument(
        "--menu",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "native/arm_time/groups/menu.c",
        help="Path to native/arm_time/groups/menu.c",
    )
    ap.add_argument("--json", action="store_true", help="Output JSON report")
    args = ap.parse_args()

    if args.hif is not None:
        charset, total_glyphs, cjk_count, hif_bytes, hif_sha = extract_hif_charset(args.hif)
        source_meta = dict(
            mode="hif",
            hif=str(args.hif),
            hif_bytes=hif_bytes,
            hif_sha256=hif_sha,
            total_glyphs=total_glyphs,
            unique_chars=len(charset),
            unique_cjk=cjk_count,
        )
    else:
        sc_start, tc_start, charset, cjk_count = extract_sc_charset(args.fw)
        source_meta = dict(
            mode="stock_fw",
            firmware=str(args.fw),
            sc_block_range=[hex(sc_start), hex(tc_start)],
            sc_block_bytes=tc_start - sc_start,
            unique_chars=len(charset),
            unique_cjk=cjk_count,
        )

    pairs = extract_c200_strings(args.menu)

    results = []
    all_ok = True
    unique_cjk_used = set()
    for name, val in pairs:
        utf16_len = len(val.encode("utf-16-le")) // 2
        missing = [c for c in val if c not in charset]
        cjk_chars = [c for c in val if 0x4E00 <= ord(c) <= 0x9FFF]
        unique_cjk_used.update(cjk_chars)
        ok = (not missing) and (utf16_len <= MAX_UTF16_CHARS)
        if not ok:
            all_ok = False
        results.append(
            dict(
                symbol=name,
                text=val,
                utf16_chars=utf16_len,
                max_chars=MAX_UTF16_CHARS,
                missing=missing,
                ok=ok,
            )
        )

    report = dict(
        ok=all_ok,
        **source_meta,
        strings_checked=len(results),
        unique_cjk_used=len(unique_cjk_used),
        unique_cjk_list="".join(sorted(unique_cjk_used)),
        strings=results,
    )

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        if args.hif is not None:
            print(
                f"HIF font: {args.hif} ({hif_bytes} B, sha256={hif_sha[:16]}..., "
                f"{total_glyphs} glyphs, {len(charset)} chars, {cjk_count} CJK)"
            )
        else:
            print(
                f"C2.00 SC block: {source_meta['sc_block_range'][0]}..{source_meta['sc_block_range'][1]} "
                f"({source_meta['sc_block_bytes']} B, {len(charset)} chars, {cjk_count} CJK)"
            )
        print(
            f"Checked {len(results)} strings, {len(unique_cjk_used)} unique CJK chars: "
            f"{report['unique_cjk_list']}"
        )
        for r in results:
            flag = "OK" if r["ok"] else "FAIL"
            extra = f" MISSING={r['missing']}" if r["missing"] else ""
            print(f"  [{flag}] {r['symbol']:16s} ({r['utf16_chars']:2d}/{MAX_UTF16_CHARS}) {r['text']}{extra}")
        print(f"OVERALL: {'PASS (0 missing glyphs)' if all_ok else 'FAIL'}")

    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
