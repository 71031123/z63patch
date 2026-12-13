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
"""G11, RAW pre-capture (design A2, table-free): in the pre-release burst modes C15/C30, where stock
saves JPEG only, stock also writes a RAW file per frame when the ordinary image-quality type is
RAW+JPEG, and (stage 4) a RAW file instead of the JPEG when the type is RAW. The NEF's previews are the
frame's own JPEG streams. Stock writes the files; the patch does no card I/O, no allocation, no waits or locks, and
every stock change is a BL word. It keeps no per-frame table: each record decides from the frame's
own stock records (the frame mode, the reserved file IDs, the job's HE-strip slot and the RAW
member's descriptor in Y). One translation unit, native/arm_time/groups/precapture.c.

Records (one all-or-none set, installed in rank order, restored in reverse):
  re-store  0x40E89884  bl 0x40C7A5F0 (time read in the TDEC action, after stock cleared the
                        frame's HE-strip slot R+0x6C0 at 0x40E8987C): a buffer kept by the keep goes
                        back into R+0x6C0, so stock's own job teardown frees it
  keep      0x40E89878  bl 0x41045C14 (the TDEC free of the HE strip E): skipped for a marked
                        frame, E handed to the re-store in the TDEC action's stack word [sp+0]
  release   0x40E84C1C  bl 0x41045C14 (the job teardown's free of R+0x6C0, once per job end): a
                        marked frame's in-flight count is left
  fill      0x40E91DE0  bl 0x40E91E44 (primary entry builder; stage 4): the marked frame's RAW
                        entry reads its strip descriptor Y+0x58 and its previews Y+0x100/0x120/0x140,
                        which stock leaves empty in these modes; the strip is filled from E, each
                        preview from the frame's JPEG stream of the same size (Y+0x38/0xA0/0xC0)
  mark      0x40F7F3E4  bl 0x40F703D4 (member table and file IDs at frame submission): frame mode
                        M+0x294 (Q+0x28) 3 -> 0 (RAW+JPEG) or 1 (RAW, stage 4) for that call only,
                        so stock adds and reserves a RAW member (and, for 1, no JPEG member)
Every record is pinned to TX class PC_TX: a marked frame holds one TX count from its mark to its
job teardown, so the gate never restores a record while a marked frame is between those points
(spec 1.8), and a stuck count leaves the records installed (PARTIAL). The number of RAW frames per burst is bounded only by stock's own buffers.

Stages. Stage 4 (all five records), the variant precapture_raw, is the form in s7-all, the all-groups
deliverable. GROUP is stage 2 (keep and re-store only, compiled as the stock calls: behaviour identical
to stock) and stage 3 (mark, keep, re-store, release; no fill) is the variant precapture_mark; both
are kept for the instruction replays. The stage s7-all-precapture-mark (s7-all with stage 3 in the
place of stage 4) exists only with the build switch Z63_PRECAPTURE_EXPERIMENT=1 in the environment
(emulator work only, no reviewed recipe)."""
import dataclasses
import os

from . import Group, bl_word, Code

ID = 11
SLOT = (0x401EC000, 0x401EE000)
STATE = (0x920, 128)
PC_TX = 2                    # TX class of the in-flight count (0 save, 1 i-menu)
EXPERIMENT = os.environ.get('Z63_PRECAPTURE_EXPERIMENT') == '1'   # the build switch for stages 3 and 4

MARK, KEEP, RESTORE, REDIRECT, RELEASE = 0x40F7F3E4, 0x40E89878, 0x40E89884, 0x40E91DE0, 0x40E84C1C
ID_STEP, FREE_E, NOW, ENTRY = 0x40F703D4, 0x41045C14, 0x40C7A5F0, 0x40E91E44


def _code(at, callee, symbol, rank, wrapper, purpose):
    return Code(address=at, old=bl_word(at, callee), symbol=symbol, link=True, cls=wrapper, wrapper=wrapper,
                set='pc', rank=rank, needs_q=True, all_or_none=True, stores=True, tx=1 << PC_TX, purpose=purpose)


R_RESTORE = _code(RESTORE, NOW, 'z63_g11_restore', 1, 'C',
                  'TDEC time read after the slot clear: bl 0x40C7A5F0 -> stock call; a kept E back into R+0x6C0')
R_KEEP = _code(KEEP, FREE_E, 'z63_g11_keep', 2, 'C',
               'TDEC HE-strip free: bl 0x41045C14 -> skipped for a marked frame (E handed on in [sp]), else the stock free')
