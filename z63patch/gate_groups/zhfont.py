# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 RdWing / AnyZcam S45
"""G14, full Simplified Chinese vector font (HIF) external loader (C2.01 verified)."""
from . import Group, Code, bl_word

ID = 14
SLOT = (0x401CA000, 0x401CB000)
STATE = (0x910, 8)

# All C2.01 addresses byte-verified against stock_c201_main.raw (sha256 236bbd87...)
LOOKUP_CALL = 0x4033788C      # FUN_40337570: bl 0x40339DBC (0x9400094C)
LOOKUP_FN = 0x40339DBC        # font_ptr_lookup(font_id) -> loads 0xA0305F958
FS_OPEN = 0x402E3674
FS_READ = 0x402E3774
FS_SEEK = 0x402E384C
FS_CLOSE = 0x402E36D4
FW_ALLOC = 0x40D32D00         # C2.01 +0x10 vs C2.00 0x40D32CF0 (byte-verified)
FW_FREE = 0x40D32D40          # C2.01 +0x10 vs C2.00 0x40D32D30 (byte-verified)
FW_MEMCPY = 0x4163B5C0        # C2.01 +0xC80 vs C2.00 0x4163A940 (byte-verified)

STAGES = {'s7-zhfont': ('marker', 'zhfont')}

GROUP = Group(
    id=ID,
    name='zhfont',
    title='Full Simplified Chinese vector font (HIF) external loader (C2.01)',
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
