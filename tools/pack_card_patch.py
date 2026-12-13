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
"""Build the C2.01 arm-time gate (SD slot 2, B:\\) and pack the *v2 nested* SD card package:

  - Z63PATCH.BIN  393,456 B = 128 B header + 112 B GUARD + 393,216 B PATCH   ("Z63PAT\\0\\2")
  - Z63ARM.BIN    64 B      = magic + build_id + enable/groups + SHA-256 of the whole
                              Z63PATCH.BIN + CRC32                                 ("Z63ARM\\0\\2")
  - package_manifest.json   SHA-256/CRC32 of both files and every self-check below

The v2 layout is the one native/card_loader/loader.c verifies (abi_contract.md section 3):
  header +0x0C fw_version 0x00020001, +0x28 fw_digest (the stock C2.01 MAIN_SHA256),
  +0x10 build_id == the ARM file's build_id, +0x24 CRC32 and +0x48 SHA-256 over GUARD+PATCH,
  +0x48... and the ARM file's patch_file_sha256 over the whole Z63PATCH.BIN. All of them must match
  before the loader allocates, remaps or hooks anything.

Run in Linux / WSL (where clang is available):
    python3 tools/pack_card_patch.py                 # default stage s7-all2
    python3 tools/pack_card_patch.py --inject-fail   # negative self-test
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
_DEFAULT_TARGET = 'c201'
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
from z63patch import gate_groups as GG
from z63patch.image import MAIN_SHA256

MAIN_BASE = 0x40160000
GUARD_VA = 0x40194F00
GUARD_BYTES = 112
PATCH_VA = 0x401A0000
PATCH_BYTES = 0x60000  # 393,216 B (0x401A0000..0x40200000)

# v2 nested package (abi_contract.md section 3). The loader fails closed on every one of these.
PAT_MAGIC = b'Z63PAT\x00\x02'
ARM_MAGIC = b'Z63ARM\x00\x02'
PAT_HEADER_BYTES = 128
ARM_BYTES = 64
PAT_TOTAL_BYTES = PAT_HEADER_BYTES + GUARD_BYTES + PATCH_BYTES  # 393,456 B
ABI_MIN = 2                    # header +0x0A min_abi and +0x74 arm_schema
ARM_SCHEMA = 2
# (major<<16)|decimal minor, as mksappatch.FW_VERSIONS ("minor number is decimal"): C2.01 -> 0x00020001.
# Must equal loader.c FW_VERSION_C201 (the loader fails closed on mismatch).
FW_VERSION_MAP = {'c201': 0x00020001}
# The firmware fingerprint the loader pins: the stock C2.01 EG image, not the patched NOR.
FW_DIGEST = bytes.fromhex(MAIN_SHA256)
LOADER_DRIVE = b'B:\\'         # native/card_loader/loader.c opens B:\Z63ARM.BIN / B:\Z63PATCH.BIN


def default_stock_main(target: str) -> Path:
    base_dir = Path(os.environ.get('Z63PATCH_DIR', str(ROOT)))
    return base_dir / 'tmp_fw' / f'stock_{target}_main.raw'


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def crc32_ieee(data: bytes) -> int:
    return zlib.crc32(data) & 0xFFFFFFFF


def pack_z63patch(guard_blob: bytes, patch_blob: bytes, build_id: int, fw_version: int,
                  fw_digest: bytes = FW_DIGEST, flags: int = 0) -> tuple[bytes, dict]:
    if len(guard_blob) != GUARD_BYTES:
        raise ValueError(f'guard_blob must be {GUARD_BYTES} B, got {len(guard_blob)}')
    if len(patch_blob) != PATCH_BYTES:
        raise ValueError(f'patch_blob must be {PATCH_BYTES} B, got {len(patch_blob)}')
    if len(fw_digest) != 32:
        raise ValueError(f'fw_digest must be 32 B, got {len(fw_digest)}')

    payload = guard_blob + patch_blob
    payload_crc = crc32_ieee(payload)
    payload_sha = hashlib.sha256(payload).digest()

    hdr = bytearray(PAT_HEADER_BYTES)
    struct.pack_into('<Q', hdr, 0x00, struct.unpack('<Q', PAT_MAGIC)[0])
    struct.pack_into('<H', hdr, 0x08, PAT_HEADER_BYTES)
    struct.pack_into('<H', hdr, 0x0A, ABI_MIN)
    struct.pack_into('<I', hdr, 0x0C, fw_version)
    struct.pack_into('<Q', hdr, 0x10, build_id)
    struct.pack_into('<I', hdr, 0x18, flags)
    struct.pack_into('<I', hdr, 0x1C, GUARD_BYTES)
    struct.pack_into('<I', hdr, 0x20, PATCH_BYTES)
    struct.pack_into('<I', hdr, 0x24, payload_crc)
    hdr[0x28:0x48] = fw_digest
    hdr[0x48:0x68] = payload_sha
    struct.pack_into('<I', hdr, 0x68, PAT_TOTAL_BYTES)
    struct.pack_into('<I', hdr, 0x6C, PATCH_VA)
    struct.pack_into('<I', hdr, 0x70, GUARD_VA)
    struct.pack_into('<I', hdr, 0x74, ARM_SCHEMA)
    struct.pack_into('<I', hdr, 0x78, 0)
    struct.pack_into('<I', hdr, 0x7C, crc32_ieee(bytes(hdr[:0x7C])))

    blob = bytes(hdr) + payload
    if len(blob) != PAT_TOTAL_BYTES:
        raise ValueError(f'Z63PATCH.BIN must be {PAT_TOTAL_BYTES} B, got {len(blob)}')

    info = {
        'schema': 2,
        'magic': PAT_MAGIC.hex(),
        'fw_version': f'0x{fw_version:08x}',
        'min_abi': ABI_MIN,
        'flags': flags,
        'build_id': f'{build_id:016x}',
        'header_bytes': PAT_HEADER_BYTES,
        'guard_bytes': GUARD_BYTES,
        'payload_bytes': PATCH_BYTES,
        'payload_crc32': f'0x{payload_crc:08x}',
        'payload_sha256': payload_sha.hex(),
        'fw_digest': fw_digest.hex(),
        'total_bytes': len(blob),
        'patch_va': hex(PATCH_VA),
        'guard_va': hex(GUARD_VA),
        'arm_schema': ARM_SCHEMA,
        'header_crc32': f"0x{struct.unpack_from('<I', hdr, 0x7C)[0]:08x}",
    }
    return blob, info


def pack_z63arm(patch_bin: bytes, build_id: int, groups_mask: int) -> tuple[bytes, dict]:
    """v2 ARM: 64 B, enable bit0, group mask, SHA-256 of the whole Z63PATCH.BIN, CRC32."""
    body = bytearray(64)
    body[0:8] = ARM_MAGIC
    struct.pack_into('<Q', body, 0x08, build_id)
    struct.pack_into('<Q', body, 0x10, groups_mask)          # bit0 = enable, rest = group mask
    body[0x18:0x38] = hashlib.sha256(patch_bin).digest()
    struct.pack_into('<I', body, 0x38, 0)
    struct.pack_into('<I', body, 0x3C, crc32_ieee(bytes(body[:0x3C])))
    info = {
        'schema': 2,
        'magic': ARM_MAGIC.hex(),
        'build_id': f'{build_id:016x}',
        'enable': bool(groups_mask & 1),
        'groups_mask': f'0x{groups_mask:04x}',
        'patch_file_sha256': body[0x18:0x38].hex(),
        'crc32': f"0x{struct.unpack_from('<I', body, 0x3C)[0]:08x}",
        'bytes': ARM_BYTES,
    }
    return bytes(body), info


def verify_packed_package(patch_bin: bytes, arm_bin: bytes, expected_build_id: int, card_slot: int,
                          stage: str) -> dict:
    """Parse back Z63PATCH.BIN and Z63ARM.BIN from scratch and verify every loader-side invariant."""
    if len(patch_bin) != PAT_TOTAL_BYTES:
        raise ValueError(f'Z63PATCH.BIN size mismatch: {len(patch_bin)} != {PAT_TOTAL_BYTES}')
    if len(arm_bin) != ARM_BYTES:
        raise ValueError(f'Z63ARM.BIN size mismatch: {len(arm_bin)} != {ARM_BYTES}')

    if patch_bin[:8] != PAT_MAGIC:
        raise ValueError(f'bad Z63PATCH magic: {patch_bin[:8]!r}')
    hdr_bytes, min_abi = struct.unpack_from('<HH', patch_bin, 0x08)
    fw_ver, = struct.unpack_from('<I', patch_bin, 0x0C)
    bid, = struct.unpack_from('<Q', patch_bin, 0x10)
    flags, g_bytes, p_bytes, p_crc = struct.unpack_from('<IIII', patch_bin, 0x18)
    fw_digest = patch_bin[0x28:0x48]
    payload_sha = patch_bin[0x48:0x68]
    total_bytes, patch_va, guard_va, arm_schema, reserved, h_crc = struct.unpack_from('<IIIIII', patch_bin, 0x68)

    if hdr_bytes != PAT_HEADER_BYTES or min_abi != ABI_MIN:
        raise ValueError(f'bad header/min_abi: {hdr_bytes}, {min_abi}')
    if flags != 0:
        raise ValueError(f'unexpected flags: {flags}')
    if g_bytes != GUARD_BYTES or p_bytes != PATCH_BYTES:
        raise ValueError(f'bad sizes in header: guard={g_bytes}, payload={p_bytes}')
    if total_bytes != PAT_TOTAL_BYTES or patch_va != PATCH_VA or guard_va != GUARD_VA:
        raise ValueError(f'bad constants in header: total={total_bytes}, patch_va={patch_va:#x}, guard_va={guard_va:#x}')
    if arm_schema != ARM_SCHEMA or reserved != 0:
        raise ValueError(f'bad arm_schema/reserved: {arm_schema}, {reserved}')
    if fw_digest != FW_DIGEST:
        raise ValueError(f'fw_digest {fw_digest.hex()} != the embedded C2.01 MAIN_SHA256 {FW_DIGEST.hex()}')
    if fw_ver != FW_VERSION_MAP['c201']:
        raise ValueError(f'fw_version {fw_ver:#x} != {FW_VERSION_MAP["c201"]:#x}')

    calc_h_crc = crc32_ieee(patch_bin[:0x7C])
    if h_crc != calc_h_crc:
        raise ValueError(f'header_crc32 mismatch: got 0x{h_crc:08x}, expected 0x{calc_h_crc:08x}')

    guard_blob = patch_bin[PAT_HEADER_BYTES:PAT_HEADER_BYTES + GUARD_BYTES]
    patch_blob = patch_bin[PAT_HEADER_BYTES + GUARD_BYTES:]
    calc_p_crc = crc32_ieee(guard_blob + patch_blob)
    if p_crc != calc_p_crc:
        raise ValueError(f'payload_crc32 mismatch: got 0x{p_crc:08x}, expected 0x{calc_p_crc:08x}')
    calc_p_sha = hashlib.sha256(guard_blob + patch_blob).digest()
    if payload_sha != calc_p_sha:
        raise ValueError(f'payload_sha256 mismatch: got {payload_sha.hex()}, expected {calc_p_sha.hex()}')

    # Z63ARM.BIN v2: magic, CRC32, enable bit, and the SHA-256 of the whole Z63PATCH.BIN.
    if arm_bin[:8] != ARM_MAGIC:
        raise ValueError(f'bad Z63ARM magic: {arm_bin[:8]!r}')
    arm_bid, = struct.unpack_from('<Q', arm_bin, 0x08)
    arm_flags, = struct.unpack_from('<Q', arm_bin, 0x10)
    arm_sha = arm_bin[0x18:0x38]
    arm_reserved, arm_crc = struct.unpack_from('<II', arm_bin, 0x38)
    if arm_crc != crc32_ieee(arm_bin[:0x3C]):
        raise ValueError('Z63ARM.BIN CRC32 mismatch')
    if arm_reserved != 0:
        raise ValueError('Z63ARM.BIN reserved word is non-zero')
    if not arm_flags & 1:
        raise ValueError('Z63ARM.BIN enable bit0 is clear (the loader would reject it)')
    if arm_sha != hashlib.sha256(patch_bin).digest():
        raise ValueError('Z63ARM.BIN patch_file_sha256 does not bind this Z63PATCH.BIN')

    # build_id across all four locations:
    #   1) Z63PATCH.BIN header +0x10   2) Z63ARM.BIN +0x08
    #   3) GUARD literal +0x68         4) PATCH Z63GATE1 header +0x5FF08
    guard_bid, = struct.unpack_from('<Q', guard_blob, 104)
    gate_magic = patch_blob[0x5FF00:0x5FF08]
    gate_bid, = struct.unpack_from('<Q', patch_blob, 0x5FF08)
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
        raise ValueError(f'GUARD does not load expected DETECT_SAMPLE {A.DETECT_SAMPLE:#x}; '
                         f'loads={sorted(hex(x) for x in loaded_addrs)}')

    # The loader opens B:\Z63ARM.BIN and B:\Z63PATCH.BIN; check the drive letter in the payload.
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
        'schema': 2,
        'build_id_4way_match': True,
        'header_crc32_ok': True,
        'payload_crc32_ok': True,
        'payload_sha256_ok': True,
        'arm_crc32_ok': True,
        'arm_binds_patch_file': True,
        'fw_digest_matches_stock_c201': True,
        'fw_version_ok': True,
        'guard_detect_sample': f'0x{A.DETECT_SAMPLE:x}',
        'arm_path_verified': f'{prefix.decode()}Z63ARM.BIN',
        'drive_letter_matches_loader': card_slot == 1,
        'probe_paths_verified': probe_checked,
        'zhfont_b_path_verified': zhfont_checked,
    }


def negative_selftest(patch_bin: bytes, arm_bin: bytes, build_id: int, card_slot: int, stage: str) -> dict:
    """Every corruption the loader gates on must be rejected here too (--inject-fail)."""
    cases = {}

    def rejected(name, patched_patch, patched_arm=None):
        try:
            verify_packed_package(patched_patch, patched_arm or arm_bin, build_id, card_slot, stage)
        except ValueError as exc:
            cases[name] = f'REJECTED ({exc})'
        else:
            cases[name] = 'ACCEPTED -- FAILED'

    bad = bytearray(patch_bin); bad[-1] ^= 0x01
    rejected('payload bit flip', bytes(bad))
    bad = bytearray(patch_bin); bad[0x10] ^= 0x01
    rejected('build_id bit flip', bytes(bad))
    bad = bytearray(patch_bin); bad[0x28] ^= 0x01
    rejected('fw_digest bit flip', bytes(bad))
    bad = bytearray(patch_bin); bad[0x49] ^= 0x01
    rejected('payload_sha256 bit flip', bytes(bad))
    bad = bytearray(patch_bin); bad[0x0C] ^= 0x01
    rejected('fw_version bit flip', bytes(bad))
    bad = bytearray(arm_bin); bad[0x18] ^= 0x01
    rejected('arm patch_file_sha256 bit flip', patch_bin, bytes(bad))
    bad = bytearray(arm_bin); bad[0x10] &= ~1
    rejected('arm enable bit cleared', patch_bin, bytes(bad))
    bad = bytearray(arm_bin); bad[0x08] ^= 0x01
    rejected('arm build_id bit flip', patch_bin, bytes(bad))
    failed = {k: v for k, v in cases.items() if not v.startswith('REJECTED')}
    if failed:
        raise ValueError(f'negative self-test failures: {failed}')
    return cases


def base_manifest_path() -> Path:
    """Where the Flash-base ABI manifest is expected.

    `Z63_CARDLOADER_MANIFEST` may name it explicitly (the gate module reads the same
    variable); otherwise it is the base build output sitting next to this checkout.
    """
    source = os.environ.get('Z63_CARDLOADER_MANIFEST')
    if source and source != 'stock':
        return Path(source)
    return ROOT / 'out' / 'cardloader_manifest.json'


def names_base_abi(error_text: str, manifest_path: Path) -> bool:
    """Does this build error mention a VA the Flash base manifest owns (setup rows/events/handlers)?"""
    try:
        abi = json.loads(manifest_path.read_text(encoding='utf-8-sig'))['setup_abi']
    except (OSError, ValueError, KeyError):
        return False
    text = error_text.lower()
    keys = ('setup_rows_va', 'setup_events_va', 'setup_entry_va', 'setup_refresh_va',
            'sub_entry_va', 'row50_event_ptr')
    return any(str(abi.get(k, '')).lower() in text for k in keys)


def self_test(stage: str) -> dict:
    """Exercise the v2 packer/verifier on a structurally valid (synthetic) GUARD+PATCH pair.

    It does not test the gate code; it tests this script's v2 layout, every invariant the loader
    gates on, and the negative self-test, without depending on a gate build.
    """
    build_id = 0x0123456789ABCDEF
    guard = A.guard_words_v2(getattr(GG, 'CORE_LO', A.PATCH_LO), build_id)
    patch = bytearray(PATCH_BYTES)
    patch[0x5FF00:0x5FF08] = b'Z63GATE1'
    struct.pack_into('<Q', patch, 0x5FF08, build_id)
    arm_path = b'B:\\Z63ARM.BIN\x00'
    patch[0x100:0x100 + len(arm_path)] = arm_path
    groups = gate.COMPOSITIONS.get(stage, ())
    if 'probe' in groups:
        off = 0x200
        for fname in (b'Z63SNAP.TXT\x00', b'Z63TRACE.TXT\x00', b'Z63DIFF.TXT\x00', b'Z63PROBE.CFG\x00'):
            probe = b'B:\\' + fname
            patch[off:off + len(probe)] = probe
            off += 32
    if 'zhfont' in groups:
        font = b'B:\\FONTS\\ZH_FULL.HIF\x00'
        patch[0x300:0x300 + len(font)] = font
    patch_bin, pat_info = pack_z63patch(guard, bytes(patch), build_id, FW_VERSION_MAP['c201'])
    arm_bin, arm_info = pack_z63arm(patch_bin, build_id, 0xffff)
    checks = verify_packed_package(patch_bin, arm_bin, build_id, 1, stage)
    negatives = negative_selftest(patch_bin, arm_bin, build_id, 1, stage)
    return {'status': 'PASS', 'patch_bytes': len(patch_bin), 'arm_bytes': len(arm_bin),
            'patch': pat_info, 'arm': arm_info, 'checks': checks, 'negative_cases': negatives}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--stock-main', type=Path, default=None, help='path to the stock C2.01 MAIN raw image')
    p.add_argument('--target', choices=('c201',), default=_DEFAULT_TARGET)
    p.add_argument('--card-slot', type=int, choices=(0, 1), default=int(_DEFAULT_SLOT),
                   help='0=CFexpress (A:), 1=SD Slot 2 (B:, default; the flash base always uses B:\\)')
    p.add_argument('--stage', default='s7-all2', choices=gate.STAGES,
                   help='composed gate stage to build (default: s7-all2; 4.8K is never implied)')
    p.add_argument('--compiler', default='clang')
    p.add_argument('--output-dir', type=Path, default=ROOT / 'out' / 'sd_card_package',
                   help='output directory for Z63ARM.BIN, Z63PATCH.BIN, package_manifest.json')
    p.add_argument('--write-main', action='store_true',
                   help='also write MAIN.DO_NOT_FLASH.raw and build_manifest.json into output-dir')
    p.add_argument('--inject-fail', action='store_true',
                   help='negative self-test: corrupt each gated field and confirm the verifier rejects it')
    p.add_argument('--self-test', action='store_true',
                   help='exercise the v2 packer/verifier/negative tests on a synthetic GUARD+PATCH '
                        '(no gate build, no compiler) and exit')
    a = p.parse_args(argv)

    if a.self_test:
        print(json.dumps(self_test(a.stage), indent=2))
        return 0

    stock_path = a.stock_main or default_stock_main(a.target)
    if not stock_path.exists():
        p.exit(2, f'stock MAIN image not found: {stock_path}\n')

    base_manifest = base_manifest_path()
    if not base_manifest.exists():
        if os.environ.get('Z63_CARDLOADER_MANIFEST') == 'stock':
            print('WARNING: Z63_CARDLOADER_MANIFEST=stock -- this emits a 51-row '
                  'stock-only package, which is not the documented baseline.\n',
                  file=sys.stderr)
        else:
            p.exit(2, 'Flash-base ABI manifest not found: out/cardloader_manifest.json\n'
                      'The SD slot 2 package must be built against the C2.01 Flash base.\n'
                      'The base owns the stock Setup table (51 rows); with no manifest this\n'
                      'packer would emit a different, 51-row image and still report itself\n'
                      'accepted.  Build the base first (tools/build_card_loader.py, in the\n'
                      'card-loader repository), or set Z63_CARDLOADER_MANIFEST to an\n'
                      'existing cardloader_manifest.json.\n')

    stock = stock_path.read_bytes()
    try:
        data, manifest = gate.build(stock, a.stage, a.compiler)
    except ValueError as exc:
        if base_manifest.exists() and names_base_abi(str(exc), base_manifest):
            p.exit(2, f'gate.build() rejected the stock image: {exc}\n'
                      f'The C2.01 Flash base ABI was found at {base_manifest} and the gate records now\n'
                      f'express "base 51 rows -> plugin 52", so the build-time stock check must accept the\n'
                      f'base-owned Setup records from that manifest (z63patch/gate.py records() +\n'
                      f'gate_groups/menu.py BASELINE). The loader side (card-loader repository) and the\n'
                      f'v2 packer are unaffected: run --self-test to validate this script alone.\n')
        raise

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
    groups_mask = manifest['groups']

    patch_bin, pat_info = pack_z63patch(guard_blob, patch_blob, build_id, fw_version)
    arm_bin, arm_info = pack_z63arm(patch_bin, build_id, groups_mask)

    checks = verify_packed_package(patch_bin, arm_bin, build_id, a.card_slot, a.stage)

    if a.inject_fail:
        negatives = negative_selftest(patch_bin, arm_bin, build_id, a.card_slot, a.stage)
        print(json.dumps({'inject_fail': 'PASS (every corrupted variant rejected)', 'cases': negatives}, indent=2))
        return 0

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
        'schema': 2,
        'target': a.target,
        'fw_version': f'0x{fw_version:08x}',
        'fw_digest': FW_DIGEST.hex(),
        'stage': a.stage,
        'card_slot': a.card_slot,
        'card_drive': 'B:\\' if a.card_slot == 1 else 'A:\\',
        'loader_drive': LOADER_DRIVE.decode(),
        'drive_matches_loader': a.card_slot == 1,
        'detect_sample_va': f'0x{A.DETECT_SAMPLE:x}',
        'detect_event_va': f'0x{A.DETECT_SAMPLE + 7:x}',
        'build_id': f'{build_id:016x}',
        'groups_mask': f'0x{groups_mask:04x}',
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
                **arm_info,
            },
        },
        'self_checks': checks,
    }
    manifest_out.write_text(json.dumps(pkg_manifest, indent=2) + '\n')
    if a.card_slot != 1:
        print('WARNING: --card-slot 0 packs A:\\ paths but native/card_loader/loader.c opens B:\\.',
              file=sys.stderr)
    print(json.dumps(pkg_manifest, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())