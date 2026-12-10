#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 RdWing
#
# z63patch - Nikon Z6III Modifications
# AGPLv3 Open Source. Use is subject to license terms.
# DO NOT ALTER OR REMOVE COPYRIGHT NOTICES OR THIS FILE HEADER.
#
# @package z63patch
# @license AGPLv3 License (https://opensource.org/licenses/AGPL-3.0)
#
#   Copyright (C) 2026 RdWing
#
"""Build C2.00 arm-time gate with Z63_CARD_SLOT=1 (SD Slot 2, B:\\) and pack SD card package:
  - Z63PATCH.BIN (393,392 B: 64 B header + 112 B GUARD + 393,216 B PATCH)
  - Z63ARM.BIN   (64 B matched arm file with identical build_id)
  - package_manifest.json (SHA-256, build_id, CRC32, binary self-checks)

Run in Linux / WSL (where clang is available):
    python3 tools/pack_card_patch.py
"""
import argparse
import hashlib
import json
import os
import struct
import sys
import zlib
from pathlib import Path

# Pre-parse --target and --card-slot before importing z63patch so module constants bind cleanly.
_DEFAULT_TARGET = 'c200'
_DEFAULT_SLOT = '1'
_target_val = _DEFAULT_TARGET
_slot_val = _DEFAULT_SLOT
for _i, _a in enumerate(sys.argv[1:]):
    if _a == '--target' and _i + 2 < len(sys.argv):
        _target_val = sys.argv[_i + 2]
    elif _a.startswith('--target='):
        _target_val = _a.split('=', 1)[1]
    elif _a == '--card-slot' and _i + 2 < len(sys.argv):
        _slot_val = sys.argv[_i + 2]
    elif _a.startswith('--card-slot='):
        _slot_val = _a.split('=', 1)[1]

os.environ['Z63_TARGET'] = _target_val
os.environ['Z63_CARD_SLOT'] = _slot_val

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from z63patch import arm_time as A
from z63patch import gate
from z63patch import verify_gate
from z63patch import verify_arm_time as V

MAIN_BASE = 0x40160000
GUARD_VA = 0x40194F00
GUARD_BYTES = 112
PATCH_VA = 0x401A0000
PATCH_BYTES = 0x60000  # 393,216 B (0x401A0000..0x40200000)

PAT_MAGIC = b'Z63PAT\x00\x01'
PAT_HEADER_BYTES = 64
PAT_TOTAL_BYTES = PAT_HEADER_BYTES + GUARD_BYTES + PATCH_BYTES  # 393,392 B
FW_VERSION_MAP = {'c200': 0x00020000, 'c201': 0x00020100}


