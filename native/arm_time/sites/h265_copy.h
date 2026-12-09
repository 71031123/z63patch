// SPDX-License-Identifier: AGPL-3.0-only
// SPDX-FileCopyrightText: 2026 RdWing
/**
 * z63patch - Nikon Z6III Modifications
 * AGPLv3 Open Source. Use is subject to license terms.
 * DO NOT ALTER OR REMOVE COPYRIGHT NOTICES OR THIS FILE HEADER.
 *
 * @package z63patch
 * @license AGPLv3 License (https://opensource.org/licenses/AGPL-3.0)
 *
 *   Copyright (C) 2026 RdWing
 *
 */
/* Shared site "h265_copy" (z63patch/gate_groups/sites/h265_copy.py): the hook signatures, defined
 * once. A contributor includes this header and defines its hook with exactly this prototype; the
 * core adapter (h265_copy.c) includes it too.
 *
 * Role "copy", order G5, G10: after the stock 36-byte H.265 table memcpy at 0x402FBFCC, each
 * contributor whose phase is unchanged runs on the fresh copy of the 36-byte row (`out`, `input`,
 * `bytes`, `index` captured from x8). G5 applies the quality tier first; G10 applies 3:2 Open Gate
 * dimensions and scales the bitrate second. */
#ifndef Z63_SITE_H265_COPY_H
#define Z63_SITE_H265_COPY_H
#include <stdint.h>
void z63h_h265_copy_g5(uint64_t page,uint32_t phase,void *out,const void *input,uint64_t bytes,uint64_t index);   /* role copy */
void z63h_h265_copy_g10(uint64_t page,uint32_t phase,void *out,const void *input,uint64_t bytes,uint64_t index);  /* role copy */
void z63h_h265_copy_g15(uint64_t page,uint32_t phase,void *out,const void *input,uint64_t bytes,uint64_t index);  /* role copy */
#endif
