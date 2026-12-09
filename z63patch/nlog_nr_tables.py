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
"""ZR C2.00's N-Log high ISO NR tables for G12.

The movie NR preparer 0x4112A8D0 copies one 264-byte table header to W+0x1A8 and, by the NR level
P+0xA0, moves one table pointer per group into the W slots its generators read. With the extended
header (W+0x1A0 == 2) the header is 0xA02AFA4F8 + 264 * family. ZR C2.00 gave N-Log its own
extended headers; for families 0-9 and the generators of qwords 4, 17, 21 and 29, each of its
three level tables (header qwords b, b+1, b+2: levels 3, 2, 1) equals the Z6III table of header
qword b of the same family with some columns replaced. The fourth (qword b+3) is unchanged.

Each generator reads only two rows of its table: table + W[0x2B4] * stride and table +
W[0x2B5] * stride (both capped at 18). So the build writes, per group, a pool of the distinct
rows of ZR's tables (made from the user's own Z6III tables plus ZR's columns) and, per recipe,
the pool index of each of its 19 rows. For the call G12 points the slot at pool + min * stride
and the two row bytes at the two offsets from min, then restores the three. Adjacent rows of ZR's
tables are at most 15 pool rows apart; the build refuses more than 18, the largest offset the
generator BL accepts (nlognr.c makes the stock call otherwise). No copy, no decoding, no loop
(the gate verifier allows none).

Only the replaced columns are kept in the repository, derived from ZR C2.00 (published with the
patcher): POOL (53 values), VECTORS (111 columns that vary by row, 19 pool indexes each),
COLUMN_SETS (13 sets of replaced columns), RECIPES (set, one code per column: below 128 a pool
index for a column with one value, from 128 a vector) and MAP (the recipe of each group, family,
level, an index into RECIPES).

Assets: A at LO (upper half of the former core reserve) holds the header, the per-group
recipe map, the row indexes and the q4 pool; B at LO_B (G2's unused second asset range) the
q17, q21 and q29 pools. Pure functions of the stock C2.01 MAIN (checked against its headers)."""
import hashlib
import struct
from .image import TARGET

LO, HI = 0x401AB000, 0x401AC000          # asset A: upper half of the former reserve
LO_B, HI_B = 0x401B0000, 0x401B4000      # asset B: G2's unused second asset range
MAGIC = 0x4E33365A                       # 'Z63N'
BASE = 0x40160000
DATA_OFFSET, DATA_VA = (0x5099000 if TARGET == 'c200' else 0x5095000), 0xA02808000
EXT_HEADERS = 0xA02AF5868 if TARGET == 'c200' else 0xA02AFA4F8                # Z6III extended NR headers, 264 bytes each
EXT_HEADERS_SHA256 = ('a1e22d5770a9c9b724852d449ad0574bb047e8f42a9ffcee22040bda14dfd2f6'
                      if TARGET == 'c200' else
                      '755932110cbd68cd582e0c8038ad2e8ec81775652261a9c4c5fe9910e8f237f1')   # families 0-9
BASE_TABLES_SHA256 = 'e22d25eb75c2b1f109770ec7e5fe311cd83365e1f677aa4756938928dcda682c'   # qword b of each, family-major
GROUPS = ((4, 0x130, 8), (17, 0x6AE, 45), (21, 0x6AE, 45), (29, 0xA18, 68))   # header qword, table bytes, columns
FAMILIES, LEVELS, ROWS = 10, 3, 19

