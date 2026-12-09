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
"""Shared site "prores_copy": the four BL call sites of the ProRes rate-row copy 0x40D223B4(request, row). Hook signatures and order are fixed here and in
native/arm_time/sites/prores_copy.h; any subset of the contributors works."""
from .. import Site, TARGET

_CALLEE = 0x40d223a4 if TARGET == 'c200' else 0x40d223b4
_ADDRS = (0x40d20dc8, 0x40d22168, 0x40d22824, 0x40d253a0) if TARGET == 'c200' else (0x40d20dd8, 0x40d22178, 0x40d22834, 0x40d253b0)

SITE = Site(
    name='prores_copy', kind='code32', address=0x0, old=0x0,
    adapter='z63_site_prores_copy', source='native/arm_time/sites/prores_copy.c',
    cls='A', wrapper='C', set='', rank=0, needs_q=True,
    stock_calls={'stock_prores_copy': _CALLEE},
    order=(('copy', 4), ('copy', 10), ('copy', 15)) if TARGET == 'c200' else (('copy', 4), ('copy', 10)),
    addresses=_ADDRS, callee=_CALLEE,
    purpose='ProRes rate-row copy call sites -> bl z63_site_prores_copy (stock copy once, then G4, G10, G15)')