def default_stock_main(target: str) -> Path:
    base_dir = Path(os.environ.get('Z63PATCH_DIR', str(ROOT)))
    return base_dir / 'tmp_fw' / f'stock_{target}_main.raw'


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def crc32_ieee(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


def pack_z63patch(guard_blob: bytes, patch_blob: bytes, build_id: int, fw_version: int, flags: int = 0) -> tuple[bytes, dict]:
    if len(guard_blob) != GUARD_BYTES:
        raise ValueError(f'guard_blob must be {GUARD_BYTES} B, got {len(guard_blob)}')
    if len(patch_blob) != PATCH_BYTES:
        raise ValueError(f'patch_blob must be {PATCH_BYTES} B, got {len(patch_blob)}')

    payload_crc = crc32_ieee(guard_blob + patch_blob)
    hdr_wo_crc = struct.pack(
        '<8sIIQIII24s',
        PAT_MAGIC,
        fw_version,
        flags,
        build_id,
        GUARD_BYTES,
        PATCH_BYTES,
        payload_crc,
        b'\x00' * 24,
    )
    if len(hdr_wo_crc) != 60:
        raise ValueError(f'internal header size mismatch: {len(hdr_wo_crc)}')
    hdr_crc = crc32_ieee(hdr_wo_crc)
    header = hdr_wo_crc + struct.pack('<I', hdr_crc)
    if len(header) != PAT_HEADER_BYTES:
        raise ValueError(f'header must be {PAT_HEADER_BYTES} B, got {len(header)}')

    blob = header + guard_blob + patch_blob
    if len(blob) != PAT_TOTAL_BYTES:
        raise ValueError(f'Z63PATCH.BIN must be {PAT_TOTAL_BYTES} B, got {len(blob)}')

    info = {
        'magic': PAT_MAGIC.hex(),
        'fw_version': f'0x{fw_version:08x}',
        'flags': flags,
        'build_id': f'{build_id:016x}',
        'guard_bytes': GUARD_BYTES,
        'payload_bytes': PATCH_BYTES,
        'payload_crc32': f'0x{payload_crc:08x}',
        'header_crc32': f'0x{hdr_crc:08x}',
        'total_bytes': len(blob),
    }
    return blob, info


def verify_packed_package(patch_bin: bytes, arm_bin: bytes, expected_build_id: int, card_slot: int, stage: str) -> dict:
    """Parse back Z63PATCH.BIN & Z63ARM.BIN from scratch and verify all invariants."""
    if len(patch_bin) != PAT_TOTAL_BYTES:
        raise ValueError(f'Z63PATCH.BIN size mismatch: {len(patch_bin)} != {PAT_TOTAL_BYTES}')
    if len(arm_bin) != 64:
        raise ValueError(f'Z63ARM.BIN size mismatch: {len(arm_bin)} != 64')

    magic, fw_ver, flags, bid, g_bytes, p_bytes, p_crc, reserved, h_crc = struct.unpack_from('<8sIIQIII24sI', patch_bin, 0)
    if magic != PAT_MAGIC:
        raise ValueError(f'bad Z63PATCH magic: {magic!r}')
    if flags != 0:
        raise ValueError(f'unexpected flags: {flags}')
    if g_bytes != GUARD_BYTES or p_bytes != PATCH_BYTES:
        raise ValueError(f'bad sizes in header: guard={g_bytes}, payload={p_bytes}')
    if reserved != b'\x00' * 24:
        raise ValueError('reserved bytes in Z63PATCH header are non-zero')

    calc_h_crc = crc32_ieee(patch_bin[:60])
    if h_crc != calc_h_crc:
        raise ValueError(f'header_crc32 mismatch: got 0x{h_crc:08x}, expected 0x{calc_h_crc:08x}')

    guard_blob = patch_bin[PAT_HEADER_BYTES:PAT_HEADER_BYTES + GUARD_BYTES]
    patch_blob = patch_bin[PAT_HEADER_BYTES + GUARD_BYTES:]
    calc_p_crc = crc32_ieee(guard_blob + patch_blob)
    if p_crc != calc_p_crc:
        raise ValueError(f'payload_crc32 mismatch: got 0x{p_crc:08x}, expected 0x{calc_p_crc:08x}')

    # Cross-check build_id across all 4 locations:
    #   1) Z63PATCH.BIN header +0x10
    #   2) Z63ARM.BIN +0x08
    #   3) GUARD literal +0x68 (104)
    #   4) PATCH Z63GATE1 header +0x5FF08 (0x401FFF08)
    arm_magic = arm_bin[:8]
    arm_bid = struct.unpack_from('<Q', arm_bin, 8)[0]
    arm_crc = struct.unpack_from('<I', arm_bin, 60)[0]
    if arm_magic != b'Z63ARM\x00\x01':
        raise ValueError(f'bad Z63ARM magic: {arm_magic!r}')
    if arm_crc != crc32_ieee(arm_bin[:60]):
        raise ValueError('Z63ARM.BIN CRC32 mismatch')
    guard_bid = struct.unpack_from('<Q', guard_blob, 104)[0]
    gate_magic = patch_blob[0x5FF00:0x5FF08]
    gate_bid = struct.unpack_from('<Q', patch_blob, 0x5FF08)[0]
    if gate_magic != b'Z63GATE1':
        raise ValueError(f'bad Z63GATE1 magic inside PATCH: {gate_magic!r}')
    if not (bid == expected_build_id == arm_bid == guard_bid == gate_bid):
        raise ValueError(
            f'build_id mismatch: expected={expected_build_id:016x} pat={bid:016x} '
            f'arm={arm_bid:016x} guard={guard_bid:016x} gate={gate_bid:016x}'
        )

    # Decode GUARD to confirm it loads the exact expected DETECT sample address.
    _, loads = V.decode_guard(guard_blob)
    loaded_addrs = {a for _, a in loads}
    if A.DETECT_SAMPLE not in loaded_addrs:
        raise ValueError(f'GUARD does not load expected DETECT_SAMPLE {A.DETECT_SAMPLE:#x}; loads={sorted(hex(x) for x in loaded_addrs)}')

    # Verify drive-letter strings inside PATCH blob match Z63_CARD_SLOT.
    prefix = b'B:\\' if card_slot == 1 else b'A:\\'
    wrong_prefix = b'A:\\' if card_slot == 1 else b'B:\\'
    if (prefix + b'Z63ARM.BIN\x00') not in patch_blob:
        raise ValueError(f'expected {prefix.decode()}Z63ARM.BIN not found in PATCH blob')
    if (wrong_prefix + b'Z63ARM.BIN\x00') in patch_blob:
        raise ValueError(f'unexpected {wrong_prefix.decode()}Z63ARM.BIN found in PATCH blob')

    probe_checked = False
    if 'probe' in gate.COMPOSITIONS.get(stage, ()):
        probe_checked = True
        for fname in (b'Z63SNAP.TXT\x00', b'Z63TRACE.TXT\x00', b'Z63DIFF.TXT\x00', b'Z63PROBE.CFG\x00'):
            if (prefix + fname) not in patch_blob:
                raise ValueError(f'expected {(prefix + fname).decode().rstrip(chr(0))} not found in PATCH blob')
            if (wrong_prefix + fname) in patch_blob:
                raise ValueError(f'unexpected {(wrong_prefix + fname).decode().rstrip(chr(0))} found in PATCH blob')

    zhfont_checked = False
    if 'zhfont' in gate.COMPOSITIONS.get(stage, ()):
        zhfont_checked = True
        if b'B:\\FONTS\\ZH_FULL.HIF\x00' not in patch_blob:
            raise ValueError('expected B:\\FONTS\\ZH_FULL.HIF not found in PATCH blob')

    return {
        'ok': True,
        'build_id_4way_match': True,
        'header_crc32_ok': True,
        'payload_crc32_ok': True,
        'arm_crc32_ok': True,
        'guard_detect_sample': f'0x{A.DETECT_SAMPLE:x}',
        'arm_path_verified': f'{prefix.decode()}Z63ARM.BIN',
        'probe_paths_verified': probe_checked,
        'zhfont_b_path_verified': zhfont_checked,
    }


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--stock-main', type=Path, default=None, help='path to stock C2.00 MAIN raw image')
    p.add_argument('--target', choices=('c200', 'c201'), default=_DEFAULT_TARGET)
    p.add_argument('--card-slot', type=int, choices=(0, 1), default=int(_DEFAULT_SLOT),
                   help='0=CFexpress (A:), 1=SD Slot 2 (B:, default)')
    p.add_argument('--stage', default='s7-all2', choices=gate.STAGES,
                   help='composed gate stage to build (default: s7-all2)')
    p.add_argument('--compiler', default='clang')
    p.add_argument('--output-dir', type=Path, default=ROOT / 'out' / 'sd_card_package',
                   help='output directory for Z63ARM.BIN, Z63PATCH.BIN, package_manifest.json')
    p.add_argument('--write-main', action='store_true',
                   help='also write MAIN.DO_NOT_FLASH.raw and build_manifest.json into output-dir')
    p.add_argument('--inject-fail', action='store_true',
                   help='negative self-test: corrupt 1 byte in Z63PATCH.BIN and confirm verifier rejects it')
    a = p.parse_args(argv)

    stock_path = a.stock_main or default_stock_main(a.target)
    if not stock_path.exists():
        p.exit(2, f'stock MAIN image not found: {stock_path}\n')

    stock = stock_path.read_bytes()
    data, manifest = gate.build(stock, a.stage, a.compiler)

    # Independent gate verifier must accept the built image before we pack it.
    v_out = verify_gate.verify(stock, data, a.stage, recipe_data=gate.recipe(manifest), pinned=False)
    if not v_out.get('accepted'):
        p.exit(2, 'independent verifier rejected the built image\n')

    guard_off = GUARD_VA - MAIN_BASE
    patch_off = PATCH_VA - MAIN_BASE
    guard_blob = data[guard_off:guard_off + GUARD_BYTES]
    patch_blob = data[patch_off:patch_off + PATCH_BYTES]
    build_id = int(manifest['header']['build_id'], 16)
    fw_version = FW_VERSION_MAP[a.target]

    patch_bin, pat_info = pack_z63patch(guard_blob, patch_blob, build_id, fw_version, flags=0)
    arm_bin = gate.arm_file(manifest)

    checks = verify_packed_package(patch_bin, arm_bin, build_id, a.card_slot, a.stage)

    if a.inject_fail:
        bad = bytearray(patch_bin)
        bad[-1] ^= 0x01
        try:
            verify_packed_package(bytes(bad), arm_bin, build_id, a.card_slot, a.stage)
        except ValueError as exc:
            print(json.dumps({'inject_fail': 'PASS (corrupted payload rejected)', 'error': str(exc)}, indent=2))
            return 0
        p.exit(2, 'inject-fail FAILED: corrupted Z63PATCH.BIN was unexpectedly accepted!\n')

    a.output_dir.mkdir(parents=True, exist_ok=True)
    patch_out = a.output_dir / 'Z63PATCH.BIN'
    arm_out = a.output_dir / 'Z63ARM.BIN'
    manifest_out = a.output_dir / 'package_manifest.json'

    patch_out.write_bytes(patch_bin)
    arm_out.write_bytes(arm_bin)
    if a.write_main:
        (a.output_dir / 'MAIN.DO_NOT_FLASH.raw').write_bytes(data)
        (a.output_dir / 'build_manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')

    pkg_manifest = {
        'schema': 1,
        'target': a.target,
        'fw_version': f'0x{fw_version:08x}',
        'stage': a.stage,
        'card_slot': a.card_slot,
        'card_drive': 'B:\\' if a.card_slot == 1 else 'A:\\',
        'detect_sample_va': f'0x{A.DETECT_SAMPLE:x}',
        'detect_event_va': f'0x{A.DETECT_SAMPLE + 7:x}',
        'build_id': f'{build_id:016x}',
        'groups_mask': f'0x{manifest["groups"]:04x}',
        'composition': manifest['composition'],
        'independent_verifier_accepted': True,
        'files': {
            'Z63PATCH.BIN': {
                'bytes': len(patch_bin),
                'sha256': sha256_hex(patch_bin),
                **pat_info,
                'guard_sha256': sha256_hex(guard_blob),
                'patch_sha256': sha256_hex(patch_blob),
            },
            'Z63ARM.BIN': {
                'bytes': len(arm_bin),
                'sha256': sha256_hex(arm_bin),
                'crc32': f'0x{crc32_ieee(arm_bin[:60]):08x}',
                'build_id': f'{build_id:016x}',
                'groups_mask': f'0x{manifest["groups"]:04x}',
            },
        },
        'self_checks': checks,
    }
    manifest_out.write_text(json.dumps(pkg_manifest, indent=2) + '\n')
    print(json.dumps(pkg_manifest, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