POOL = (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 20, 21, 22, 23, 24, 25, 26, 28, 29, 30, 31, 35, 36, 40, 45, 50, 54, 56, 60, 70, 75, 80, 85, 90, 100, 110, 120, 130, 150, 200, 250, 300, 800, 900)
VECTORS = ('00000000000000000101010101010101010101',
           '00000000000000010101010101010101010101',
           '00000000000000252525252525252525252525',
           '00000000000000282828282828282828282828',
           '000000000000002f2f2f2f2f2f2f2f2f2f2f2f',
           '00000000000000313131313131313131313131',
           '00000000000000333333333333333333333333',
           '00000000000000343434343434343434343434',
           '00000000010101020202020202020202020202',
           '00000000020202040404040404040404040404',
           '00000000030303050505050505050505050505',
           '000000000808080a0a0a0a0a0a0a0a0a0a0a0a',
           '000000000c0c0c121212121212121212121212',
           '00000000131313202020202020202020202020',
           '0101010102020202040406080a0b0c0e101010',
           '01010101020202030303030303030303030303',
           '01010101020202030404070a0b0c0d0f0f0f0f',
           '01010101020202040404040404040404040404',
           '01010101020202050606090b0d0e0f0f0f0f0f',
           '01010101020203040606090b0b0b0c0f0f0f0f',
           '01010101030303050505050505050505050505',
           '020202020202020306060909090c0d0f0f0f0f',
           '02020202020202040404040404040404040404',
           '020202020303030308080c101315171a1d1d1d',
           '02020202030303040404040404040404040404',
           '02020202030303050505050505050505050505',
           '02020202030303060606060606060606060606',
           '020202020404040609090e131517191d1d1d1d',
           '020202020404040609090f131517191d1d1d1d',
           '02020202040506080c0c12151515181d1d1d1d',
           '03030303030303030303040506060606060606',
           '03030303030303030304050505050505050505',
           '03030303030404040404040405050505050505',
           '03030303040404040404040404040404040404',
           '03030303040404080808080808080808080808',
           '030303030404040a0c0c1215191a1d1d1d1d1d',
           '03030303050505050a0c12171c1d1d1d1d1d1d',
           '03030303050606080d0d121318181818181818',
           '03030303060606090e0e141c1d1d1d1d1d1d1d',
           '03030303060606090e0e161c1d1d1d1d1d1d1d',
           '030303030607080a0e10171b1b1b1d1d1d1d1d',
           '04040404040404040404040405050505050505',
           '04040404040404040404050607080808080808',
           '04040404040404070f0f0f1313131313131313',
           '040404040404040f1313181c1c1c1c1c1c1c1c',
           '040404040505050a0a0a0a0a0a0a0a0a0a0a0a',
           '04040404050506060606060606060606060606',
           '04040404060606080808080808080808080808',
           '040404040606060a0a0a0a0a0a0a0a0a0a0a0a',
           '040404040606060c0e10171b1d1d1d1d1d1d1d',
           '040404040707070a0f0f13181d1d1d1d1d1d1d',
           '040404040707070a101016181d1d1d1d1d1d1d',
           '040404040a0a0a0d0d0d0d0d0d0d0d0d0d0d0d',
           '05050505050505070c0c12121217191d1d1d1d',
           '050505050808080a0a0a0a0a0a0a0a0a0a0a0a',
           '050505050808080d0d0d0d0d0d0d0d0d0d0d0d',
           '050505050c0c0c101010101010101010101010',
           '060606060606060606080a0c0c0c0c0c0c0c0c',
           '060606060808080a0a0a0a0a0a0a0a0a0a0a0a',
           '060606060c0c0c101010101010101010101010',
           '070707070707070910101616161d1d1d1d1d1d',
           '080808080a0a0c0c0c0c0c0c0c0c0c0c0c0c0c',
           '080808080c0c0c131313131313131313131313',
           '090909090909090909090c0c0c0c0c0c0c0c0c',
           '0909090909090a0c1012121212121212121212',
           '0a0a0a0a0a0a0a131313131818181818181818',
           '0a0a0a0a0a0a0a131818181e1e202020202020',
           '0a0a0a0a0c0c0f0f0f0f0f0f0f0f0f0f0f0f0f',
           '0a0a0a0a1010101c1c1c1c1c1c1c1c1c1c1c1c',
           '0c0c0c0c0f0f0f171717171717171717171717',
           '0c0c0c0c131313202020202020202020202020',
           '0f0f0f0f0f0f0f0f1212121212121212121212',
           '0f0f0f0f0f0f0f1322222b2f2f2f2f2f2f2f2f',
           '0f0f0f0f0f0f0f222222222222222222222222',
           '0f0f0f0f131313181c1c1e2025252525252525',
           '0f0f0f0f1313131c1c1c202828282828282828',
           '0f0f0f0f1313131c1e1e212828282828282828',
           '101010101c1c1c272727272727272727272727',
           '11111111111113131318181818181818181818',
           '12121212121213131313131313131313131313',
           '13131313131313131818181c1c1c1c1c1c1c1c',
           '13131313131313131c1c1c2b2b2b2b2b2b2b2b',
           '13131313131313181818181818181818181818',
           '13131313131313181a1a1a1a1a1a1a1a1a1a1a',
           '131313131313131c1c1c1c1c1c1c1c1c1c1c1c',
           '131313131313131c2020202121212121212121',
           '131313131818181e1e1e1e1e25252525252525',
           '131313131c1c1c202525252525252525252525',
           '131313131c1c1c252525252525252525252525',
           '1c1c1c1c1c1c1c1e2525282b2d2f2f2f2f2f2f',
           '1c1c1c1c1c1c1c202222222222222222222222',
           '1c1c1c1c1e1e1e222d2d303232323232323232',
           '1c1c1c1c1e1e1e2528282b2b2b2f2f2f2f2f2f',
           '1c1c1c1c202020202020202020202020202020',
           '1c1c1c1c2020202526262b3030303030303030',
           '1c1c1c1c202020252b2b2d3030303030303030',
           '1f1f1f1f222222282828282828282828282828',
           '1f1f1f1f2525252b2b2b2b2b2b2b2b2b2b2b2b',
           '1f1f1f1f2525252d2d2d2d2d2d2d2d2d2d2d2d',
           '20202020202020212121212121212121212121',
           '20202020202020222222222222222222222222',
           '20202020202020252525252525252525252525',
           '20202020222222282828282828282828282828',
           '202020202525252b2b2b2d2f30313131313131',
           '202020202525252b2d2d303131313131313131',
           '22222222222222252525252525252525252525',
           '22222222252525282828282828282828282828',
           '23232323242424262626262626262626262626',
           '252525252828282b2b2b2b2b2b2b2b2b2b2b2b',
           '282828282828282b2b2b2b2b2b2b2b2b2b2b2b',
           '2b2b2b2b2b2b2b2d2d2d2d2d2d2d2d2d2d2d2d')
