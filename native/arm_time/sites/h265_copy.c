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
/* Shared site "h265_copy": the tail branch 0x402FBFCC (b memcpy, x8 = row index) of the H.265
 * parameter-row selector FUN_402FBE64. Declared by z63patch/gate_groups/sites/h265_copy.py;
 * included into the gate core through the generated gate_sites.inc when a group contributes.
 * Entry captures x8 into x3 before any C code runs, then does gate_page() first (acquire load of P),
 * stock memcpy once, then G5 (quality tier) and G10 (open gate 3:2 dims + bitrate scale). */
#include "h265_copy.h"
#ifdef Z63_TARGET_C200
__asm__("Z63_STOCK stock_h265_copy,0xa940,0x4163\n");
#else
__asm__("Z63_STOCK stock_h265_copy,0xb5c0,0x4163\n");
#endif
u64 stock_h265_copy(u64 a0,u64 a1,u64 a2);
#define Z63_X_DECLARE_COPY(g,hook) void hook(u64 page,u32 phase,void *out,const void *input,u64 bytes,u64 index);
Z63_SITE_H265_COPY_COPY(Z63_X_DECLARE_COPY)
__asm__(
".text\n"
".p2align 2\n"
".global z63_site_h265_copy\n"
".type z63_site_h265_copy,%function\n"
"z63_site_h265_copy:\n"
"  mov x3,x8\n"
"  b z63_site_h265_copy_c\n"
".size z63_site_h265_copy,.-z63_site_h265_copy\n"
);
__attribute__((used,noinline)) u64 z63_site_h265_copy_c(u64 out,u64 input,u64 bytes,u64 index) {
    u64 p=gate_page();
    #define Z63_X_PHASE_COPY(g,hook) u32 ph_##hook=site_phase(p,g);
    Z63_SITE_H265_COPY_COPY(Z63_X_PHASE_COPY)
    u64 r=stock_h265_copy(out,input,bytes);
#define Z63_X_AFTER(g,hook) if(site_same(p,g,ph_##hook))hook(p,ph_##hook,(void *)out,(const void *)input,bytes,index);
    if(p) {Z63_SITE_H265_COPY_COPY(Z63_X_AFTER)}
    __asm__ volatile("":::"memory");
    return r;
}
#undef Z63_X_DECLARE_COPY
#undef Z63_X_PHASE_COPY
#undef Z63_X_AFTER
