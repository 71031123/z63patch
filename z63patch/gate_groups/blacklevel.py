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
"""G13, black level flicker fix: sensor register 0x2830 = 0x01 in sensor modes 8-16.

ZR C2.00 writes sensor register 0x2830; the Z6III C2.01 never does. One record, the sensor
dispatcher's only BL to the packet sender (0x4116D4A4 `bl 0x4116D570`, reached by every type whose
handler ends in the shared tail 0x4116D49C). The adapter runs the stock sender with the stock
arguments first. Then, only when that returned 0, the rows are type 9's (x1 is type 9's length list
[0xA04CE57F0] + 0x11F810 and x0 is one of its rows [0xA04CE57F0] + 0x11F6D0 + 16 * r with r 2..10,
i.e. modes 8..16), and the group is LIVE, it calls the stock sender once more with the one packet
81 28 30 01 (length list [4, 0]) built on its own stack. That is the packet the stock sender sends
as the second entry of a [4, 4] list. The stock result is returned. Otherwise, with no page, the
group not selected or not LIVE: the stock call only.

Its own arm bit; requires only the infrastructure (no settings, menu or state). In s7-all, the
all-groups deliverable, and alone in stage s7-blacklevel. Emulator only: DO_NOT_FLASH like every stage. Turning the group off does not
put the register back: the sensor keeps the value until it is powered off."""
import dataclasses

from . import Group, Code, bl_word, b_word, TARGET

ID = 13
SLOT = (0x401C1200, 0x401C2000)                  # Trap #6: G4 takes 0x401BF000..0x401C1200, G13 0x401C1200..0x401C2000
if TARGET == 'c200':
    SEND_CALL, SENDER = 0x4116CECC, 0x4116CF98
    BLOCK_PTR = 0xA04CE13A0
else:
    SEND_CALL, SENDER = 0x4116D4A4, 0x4116D570      # dispatcher tail: bl sender (x0 rows, x1 u16 length list)
    BLOCK_PTR = 0xA04CE57F0                          # sensor block pointer (run-time allocation)
T9_ROWS, T9_LENS, T9_STRIDE = 0x11F6D0, 0x11F810, 16   # type 9: rows of modes 6..18, its length list
FIRST_ROW, LAST_ROW = 2, 10                      # modes 8..16
PACKET = bytes((0x81, 0x28, 0x30, 0x01))

STAGES = {'s7-blacklevel': ('marker', 'blacklevel'), 's7-blackseq': ('marker', 'blacklevel_seq'),
          's7-blackseq-optin': ('marker', 'blacklevel_seq_optin')}

GROUP = Group(
    id=ID, name='blacklevel', title='Black level flicker fix (sensor register 0x2830 = 0x01 in modes 8-16)',
    source='native/arm_time/groups/blacklevel.c',
    slot=SLOT,
    records=(
        Code(address=SEND_CALL, old=bl_word(SEND_CALL, SENDER), symbol='z63_bl_send', link=True, cls='A', wrapper='C',
             needs_q=True,
             purpose='sensor dispatcher tail: after the stock type 9 rows of modes 8-16, one more packet 81 28 30 01 while LIVE'),
    ),
    stock_calls={'stock_send': SENDER},
    replay_tests=('tests/test_arm_time_s7_blacklevel.py',),
    movie_publish=True)          # never reads the published settings word

# Variant blacklevel_seq (stage s7-blackseq): the ZR C2.00 sequence. 81 28 30 08 after every type 7
# (gain) program, and 81 28 30 01 where ZR's periodic step would send it: after an exposure update
# whose request did not change (ordinary branch), or in the periodic pass that ends the stepping
# word's 2 -> 0 step (one pass after a changed request, or after a start command), and right after the
# type 9 send of the two mode-start sequences reached outside mode 17 (0x4116773C, 0x411685C4). Modes
# 8..16 for 0x01, every type 7 row for 0x08. The capture sequence's type 9 (0x4116B2AC) and the still
# set-up sequences (no type 9) get no 0x01. No state of its own.
if TARGET == 'c200':
    GAIN_TAIL, GAIN_BUILDER = 0x4116CCBC, 0x4116CF04
    PUBLISH_CALL, PUBLISHER = 0x41169AFC, 0x411694E8
    PASS_CALL, PASS = 0x40F3F810, 0x41169F08
    CTX = 0xA02AFF300
    STEP = 0xA04CE1368
    SKIP = 0xA04CE1201
    DISPATCH = 0x4116CAE0
    START_T9 = (0x411675F4, 0x411681A8)
    CAPTURE_T9 = 0x4116ACD4