COLUMN_SETS = ((0, (0, 1, 3)),
               (0, (0, 1, 3, 4)),
               (0, (0, 1, 2, 3, 4)),
               (1, (0, 1, 2, 3, 4, 5, 11, 12, 13, 14, 20, 21, 22, 44)),
               (1, (0, 1, 3, 4, 5, 11, 12, 13, 14, 20, 21, 22, 43, 44)),
               (1, (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14, 15, 16, 17, 18, 20, 21, 22, 43, 44)),
               (1, (0, 1, 2, 3, 4, 5, 12, 13, 14, 20, 21, 22, 44)),
               (2, (0, 1, 2, 3, 4, 5, 11, 12, 13, 14, 20, 21, 22, 43, 44)),
               (2, (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14, 15, 16, 17, 18, 20, 21, 22, 43, 44)),
               (3, (1, 2, 3, 4, 5, 9, 15, 22, 29, 30, 32, 34, 35, 56, 58, 60)),
               (3, (1, 2, 3, 4, 5, 9, 15, 22, 29, 30, 32, 34, 35, 39, 40, 56, 58, 60)),
               (3, (1, 2, 3, 4, 5, 9, 15, 22, 29, 30, 32, 34, 35, 39, 40, 56, 57, 58, 59, 60)),
               (3, (1, 2, 3, 4, 5, 9, 15, 22, 29, 30, 31, 32, 34, 35, 56, 58, 60)))
