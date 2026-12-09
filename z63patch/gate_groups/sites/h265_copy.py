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
"""Shared site "h265_copy": the tail branch 0x402FBFCC (b memcpy, x8 = row index) of the H.265
parameter-row selector FUN_402FBE64. Hook signatures and order are fixed here and in
native/arm_time/sites/h265_copy.h; any subset of the contributors works."""
from .. import Site, b_word, TARGET

_ADDR = 0x402FBFCC
_MEMCPY = 0x4163A940 if TARGET == 'c200' else 0x4163B5C0

if TARGET == 'c200':
    SITE = Site(
        name='h265_copy', kind='code32', address=_ADDR, old=b_word(_ADDR, _MEMCPY),
        adapter='z63_site_h265_copy', source='native/arm_time/sites/h265_copy.c',
        cls='A', wrapper='C', set='selector', rank=1, needs_q=True,
        stock_calls={'stock_h265_copy': _MEMCPY},
        order=(('copy', 5), ('copy', 10), ('copy', 15)),
        link=False,
        purpose='H.265 selector tail: b memcpy -> b z63_site_h265_copy (stock copy once, then G5 quality tier, G10 3:2 Open Gate, G15 probe trace)')
