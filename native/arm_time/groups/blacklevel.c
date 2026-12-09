/* SPDX-License-Identifier: AGPL-3.0-only
 * SPDX-FileCopyrightText: 2026 RdWing
 *
 * z63patch - Nikon Z6III Modifications
 * AGPLv3 Open Source. Use is subject to license terms.
 * DO NOT ALTER OR REMOVE COPYRIGHT NOTICES OR THIS FILE HEADER.
 *
 * @package z63patch
 * @license AGPLv3 License (https://opensource.org/licenses/AGPL-3.0)
 *
 *   Copyright (C) 2026 RdWing
 *
 * G13: black level flicker fix (emulator only, DO_NOT_FLASH; z63patch/gate_groups/blacklevel.py).
 *
 * One record: 0x4116D4A4 bl 0x4116D570, the sensor dispatcher's call of the packet sender
 * (x0 = packet bytes, x1 = u16 length list ending in 0; returns 0 when every packet went out).
 * The dispatcher's shared tail reaches it for many packet types; type 9 is the only one whose
 * length list is the block's +0x11F810, and its rows (16 B each) start at +0x11F6D0 for mode 6.
 *
 * The stock call runs first with the stock arguments. When it returned 0, the arguments are
 * type 9's rows of modes 8..16 and the group is LIVE, the sender runs once more with the packet
 * 81 28 30 01 and the length list [4, 0], both on this frame's stack (the sender's transport
 * copies the bytes into its own TX buffer before the transfer and keeps no pointer to them). The
 * stock result is returned in every case. No page, not selected, not LIVE, another type or mode:
 * the stock call only. No loop, no store outside the frame but the ACT count. */
#include <stdint.h>
#include "../gate_api.h"
typedef uint32_t u32;typedef uint64_t u64;
#ifdef Z63_BL_OPTIN
#include "../settings_bind.h"
#endif

#define BL 13u
#ifdef Z63_TARGET_C200
#define BLOCK_PTR  0xa04ce13a0ull
#else
#define BLOCK_PTR  0xa04ce57f0ull
#endif
#define T9_ROWS    0x11f6d0u
#define T9_LENS    0x11f810u
#define T9_STRIDE  16u
#define FIRST_ROW  2u          /* mode 8 */
#define LAST_ROW   10u         /* mode 16 */
#define PACKET     0x01302881u /* bytes 81 28 30 01 */

u32 stock_send(u64 bytes,u64 lens);

#ifndef Z63_BL_SEQ
u32 z63_bl_send(u64 bytes,u64 lens);
u32 z63_bl_send(u64 bytes,u64 lens) {
    u64 p=z63g_page();
    u32 r=stock_send(bytes,lens);
    if(!p||r)return r;
    u64 blk=z63g_ld64(BLOCK_PTR);
    if(lens!=blk+T9_LENS)return r;
    u64 d=bytes-(blk+T9_ROWS+FIRST_ROW*T9_STRIDE);
    if(d>(LAST_ROW-FIRST_ROW)*T9_STRIDE||(d&(T9_STRIDE-1u)))return r;
    u32 ph=z63g_act_enter(p,BL);
    if(!ph)return r;
    if(ph==Z63_LIVE) {
        volatile u32 frame[2];
        frame[0]=PACKET;
        frame[1]=4u;           /* u16 lengths 4, 0 */
        (void)stock_send((u64)(uintptr_t)&frame[0],(u64)(uintptr_t)&frame[1]);
    }
    z63g_act_leave(p,BL);
    return r;
}
#else
/* Variant (-DZ63_BL_SEQ, stage s7-blackseq): the ZR C2.00 sequence for register 0x2830, five
 * records, no state of its own.
 *
 * 1. Type 7 (gain program): the dispatcher's type 7 case ends in "b 0x4116D4DC" (0x4116D294), a
 *    tail call that never reaches the shared tail. That word becomes "b z63_bls_gain": the stock
 *    builder and sender first (same w0 and x1), then, when that returned 0 and the group is LIVE,
 *    81 28 30 08 once more through the stock sender. Every mode with a type 7 row, every caller.
 *    Type 0x1A reaches the builder by its own BL and gets nothing.
 * 2. Exposure update -> publisher (0x4116A0D4 "bl 0x41169AC0", w0 = 1, w1 = flags whose bit 2 says
 *    the request differs from the stored one). After the stock call returned 0: when the update
 *    took the ordinary branch (context byte +0x188 zero), the request is unchanged, the stepping
 *    word is not 2 (then item 3 sends this pass), the sensor mode is 8..16 and the periodic step
 *    conditions hold (skip byte bit 0 clear, context word +0x74 not 1), 81 28 30 01 once.
 * 3. Periodic pass (0x40F3F858 "bl 0x4116A4E0", returns 0): the stepping word is read before the
 *    stock call. When the stock call took it from 2 to 0 (the pass after the one that raised it
 *    to 2: a changed request, or a start command), the context byte +0x188 is zero and the mode
 *    is 8..16, 81 28 30 01 once.
 * 4. Mode start (0x41167BCC and 0x41168780 "bl 0x4116D0B8", w0 = 9, x1 = the context: the type 9 send of
 *    the mode-start sequences 0x4116773C and 0x411685C4; the mode-17 sequence 0x41168020 is not hooked).
 *    After the stock call returned 0, in modes 8..16 with the context byte +0x188 zero, 81 28 30 01
 *    once. These two words are reached only by BL from the mode-set function 0x41166CD4 and the
 *    command handler 0x41168E18; the capture sequence's type 9 (0x4116B2AC) is not hooked.
 * The stock result is returned on every path; no page, not selected, not LIVE: the stock calls
 * only. Loads outside the frame: the gate, the context, the stepping word and the skip byte (all
 * after z63g_page()); stores outside the frame: the ACT count only. The packet and its length
 * list [4, 0] live on this frame's stack (the transport copies the bytes before the transfer). */