R_REDIRECT = _code(REDIRECT, ENTRY, 'z63_g11_redirect', 3, 'C',
                   'primary entry builder: bl 0x40E91E44 -> stock, then a marked RAW entry: Y+0x58 from E, previews from the JPEG streams')
R_MARK = _code(MARK, ID_STEP, 'z63_g11_mark', 4, 'A',
               'submission member table and IDs: bl 0x40F703D4 -> frame mode 3 -> 0 or 1 around the stock call')

R_RELEASE = _code(RELEASE, FREE_E, 'z63_g11_release', 3, 'C',
                  'job teardown HE-strip free: bl 0x41045C14 -> a marked frame closed (count left), then the stock free')

# ---- H.265 3:2 playback (C2.00's two playback hooks, hosted here because G10's slot is full) ----
# Without them a 3840 x 2560 clip is played into a stock 2160-row 16:9 surface and the camera hangs
# on the first playback. The stock entries moved +0x10 from C2.00's (0x40CF941C -> 0x40CF942C,
# 0x40D04D78 -> 0x40D04D88); the four BL words are byte-identical to C2.00's, which identifies them.
PB_DIMS, PB_DIMS_SITES = 0x40CF942C, (0x40CF8358, 0x40CF93CC)
PB_RESCASE, PB_RESCASE_SITES = 0x40D04D88, (0x40CFABAC, 0x40CFBDD8)


def _pb(at, callee, symbol, rank, purpose, stores=False):
    return Code(address=at, old=bl_word(at, callee), symbol=symbol, link=True, cls='A', wrapper='C',
                set='pc', rank=rank, needs_q=True, all_or_none=True, stores=stores, purpose=purpose)


R_PB_DIMS = tuple(_pb(at, PB_DIMS, 'z63_g11_pb_dims', 6 + k,
                      'H.265 3:2 playback dims call: bl 0x40CF942C -> the playback height word 2160 -> 2560 '
                      '(0xA032E847E) while G10 holds a kind-2 clip', stores=True)
                  for k, at in enumerate(PB_DIMS_SITES))
R_PB_RESCASE = tuple(_pb(at, PB_RESCASE, 'z63_g11_pb_rescase', 6 + len(R_PB_DIMS) + k,
                         'H.265 3:2 playback resource case: bl 0x40D04D88 -> case 2 for 3840x2560 instead '
                         'of the 1080p default')
                     for k, at in enumerate(PB_RESCASE_SITES))
PB_RECORDS = R_PB_DIMS + R_PB_RESCASE
PB_CALLS = {'stock_g11_pb_dims': PB_DIMS, 'stock_g11_pb_rescase': PB_RESCASE}

STAGES = {}

GROUP = Group(
    id=ID, name='precapture', title='RAW pre-capture (C15/C30), stage 2: keep and re-store, cap 0',
    source='native/arm_time/groups/precapture.c',
    slot=SLOT,
    records=(R_RESTORE, R_KEEP) + PB_RECORDS,
    stock_calls={'stock_free_e': FREE_E, 'stock_now': NOW, **PB_CALLS},
    defines=('-DZ63_PC_STAGE=2', '-DZ63_PC_CAP=0', f'-DZ63_PC_TX={PC_TX}u'),
    state=STATE,
    replay_tests=('tests/test_arm_time_s7_precapture.py',),
    movie_publish=True)          # never reads the published settings word

VARIANTS = (
    dataclasses.replace(GROUP, name='precapture_mark', title='RAW pre-capture, stage 3: mark, keep, re-store, release (no fill)',
                        records=(R_RESTORE, R_KEEP, R_RELEASE, R_MARK) + PB_RECORDS,
                        stock_calls={**GROUP.stock_calls, 'stock_id_step': ID_STEP},
                        defines=('-DZ63_PC_STAGE=3', f'-DZ63_PC_TX={PC_TX}u')),
    dataclasses.replace(GROUP, name='precapture_raw', title='RAW pre-capture, stage 4: mark, keep, re-store, fill, release',
                        records=(R_RESTORE, R_KEEP, R_RELEASE, dataclasses.replace(R_REDIRECT, rank=4),
                                 dataclasses.replace(R_MARK, rank=5)) + PB_RECORDS,
                        stock_calls={**GROUP.stock_calls, 'stock_id_step': ID_STEP, 'stock_entry': ENTRY},
                        defines=('-DZ63_PC_STAGE=4', f'-DZ63_PC_TX={PC_TX}u')))

if EXPERIMENT:
    from .open_gate import STAGES as _ALL
    STAGES['s7-all-precapture-mark'] = tuple('precapture_mark' if n == 'precapture_raw' else n for n in _ALL['s7-all'])
