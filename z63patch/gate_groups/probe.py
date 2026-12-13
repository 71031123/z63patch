# SPDX-License-Identifier: AGPL-3.0-only
# SPDX-FileCopyrightText: 2026 RdWing / AnyZcam S45
"""G15 v2, native diagnostic probe (C2.01: 60 VERIFIED targets only; 84 UNKNOWN omitted)."""
from . import Group, Shared, Asset

ID = 15
SLOT = (0x401EE000, 0x401F0000)
ASSET = (0x401F0100, 0x401F1000)
STATE = (0x918, 8)

FS_OPEN = 0x402E3674
FS_READ = 0x402E3774
FS_WRITE = 0x402E37E0
FS_SEEK = 0x402E384C
FS_CLOSE = 0x402E36D4
DEBUG_WRITEFILE = 0x40C06084

STAGES = {'s7-probe': ('marker', 'probe')}

GROUP = Group(
    id=ID,
    name='probe',
    title='Native diagnostic probe v2 (C2.01: 60 VERIFIED targets + Z63PROBE.CFG)',
    source='native/arm_time/groups/probe.c',
    slot=SLOT,
    defines=('-Oz', '-mno-outline'),
    records=(),
    shared=(
        Shared(site='nraw_copy'),
        Shared(site='prores_copy'),
        Shared(site='lv_display'),
    ),
    assets=(Asset(ASSET[0], ASSET[1], 'G15 v2 C2.01 60-target probe table, names, and format strings'),),
    stock_calls={
        'stock_fs_open': FS_OPEN,
        'stock_fs_read': FS_READ,
        'stock_fs_write': FS_WRITE,
        'stock_fs_seek': FS_SEEK,
        'stock_fs_close': FS_CLOSE,
        'stock_debug_writefile': DEBUG_WRITEFILE,
    },
    state=STATE,
    restore=True,
    hook_stores=True,
    movie_publish=True,
)