#ifdef Z63_TARGET_C200
#define CTX        0xa02aff300ull   /* sensor context: C2.00 (-0x4C90) */
#define STEP       0xa04ce1368ull   /* stepping word: C2.00 (-0x4450) */
#define SKIP       0xa04ce1201ull   /* periodic pass skip byte: C2.00 (-0x4450) */
#else
#define CTX        0xa02b03f90ull   /* sensor context: +0 numeric mode, +0x74 word, +0x188 byte */
#define STEP       0xa04ce57b8ull   /* stepping word: 1 changed request, 2 next pass, 0 done */
#define SKIP       0xa04ce5651ull   /* periodic pass skip byte (bit 0) */
#endif
#define PKT08      0x08302881u      /* bytes 81 28 30 08 */
#define PKT01      0x01302881u      /* bytes 81 28 30 01 */
#define FIRST_MODE 8u
#define LAST_MODE  16u

u32 stock_gain(u32 type,u64 ctx);
u32 stock_publish(u32 sel,u32 flags);
u32 stock_pass(void);
u32 stock_dispatch(u32 type,u64 ctx);

static inline u32 bls_mode_ok(void) {
    return z63g_ld32(CTX)-FIRST_MODE<=LAST_MODE-FIRST_MODE&&!*(volatile const uint8_t *)(uintptr_t)(CTX+0x188u);
}

static __attribute__((noinline)) void bls_send(u64 p,u32 word) {
    u32 ph=z63g_act_enter(p,BL);
    if(!ph)return;
    if(ph==Z63_LIVE) {
        volatile u32 frame[2];
        frame[0]=word;
        frame[1]=4u;           /* u16 lengths 4, 0 */
        (void)stock_send((u64)(uintptr_t)&frame[0],(u64)(uintptr_t)&frame[1]);
    }
    z63g_act_leave(p,BL);
}

#ifdef Z63_BL_OPTIN
/* The stills opt-in of a settings word exactly as settings_record.c (z63_settings_optin, with this
 * group's switches) reads it, in registers only and without the shared reader's size: 1 for a v2/v3
 * record (marker with bit 15, CRC and check term as settings_bind.h, fields in range) whose marker
 * carries the opt-in (0x8000, 0xe000), else 0. The other fields need no range check: prores,
 * desqueeze, N-RAW and open gate fill their bits. A legacy record never has bit 15 of the payload. */