RECIPES = ((0, '12070f'),
           (0, '12050f'),
           (0, '12a00f'),
           (1, '1e081810'),
           (1, '1e061810'),
           (1, '1eae1810'),
           (2, 'c5a2a1be09'),
           (2, 'c59aa1be09'),
           (2, 'c58fa1be09'),
           (0, '12a90f'),
           (0, 'c9a4c2'),
           (0, 'c997c2'),
           (0, 'c98ec2'),
           (2, '1706041309'),
           (2, '1304041009'),
           (0, '220313'),
           (2, '0c02030809'),
           (3, '222b0b2e13200c2c161e0d181818'),
           (3, '222b0b2e13200c2c161e0a181818'),
           (3, '222b0b2e13200c2c161e05cece18'),
           (4, '202b2b13280f2913250513130a13'),
           (4, '202b2b13280f291325040f0f0a13'),
           (4, '202b2b13280f29132502c3c30a13'),
           (5, '8de68bec8cec04040404bae6bed80804040494bbbb0ad4'),
           (5, '8de68bec8cec04040404bae6bed80804040491bbbb0ad4'),
           (5, '8de68bec8cec04040404bae6bed80804040488b4b40ad4'),
           (3, '222b0b2e13200c2c161e05cfcf18'),
           (6, 'dad6c1dc13cbdbd0c8a8b3b3d4'),
           (6, 'dad6c1dc13cbdbd0c89db3b3d4'),
           (6, 'dad6c1dc13cbdbd0c893a5a5d4'),
           (5, '20280a2b122b040404040a281325080404040410100a1c'),
           (5, '1c2508281028040404040925102008040404030c0c0a13'),
           (3, '201e1325131c0f221313080a0a1c'),
           (5, '0020002500250404040406200813080404040106060a13'),
           (7, '222e0f2f1e2b082f16260718180f16'),
           (7, '222e0f2f1e2b082f16260518180f16'),
           (7, '222e0f2f1e2b082f16269fcece0f16'),
           (7, '202b042b132b042b13220d10100f13'),
           (7, '202b042b132b042b13220a0c0c0f13'),
           (7, '202b042b132b042b132205bdbd0f13'),
           (8, 'c6e2b6e2c4e004020404b6e1becd040204048ab8b80fd2'),
           (8, 'c6e2b6e2c4e004020404b6e1becd0402040489b8b80fd2'),
           (8, 'c6e2b6e2c4e004020404b6e1becd0402040488b4b40fd2'),
           (7, '222e0f2f1e2b082f162603cfcf0f16'),
           (7, 'd7ddabdfd5d1acdecaccb1b2b2c7d3'),
           (7, 'd7ddabdfd5d1acdecacca3b2b2c7d3'),
           (7, 'd7ddabdfd5d1acdecacc92a5a5c7d3'),
           (8, '202d0a2d1c28040204040a2b1327040204040410100f18'),
           (8, '1c2808281325040204040928102104020404030c0c0f13'),
           (7, '202007251c130f25181c0a0a0a0f18'),
           (8, '102006200c200402040406200a13040204040106060f13'),
           (9, '00343128252b2b04212a04222c2d2d16'),
           (9, '00343128252b2b03212a03222c2d2d12'),
           (9, '00343128252b2b02212a02222c2d2dc0'),
           (10, '01332f282525250820280a202b282f2b2b10'),
           (10, '01332f2825252506202808202b282f2b2b0c'),
           (10, '01332f282525259e2028aa202b282f2b2bb9'),
           (11, '8186848382e9ebb7e328ad202b282dea04ea04b6'),
           (11, '8186848382e9ebb0e328a2202b282dea04ea04af'),
           (11, '8186848382e9eb99e32896202b282dea04ea0498'),
           (9, '00343128252b2b02212a02222c2d2dbf'),
           (9, '8087858382e7e8a7e4eda6e5eed9d9bc'),
           (9, '8087858382e7e89ce4ed9be5eed9d9b5'),
           (9, '8087858382e7e890e4ed90e5eed9d995'),
           (11, '01332f282525260a212808202b282d2804280408'),
           (11, '0000000000232505202804202b282d2604260406'),
           (12, '00343128252b2b06222b0106252d1e1e07'),
           (11, '0000000000222304202802202b282d2204220404'))
MAP = (0, 1, 2, 3, 4, 5, 6, 7, 8, 0, 1, 9, 10, 11, 12, 13, 13, 13, 14, 14, 14, 15, 15, 15, 16, 16, 16, 16, 16, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 17, 18, 26, 27, 28, 29, 30, 30, 30, 31, 31, 31, 32, 32, 32, 33, 33, 33, 33, 33, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 34, 35, 43, 44, 45, 46, 47, 47, 47, 48, 48, 48, 49, 49, 49, 50, 50, 50, 50, 50, 50, 51, 52, 53, 54, 55, 56, 57, 58, 59, 51, 52, 60, 61, 62, 63, 64, 64, 64, 65, 65, 65, 66, 66, 66, 67, 67, 67, 67, 67, 67)


def _ram(stock, va, n):
    o = DATA_OFFSET + (va - DATA_VA)
    return bytes(stock[o:o + n])


def headers(stock):
    raw = _ram(stock, EXT_HEADERS, 264 * FAMILIES)
    if hashlib.sha256(raw).hexdigest() != EXT_HEADERS_SHA256:
        raise ValueError(f'extended NR headers {EXT_HEADERS:#x} are not the C2.01 ones')
    return [struct.unpack_from('<33Q', raw, 264 * f) for f in range(FAMILIES)]


def base_tables(stock):
    """{(group index, family): bytes} of the Z6III tables the overrides apply to."""
    h = headers(stock)
    out = {(gi, f): _ram(stock, h[f][b], sz) for f in range(FAMILIES) for gi, (b, sz, nc) in enumerate(GROUPS)}
    if hashlib.sha256(b''.join(out[(gi, f)] for f in range(FAMILIES) for gi in range(4))).hexdigest() != BASE_TABLES_SHA256:
        raise ValueError('extended NR base tables are not the C2.01 ones')
    return out


