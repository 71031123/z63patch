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
"""G14, full Simplified Chinese vector font (HIF) external loader.

Replaces the single stock BL call site to font_ptr_lookup (0x4033788C -> bl 0x40339DBC in
FUN_40337570, the UI widget font rendering context builder). When armed (LIVE) and font_id == 2
(Simplified Chinese), attempts once (guarded by a CAS state word in G14's 8-byte feature state)
to load ZH_FULL.HIF (hif\\x01, 64 B..6 MiB) from CFe (A:) or SD (B:) via native FILESRV wrappers
and heap allocator FUN_40D32CF0. On success, installs a 24-entry shadow pointer/size table with
slot 2 pointing to the loaded HIF buffer and switches 0xA0305B960 / 0xA0305B958 with
dsb sy ordering. If the card is absent or file is missing/corrupt, degrades cleanly to stock
801-hanzi font with zero repeated card I/O and zero heap leak. On disarm, z63r_g14 restores
0xA0305B960 / 0xA0305B958 back to the stock ROM tables under Q.
"""
from . import Group, Code, bl_word, TARGET

ID = 14
SLOT = (0x401EE000, 0x401EF000)
STATE = (0x910, 8)

if TARGET == 'c200':
    LOOKUP_CALL = 0x4033788C      # single caller in FUN_40337570: bl 0x40339DBC
    LOOKUP_FN = 0x40339DBC        # font_ptr_lookup(font_id)
    FS_OPEN = 0x402E3674
    FS_READ = 0x402E3774
    FS_SEEK = 0x402E384C
    FS_CLOSE = 0x402E36D4
    FW_ALLOC = 0x40D32CF0
    FW_FREE = 0x40D32D30
    FW_MEMCPY = 0x4163A940
else:
    LOOKUP_CALL = 0x4033788C
    LOOKUP_FN = 0x40339DBC
    FS_OPEN = 0x402E3674
    FS_READ = 0x402E3774
    FS_SEEK = 0x402E384C
    FS_CLOSE = 0x402E36D4
    FW_ALLOC = 0x40D32CF0
    FW_FREE = 0x40D32D30
    FW_MEMCPY = 0x4163B5C0

STAGES = {'s7-zhfont': ('marker', 'zhfont')}

GROUP = Group(
    id=ID,
    name='zhfont',
    title='Full Simplified Chinese vector font (HIF) external loader',
    source='native/arm_time/groups/zhfont.c',
    slot=SLOT,
    records=(
        Code(
            address=LOOKUP_CALL,
            old=bl_word(LOOKUP_CALL, LOOKUP_FN),
            symbol='z63_g14_font_lookup',
            link=True,
            cls='A',
            wrapper='C',
            needs_q=True,
            stores=True,
            purpose='FUN_40337570: bl font_ptr_lookup -> load external ZH_FULL.HIF once when LIVE',
        ),
    ),
    stock_calls={
        'stock_font_lookup': LOOKUP_FN,
        'stock_fs_open': FS_OPEN,
        'stock_fs_read': FS_READ,
        'stock_fs_seek': FS_SEEK,
        'stock_fs_close': FS_CLOSE,
        'stock_alloc': FW_ALLOC,
        'stock_free': FW_FREE,
        'stock_memcpy': FW_MEMCPY,
    },
    state=STATE,
    restore=True,
    movie_publish=True,
)