static inline u32 bls_optin_of(u32 word) {
    u32 payload=(word>>8)&0xffffu,m=payload&0xe000u,crc=0;
    if(!Z63_MARK_OK(m)||!Z63_MARK_OPTIN(m))return 0;
#pragma clang loop unroll(full)
    for(u32 i=0;i<2u;i++) {
        crc^=(payload>>(i*8u))&255u;
#pragma clang loop unroll(full)
        for(u32 b=0;b<8u;b++)crc=((crc<<1)^((crc&128u)?7u:0u))&255u;
    }
    if(!z63_og_term_ok(payload,crc^(word>>24)))return 0;
    u32 h=(payload>>2)&7u,l=(payload>>8)&3u;
#ifdef Z63_PRRAW
    return !(h==7u&&l>=2u);     /* the ProRes RAW re-coding (settings_record.c prraw_unpack) */
#else
    return h<5u&&l<3u;          /* z63_settings_valid: h265 < 5, log < 3 */
#endif
}
/* 81 28 30 01 when the published word is a record with the stills opt-in; nothing otherwise
 * (an empty, legacy or foreign word, a record without it, a publication that stayed busy). */
static __attribute__((noinline)) void bls_optin_send(u64 p) {
    u32 ph=z63g_act_enter(p,BL);
    if(!ph)return;
    if(ph==Z63_LIVE) {
        u64 e=z63g_effective(p);
        if(e&&bls_optin_of((u32)e)) {
            volatile u32 frame[2];
            frame[0]=PKT01;
            frame[1]=4u;
            (void)stock_send((u64)(uintptr_t)&frame[0],(u64)(uintptr_t)&frame[1]);
        }
    }
    z63g_act_leave(p,BL);
}
#endif

u32 z63_bls_gain(u32 type,u64 ctx);
u32 z63_bls_gain(u32 type,u64 ctx) {
    u64 p=z63g_page();
    u32 r=stock_gain(type,ctx);
    if(p&&!r)bls_send(p,PKT08);
    return r;
}

u32 z63_bls_publish(u32 sel,u32 flags);
u32 z63_bls_publish(u32 sel,u32 flags) {
    u64 p=z63g_page();
    u32 r=stock_publish(sel,flags);
    if(!p||r||sel!=1u||(flags&4u))return r;
    if(!bls_mode_ok()||z63g_ld32(STEP)==2u)return r;
    if((*(volatile const uint8_t *)(uintptr_t)SKIP&1u)||z63g_ld32(CTX+0x74u)==1u)return r;
    bls_send(p,PKT01);
    return r;
}

u32 z63_bls_pass(void);
u32 z63_bls_pass(void) {
    u64 p=z63g_page();
    u32 was=p?z63g_ld32(STEP):0u;
    u32 r=stock_pass();
    if(was!=2u||z63g_ld32(STEP)!=0u||!bls_mode_ok())return r;
    bls_send(p,PKT01);
    return r;
}

u32 z63_bls_start(u32 type,u64 ctx);
u32 z63_bls_start(u32 type,u64 ctx) {
    u64 p=z63g_page();
    u32 r=stock_dispatch(type,ctx);
    if(!p||r||!bls_mode_ok())return r;
    bls_send(p,PKT01);
    return r;
}

#ifdef Z63_BL_OPTIN
/* Stills opt-in (-DZ63_BL_OPTIN, with -DZ63_PRRAW; no menu row sets it yet): the settings record's
 * marker carries it (settings_bind.h). Default (opt-in clear, or any word that is not a record): the
 * sequence above, so a still ends on 0x08. Opt-in set: one record more, the capture sequence's type 9
 * (0x4116B2AC "bl 0x4116D0B8" in 0x4116ACEC, w0 = 9, x1 = the context), after which the stock
 * sequence makes no further type 7 call: after the stock call returned 0, in modes 8..16, 81 28 30
 * 01 once, so the still is taken with 0x01 as the old G13 sent it after every type 9 of those modes.
 * The gain programs keep their 0x08. The published word is read inside the ACT hold (G13 reads it as
 * published, movie_publish). */
u32 z63_bls_capture(u32 type,u64 ctx);
u32 z63_bls_capture(u32 type,u64 ctx) {
    u64 p=z63g_page();
    u32 r=stock_dispatch(type,ctx);
    if(!p||r||z63g_ld32(CTX)-FIRST_MODE>LAST_MODE-FIRST_MODE)return r;
    bls_optin_send(p);
    return r;
}
#endif
#endif
