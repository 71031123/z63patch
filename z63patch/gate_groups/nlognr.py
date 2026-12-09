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
"""G12, High ISO NR in N-Log with ZR C2.00's log TDNR tables.

Eight records and one clone (docs/zr-c200-port-plan.md section 1):

- the reason-115 tone read (NR menu row available in N-Log for H.265 and ProRes 422 HQ);
- the movie frame builder's next BL (the NR level is stored for N-Log as for tones 0 and 1);
- the TDNR selector's tail into the interpolator: for N-Log (P+0x118 == 0) the interpolator
  clone, whose table-pointer load reads the derived array at ASSET (z63patch.nlog_tdnr);
- the movie NR preparer's four generator BLs (qwords 4, 17, 21, 29): with the extended header
  and a Log tone, the two rows each generator reads come from ZR C2.00's N-Log tables: row pools
  and indexes at NR_ASSET and NR_POOLS, built from the user's tables plus ZR's columns
  (z63patch.nlog_nr_tables); with the fixed header the NR-off table (qword
  b+3) at every level, as ZR C2.00, also for the main NR generator (qword 25, an eighth record).

Its own arm bit; requires only the infrastructure (no settings, menu or state). In s7-all, the
all-groups deliverable, and alone in stage s7-nlognr. DO_NOT_FLASH like every stage."""
from . import Group, Code, Clone, Patch, Derived, b_word, bl_word, TARGET
from .. import nlog_tdnr as NT
from .. import nlog_nr_tables as NRT

ID = 12
SLOT = (0x401C2000, 0x401C4000)
ASSET = (NT.LO, 0x401C5000)
NR_ASSET = (NRT.LO, NRT.HI)                        # upper half of the former core reserve
NR_POOLS = (NRT.LO_B, NRT.HI_B)                    # G2's unused second asset range
if TARGET == 'c200':
    FIXED_Q25 = (0x4112A2D8, 0x4112D3F0, 'stock_q25')
    GENERATORS = ((0x4112A2A8, 0x4112A554, 'z63_nl_q4', 'stock_q4', 4),
                  (0x4112A2C8, 0x4112BFE8, 'z63_nl_q17', 'stock_q17', 17),
                  (0x4112A2D0, 0x4112C9DC, 'z63_nl_q21', 'stock_q21', 21),
                  (0x4112A2E0, 0x4112DDE4, 'z63_nl_q29', 'stock_q29', 29))
    R115_CALL, R115_STOCK = 0x403B0394, 0x403FFCD0
    FRAME_CALL, FRAME_STOCK = 0x40F10EE8, 0x40F1D958
    LEVEL_STOCK = 0x40F0C1B0
    TAIL, INTERP, INTERP_END = 0x41134C70, 0x41134C74, 0x411353F4
else:
    FIXED_Q25 = (0x4112A8B0, 0x4112D9C8, 'stock_q25')   # fixed header only (extended q25 tables are made at run time)
    GENERATORS = ((0x4112A880, 0x4112AB2C, 'z63_nl_q4', 'stock_q4', 4), (0x4112A8A0, 0x4112C5C0, 'z63_nl_q17', 'stock_q17', 17),
                  (0x4112A8A8, 0x4112CFB4, 'z63_nl_q21', 'stock_q21', 21), (0x4112A8B8, 0x4112E3BC, 'z63_nl_q29', 'stock_q29', 29))

    R115_CALL, R115_STOCK = 0x403B0394, 0x403FFCD0     # bl: tone read in reason-115 callback 0x403B0328
    FRAME_CALL, FRAME_STOCK = 0x40F10F10, 0x40F1D988   # bl after the frame builder stored +0x5C0/+0x5BC
    LEVEL_STOCK = 0x40F0C1D8                           # the level getter (key w21+0x201 = 0x40000301)
    TAIL, INTERP, INTERP_END = 0x41135248, 0x4113524C, 0x411359CC
CLONE_AT = 0x401C3800
ROW_PATCH = 0x7C                                   # 0x411352C8 ldr x11,[x13,w11,uxtw #3]


STAGES = {'s7-nlognr': ('marker', 'nlognr')}

GROUP = Group(
    id=ID, name='nlognr', title='N-Log High ISO NR with ZR C2.00 log TDNR tables',
    source='native/arm_time/groups/nlognr.c',
    slot=SLOT,
    defines=(f'-DZ63_NL_ARRAY_HI={NT.LO >> 16:#x}', f'-DZ63_NL_ARRAY_LO={NT.LO & 0xFFFF:#x}'),
    records=(
        Code(address=R115_CALL, old=bl_word(R115_CALL, R115_STOCK), symbol='z63_nl_r115', link=True, cls='A', wrapper='C',
             needs_q=True, purpose='reason 115: the N-Log tone (2) reads as 0 for the H.265 and ProRes 422 tone keys'),
        Code(address=FRAME_CALL, old=bl_word(FRAME_CALL, FRAME_STOCK), symbol='z63_nl_frame', link=True, cls='A', wrapper='C',
             needs_q=True, stores=True,
             purpose='movie frame builder: for tone 2 while LIVE, frame +0x5C0/+0x5BC get the NR level as for tone < 2 (the record is the BL, not the compare)'),
        Code(address=TAIL, old=b_word(TAIL, INTERP), symbol='z63_nl_tdnr', link=False, cls='A', wrapper='C', needs_q=True,
             purpose='TDNR selector tail: N-Log (P+0x118 == 0) runs the interpolator clone with the log tables'),
        Code(address=FIXED_Q25[0], old=bl_word(*FIXED_Q25[:2]), symbol='z63_nl_q25', link=True, cls='A', wrapper='C', needs_q=True,
             stores=True, purpose='main NR generator (qword 25): Log tone, fixed header: the NR-off table at every level, as ZR C2.00'),
    ) + tuple(Code(address=at, old=bl_word(at, gen), symbol=sym, link=True, cls='A', wrapper='C', needs_q=True, stores=True,
                   purpose=f'movie NR generator of header qword {q}: Log tone, extended header: its two rows from the ZR C2.00 row pool')
              for at, gen, sym, _, q in GENERATORS),
    clones=(Clone('tdnr', INTERP, INTERP_END, CLONE_AT, patches=(Patch(ROW_PATCH, 'z63_nl_row', True),)),),
    derived=(Derived(ASSET[0], ASSET[1], 'z63patch.nlog_tdnr:build',
                     'N-Log TDNR pointer array and the Low and fixed log tables (ZR C2.00 constants over the user level-0 table)'),
             Derived(NR_ASSET[0], NR_ASSET[1], 'z63patch.nlog_nr_tables:build',
                     'ZR C2.00 N-Log NR: pool addresses, recipe map, row indexes, q4 row pool'),
             Derived(NR_POOLS[0], NR_POOLS[1], 'z63patch.nlog_nr_tables:build_b',
                     'ZR C2.00 N-Log NR: q17, q21 and q29 row pools (families 0-9, levels 3/2/1)'),),
    stock_calls={'stock_r115': R115_STOCK, 'stock_tdnr': INTERP, 'stock_frame': FRAME_STOCK, 'stock_level': LEVEL_STOCK,
                 FIXED_Q25[2]: FIXED_Q25[1], **{st: gen for _, gen, _, st, _ in GENERATORS}},
    replay_tests=('tests/test_arm_time_s7_nlognr.py',),
    movie_publish=True)          # never reads the published settings word
