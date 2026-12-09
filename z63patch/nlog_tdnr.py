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
"""N-Log TDNR tables in the style of ZR C2.00 (prototype), derived from the user's MAIN.

The Z6III TDNR interpolator 0x4113524C picks one of four 19-row tables (30 u16 per row, stride
0x3C) through the pointer array 0x4427ABE8, indexed by the NR level 0..3. ZR C2.00 gave N-Log its
own array: index 0 the ordinary level-0 table, index 1 a "Low" log table, indexes 2 and 3 one
fixed log table. Both log tables equal the level-0 table with a few columns changed (MultiY 10,
MultiU/V 12, chroma feedback 0, luma feedback 6 or 2, old weight 16). Only those constants are
kept here; the tables themselves are made from the user's own image at build time.

Layout at LO (32 + 2 * 1140 bytes): the four-pointer array, then the Low table, then the fixed
table. Pure function of the stock C2.01 MAIN."""
import hashlib
import struct
from .image import TARGET

LO = 0x401C4000                  # G12's asset range
STOCK_ARRAY = 0x4427A478 if TARGET == 'c200' else 0x4427ABE8
STOCK_ARRAY_SHA256 = ('5b676045da3b520a6baa8a2d1827700621865504946b2a0c01caf206143db924'
                      if TARGET == 'c200' else
                      'c93bb30e74695b475c824e94b212d291720d5c589a460424241d0292af5d895d')
BASE = 0x40160000
DATA_OFFSET, DATA_VA = (0x5099000 if TARGET == 'c200' else 0x5095000), 0xA02808000
ROWS, COLS = 19, 30
TABLE = ROWS * COLS * 2          # 1140

# Column overrides of ZR C2.00's log tables against the level-0 table.
COMMON = {**{c: 10 for c in range(4, 9)}, **{c: 12 for c in range(9, 19)}, 24: 0, 25: 0, 27: 16}
FEEDBACK_Y = 26
LOW_FEEDBACK_Y, FIXED_FEEDBACK_Y = 2, 6


def _table(stock, va):
    o = DATA_OFFSET + (va - DATA_VA)
    return [list(struct.unpack_from(f'<{COLS}H', stock, o + r * COLS * 2)) for r in range(ROWS)]


def log_table(level0, feedback_y):
    out = []
    for row in level0:
        row = list(row)
        for c, v in COMMON.items():
            row[c] = v
        row[FEEDBACK_Y] = feedback_y
        out.append(row)
    return out


def _pack(rows):
    return b''.join(struct.pack(f'<{COLS}H', *r) for r in rows)


def stock_pointers(stock):
    """The four table pointers of the stock array, checked against the C2.01 digest."""
    raw = stock[STOCK_ARRAY - BASE:STOCK_ARRAY - BASE + 32]
    if hashlib.sha256(raw).hexdigest() != STOCK_ARRAY_SHA256:
        raise ValueError(f'TDNR pointer array {STOCK_ARRAY:#x} is not the C2.01 one')
    return struct.unpack('<4Q', raw)


def tables(stock):
    """(level0, low, fixed) as lists of rows."""
    level0 = _table(stock, stock_pointers(stock)[0])
    return level0, log_table(level0, LOW_FEEDBACK_Y), log_table(level0, FIXED_FEEDBACK_Y)


def build(stock):
    level0, low, fixed = tables(stock)
    low_at, fixed_at = LO + 0x20, LO + 0x20 + TABLE
    return struct.pack('<4Q', stock_pointers(stock)[0], low_at, fixed_at, fixed_at) + _pack(low) + _pack(fixed)