def _recipe_codes():
    """{(group index, family, level): (column set, codes)} from MAP and RECIPES."""
    out = {}
    for n, rid in enumerate(MAP):
        gi, rest = divmod(n, FAMILIES * LEVELS)
        f, k = divmod(rest, LEVELS)
        out[(gi, f, k)] = RECIPES[rid]
    return out


def zr_table(gi, f, k, base):
    """ZR C2.00's whole table for (group, family, level) from the Z6III table `base` (bytes)."""
    b, sz, nc = GROUPS[gi]
    s, codes = _recipe_codes()[(gi, f, k)]
    g, cols = COLUMN_SETS[s]
    if g != gi:
        raise ValueError(f'recipe of ({gi}, {f}, {k}) names column set {s} of group {g}')
    codes = bytes.fromhex(codes)
    rows = [list(struct.unpack_from(f'<{nc}h', base, r * nc * 2)) for r in range(ROWS)]
    for c, code in zip(cols, codes):
        for r in range(ROWS):
            rows[r][c] = POOL[code] if code < 128 else POOL[bytes.fromhex(VECTORS[code - 128])[r]]
    return b''.join(struct.pack(f'<{nc}h', *row) for row in rows)


def layout(stock):
    """Per group: (pool rows [bytes], {(family, level): recipe}, [19 row indexes per recipe])."""
    bases = base_tables(stock)
    out = []
    for gi, (b, sz, nc) in enumerate(GROUPS):
        st = nc * 2
        pool, recipes, rmap = [], [], {}
        for f in range(FAMILIES):
            for k in range(LEVELS):
                t = zr_table(gi, f, k, bases[(gi, f)])
                rows = [t[r * st:(r + 1) * st] for r in range(ROWS)]
                for row in rows:
                    if row not in pool:
                        pool.append(row)
                idx = tuple(pool.index(row) for row in rows)
                if idx not in recipes:
                    recipes.append(idx)
                rmap[(f, k)] = recipes.index(idx)
        if not all(abs(i[r] - i[r + 1]) <= ROWS - 1 for i in recipes for r in range(ROWS - 1)):
            raise ValueError(f'group {gi}: adjacent rows more than {ROWS - 1} pool rows apart')
        if not (len(recipes) <= RECIPES_PER_GROUP and len(pool) < 256):
            raise ValueError(f'group {gi}: {len(recipes)} recipes or {len(pool)} pool rows above the layout')
        out.append((pool, rmap, recipes))
    return out


RECIPES_PER_GROUP = 17
O_POOLS, O_MAP = 0x08, 0x28
O_IDX = O_MAP + 4 * FAMILIES * LEVELS                      # 0xA0
O_Q4 = (O_IDX + 4 * RECIPES_PER_GROUP * ROWS + 15) & ~15   # 0x5B0


def pools(stock):
    """[(address, bytes)] of the four row pools: q4 in A, q17/q21/q29 in B."""
    lay = layout(stock)
    out, at = [(LO + O_Q4, b''.join(lay[0][0]))], LO_B
    for gi in (1, 2, 3):
        data = b''.join(lay[gi][0])
        out.append((at, data))
        at += len(data)
    return out, lay


def build(stock):
    """Asset A: magic, the four pool addresses, MAP [4][10][3], IDX [4][17][19], the q4 pool."""
    (pl, lay) = pools(stock)
    out = struct.pack('<II4Q', MAGIC, 0, *(a for a, _ in pl))
    out += bytes(lay[gi][1][(f, k)] for gi in range(4) for f in range(FAMILIES) for k in range(LEVELS))
    for gi in range(4):
        rec = lay[gi][2] + [(0,) * ROWS] * (RECIPES_PER_GROUP - len(lay[gi][2]))
        out += b''.join(bytes(r) for r in rec)
    out += bytes(O_Q4 - len(out)) + pl[0][1]
    if len(out) > HI - LO:
        raise ValueError(f'asset A: {len(out)} bytes above {HI - LO}')
    return out


def build_b(stock):
    """Asset B: the q17, q21 and q29 pools, back to back."""
    pl, _ = pools(stock)
    out = b''.join(d for _, d in pl[1:])
    if not (LO_B + len(out) <= HI_B and pl[1][0] == LO_B):
        raise ValueError(f'asset B: {len(out)} bytes above {HI_B - LO_B} or not at {LO_B:#x}')
    return out