else:
    GAIN_TAIL, GAIN_BUILDER = 0x4116D294, 0x4116D4DC   # dispatcher type 7 case: b builder (tail; builder ends b sender)
    PUBLISH_CALL, PUBLISHER = 0x4116A0D4, 0x41169AC0   # exposure update: bl publisher (w0 = 1, w1 = flags, bit 2 changed)
    PASS_CALL, PASS = 0x40F3F858, 0x4116A4E0           # sensor event handler: bl periodic pass (returns 0)
    CTX = 0xA02B03F90                                  # sensor context: +0 mode, +0x74, +0x188
    STEP = 0xA04CE57B8                                 # stepping word (1 changed, 2 next pass, 0 done)
    SKIP = 0xA04CE5651                                 # periodic pass skip byte (bit 0)
    DISPATCH = 0x4116D0B8                              # sensor command dispatcher (w0 type, x1 context)
    START_T9 = (0x41167BCC, 0x41168780)                # bl dispatcher, w0 = 9, in mode-start sequences 0x4116773C, 0x411685C4
    CAPTURE_T9 = 0x4116B2AC                            # bl dispatcher, w0 = 9, in the capture sequence 0x4116ACEC
OPTIN_DEFINES = ('-DZ63_PRRAW', '-DZ63_BL_OPTIN')   # the record format with the stills opt-in markers (settings_bind.h)
PACKET08 = bytes((0x81, 0x28, 0x30, 0x08))

VARIANTS = (
    dataclasses.replace(
        GROUP, name='blacklevel_seq',
        title='Black level sequence (0x2830 = 0x08 with each gain program, 0x01 one pass later, as ZR C2.00)',
        records=(
            Code(address=GAIN_TAIL, old=b_word(GAIN_TAIL, GAIN_BUILDER), symbol='z63_bls_gain', link=False, cls='A', wrapper='C',
                 set='seq', rank=1, all_or_none=True, needs_q=True,
                 purpose='dispatcher type 7 case: b 0x4116D4DC -> stock builder and sender, then 81 28 30 08 while LIVE'),
            Code(address=PUBLISH_CALL, old=bl_word(PUBLISH_CALL, PUBLISHER), symbol='z63_bls_publish', link=True, cls='A', wrapper='C',
                 set='seq', rank=2, all_or_none=True, needs_q=True,
                 purpose='exposure update: bl publisher -> stock, then 81 28 30 01 for an unchanged request in modes 8-16 while LIVE'),
            Code(address=PASS_CALL, old=bl_word(PASS_CALL, PASS), symbol='z63_bls_pass', link=True, cls='A', wrapper='C',
                 set='seq', rank=3, all_or_none=True, needs_q=True,
                 purpose='event handler: bl periodic pass -> stock, then 81 28 30 01 when it ended the 2 -> 0 step in modes 8-16 while LIVE'),
        ) + tuple(
            Code(address=a, old=bl_word(a, DISPATCH), symbol='z63_bls_start', link=True, cls='A', wrapper='C',
                 set='seq', rank=4 + i, all_or_none=True, needs_q=True,
                 purpose=f'mode-start sequence {f:#x}: bl dispatcher (type 9) -> stock, then 81 28 30 01 in modes 8-16 while LIVE')
            for i, (a, f) in enumerate(zip(START_T9, (0x4116773C, 0x411685C4)))),
        stock_calls={'stock_send': SENDER, 'stock_gain': GAIN_BUILDER, 'stock_publish': PUBLISHER, 'stock_pass': PASS,
                     'stock_dispatch': DISPATCH},
        defines=('-DZ63_BL_SEQ',),
        replay_tests=('tests/test_arm_time_s7_blackseq.py',)),
)

# Variant blacklevel_seq_optin (stage s7-blackseq-optin; storage only, no menu row sets it yet): the
# sequence above, built with the record format that carries the stills opt-in in the marker (v2 0x8000,
# v3 0xe000 next to 0xa000 / 0xc000; settings_bind.h) and with the ProRes RAW re-coding, plus one record:
# the capture sequence's type 9, which sends 81 28 30 01 after the stock call in modes 8..16 only when
# the published word is a record with the opt-in. Without it a still ends on 0x08 as in blacklevel_seq.
_SEQ = VARIANTS[0]
VARIANTS += (
    dataclasses.replace(
        _SEQ, name='blacklevel_seq_optin', title=_SEQ.title + ' with the stills opt-in (record marker)',
        records=_SEQ.records + (
            Code(address=CAPTURE_T9, old=bl_word(CAPTURE_T9, DISPATCH), symbol='z63_bls_capture', link=True, cls='A', wrapper='C',
                 set='seq', rank=6, all_or_none=True, needs_q=True,
                 purpose='capture sequence 0x4116ACEC: bl dispatcher (type 9) -> stock, then 81 28 30 01 in modes 8-16 while LIVE '
                         'when the published record carries the stills opt-in'),),
        defines=_SEQ.defines + OPTIN_DEFINES,
        replay_tests=_SEQ.replay_tests + ('tests/test_settings_record_optin.py',)),
)

# The release 0.2 all-groups stage (gate_groups.ALL2_STAGE): the opt-in variant with the stage's record
# format (all of gate_groups.ALL2_DEFINES), so that it reads the same records as every other reader there.
from . import all2_variant as _all2_variant   # noqa: E402
VARIANTS += (_all2_variant(VARIANTS[1]),)
