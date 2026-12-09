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
 * G12: High ISO NR in N-Log with ZR C2.00's log TDNR tables (emulator only,
 * DO_NOT_FLASH; z63patch/gate_groups/nlognr.py). Eight records and one clone; the first three:
 *
 *  - 0x403B0394 bl 0x403FFCD0 (reason-115 callback): the stock tone read; for the H.265 and
 *    ProRes 422 tone keys a result of 2 (N-Log) reads as 0, so the NR menu row stays available.
 *  - 0x40F10F10 bl 0x40F1D988 (movie frame builder, after it stored frame +0x5C0/+0x5BC): with
 *    tone [x20+0x70] == 2 (x20 = snapshot 0xA03D75A40) and the group LIVE, the level of key
 *    w21+0x201 (0x40000301) is read again and stored as the tone < 2 path at 0x40F10EEC stores it
 *    (+0x5C0 = level, +0x5BC = level != 0); then the stock call. The record is the BL, not the compare.
 *  - 0x41135248 b 0x4113524C (TDNR selector tail into the interpolator): for N-Log (P+0x118 == 0,
 *    identity 0x8001 only) the clone of the interpolator runs; its table-pointer load (+0x7C)
 *    reads the derived array (Z63_NL_ARRAY_HI:LO, G12's asset) instead of 0x4427ABE8.
 *
 * -DZ63_NL_IDENTITY: the clone-site adapter reads the stock array (replay equivalence).
 *
 * Four more records: the movie NR preparer's BLs into the generators of header
 * qwords 4, 17, 21 and 29 (0x4112A880, 0x4112A8A0, 0x4112A8A8, 0x4112A8B8; x0 = W). With the
 * extended header (W+0x1A0 == 2), family 0-9, a Log tone (P+0x118 == 0, P = [W+0x40]), the copied
 * header still the stock one of that family and the slot one of its level tables (qwords b..b+2),
 * the slot points for the call into a pool of ZR C2.00's rows (built from the user's tables,
 * z63patch.nlog_nr_tables) and W+0x2B4/0x2B5 (the two rows the generator reads) become the pool
 * offsets of the rows the ZR table has there; all three are restored after. Otherwise the stock
 * call. No loop and no buffer (gate verifier: no loops, 256 B of stack).
 *
 * Fixed header (W+0x1A0 == 0 with W+0x448 != 0 and P+0xD3 != 0: the copy of 0xA02AFA3F0): ZR
 * C2.00's N-Log tables there equal the NR-off table (qword b+3) at every level for qwords 4, 21,
 * 25 and 29 (17 is empty in this header). With a Log tone and the copy still the stock header,
 * the slot points at the copy's qword b+3 for the call, then is restored. One more record for
 * this, 0x4112A8B0 (the main NR generator 0x4112D9C8, slot +0x2F0, qword 25: fixed header only;
 * its extended tables are made at run time and stay stock). */
#include <stdint.h>
#include "../gate_api.h"
typedef uint32_t u32;typedef uint64_t u64;

#define NL 12u
#define Z63_STR_(x) #x
#define Z63_STR(x) Z63_STR_(x)
#ifndef Z63_NL_ARRAY_HI
#error "Z63_NL_ARRAY_HI/LO: the derived array address (group defines)"
#endif
#define KEY_H265_TONE   0x06000F3Eu
#define KEY_PRORES_TONE 0x06000F3Du

u32 stock_r115(u32 key);
u32 stock_level(u32 key);
u64 stock_tdnr(u64,u64,u64,u64,u64,u64,u64,u64);
u64 z63_clone_tdnr(u64,u64,u64,u64,u64,u64,u64,u64);
u64 stock_q4(u64);u64 stock_q17(u64);u64 stock_q21(u64);u64 stock_q25(u64);u64 stock_q29(u64);
extern const unsigned char z63_derived_401ab000[];

u32 z63_nl_r115(u32 key);
u32 z63_nl_r115(u32 key) {
    u64 p=z63g_page();
    u32 r=stock_r115(key);
    if(r!=2||(key!=KEY_H265_TONE&&key!=KEY_PRORES_TONE)||!p||!z63g_act_enter(p,NL))return r;
    z63g_act_leave(p,NL);
    return 0;
}

/* Frame builder fix-up before the stock call (frame = x19, snap = x20, base = w21).
 * C2.00 Trap #2: snap +0x68, frame +0x5B8/+0x5B4 (-8 vs C2.01 +0x70/+0x5C0/+0x5BC). */
void z63_nl_frame_c(u64 frame,u64 snap,u32 base);
void z63_nl_frame_c(u64 frame,u64 snap,u32 base) {
    u64 p=z63g_page();
#ifdef Z63_TARGET_C200
    if(!p||*(volatile const u32 *)(uintptr_t)(snap+0x68)!=2||!z63g_act_enter(p,NL))return;
    u32 lv=stock_level(base+0x201u);
    *(volatile u32 *)(uintptr_t)(frame+0x5b8)=lv;
    *(volatile uint8_t *)(uintptr_t)(frame+0x5b4)=lv!=0;
#else
    if(!p||*(volatile const u32 *)(uintptr_t)(snap+0x70)!=2||!z63g_act_enter(p,NL))return;
    u32 lv=stock_level(base+0x201u);
    *(volatile u32 *)(uintptr_t)(frame+0x5c0)=lv;
    *(volatile uint8_t *)(uintptr_t)(frame+0x5bc)=lv!=0;
#endif
    z63g_act_leave(p,NL);
}

u64 z63_nl_tdnr(u64 a,u64 b,u64 c,u64 d,u64 e,u64 f,u64 g,u64 h);
u64 z63_nl_tdnr(u64 a,u64 b,u64 c,u64 d,u64 e,u64 f,u64 g,u64 h) {
    u64 p=z63g_page();
    if(!p)return stock_tdnr(a,b,c,d,e,f,g,h);
    u64 P=*(volatile const u64 *)(uintptr_t)(a+8);
    if(*(volatile const u32 *)(uintptr_t)(P+0x118)!=0||!z63g_act_enter(p,NL))return stock_tdnr(a,b,c,d,e,f,g,h);
    u64 r=z63_clone_tdnr(a,b,c,d,e,f,g,h);
    z63g_act_leave(p,NL);
    return r;
}

#define NR_MAGIC 0x4E33365Au
#ifdef Z63_TARGET_C200
#define NR_HEADERS 0xA02AF5868ull
#else
#define NR_HEADERS 0xA02AFA4F8ull
#endif
#define NR_FAMILIES 10u
#define NR_ROWS 19u
#define NR_RECIPES 17u
#define NR_O_POOLS 0x08u      /* z63patch.nlog_nr_tables O_POOLS, O_MAP, O_IDX */
#define NR_O_MAP 0x28u
#define NR_O_IDX 0xa0u

/* Returns 1 with the group entered, the slot pointed at the row pool and W+0x2B4/0x2B5 set to the
 * two row offsets from it (*old: the stock slot, *save: the two stock bytes); 0: nothing changed. */
__attribute__((noinline))
static int nr_pre(u64 p,u64 w,u32 gi,u32 slot,u32 qb,u32 stride,u64 *old,u32 *save) {
    const volatile unsigned char *nr=(const volatile unsigned char *)z63_derived_401ab000;
    if(*(const volatile u32 *)nr!=NR_MAGIC)return 0;
    if(*(volatile const u32 *)(uintptr_t)(w+0x1a0)!=2)return 0;
    u64 P=*(volatile const u64 *)(uintptr_t)(w+0x40);
    if(!P||*(volatile const u32 *)(uintptr_t)(P+0x118)!=0)return 0;
    int f=(int8_t)(uint8_t)(*(volatile const uint8_t *)(uintptr_t)(w+0x1a4)-1u);
    if(f<0)f=0;
    if((u32)f>=NR_FAMILIES)return 0;
    u64 hdr=w+0x1a8+8ull*qb;
    if(*(volatile const u64 *)(uintptr_t)hdr!=*(volatile const u64 *)(uintptr_t)(NR_HEADERS+264ull*(u32)f+8ull*qb))return 0;
    u64 tab=*(volatile const u64 *)(uintptr_t)(w+slot);
    u32 k;
    if(tab==*(volatile const u64 *)(uintptr_t)hdr)k=0;
    else if(tab==*(volatile const u64 *)(uintptr_t)(hdr+8))k=1;
    else if(tab==*(volatile const u64 *)(uintptr_t)(hdr+16))k=2;
    else return 0;
    u32 b0=*(volatile const uint8_t *)(uintptr_t)(w+0x2b4),b1=*(volatile const uint8_t *)(uintptr_t)(w+0x2b5);
    u32 lo=b0<NR_ROWS?b0:NR_ROWS-1,hi=b1<NR_ROWS?b1:NR_ROWS-1;
    u32 rid=nr[NR_O_MAP+(gi*NR_FAMILIES+(u32)f)*3u+k];
    if(rid>=NR_RECIPES)return 0;
    const volatile unsigned char *ix=nr+NR_O_IDX+(gi*NR_RECIPES+rid)*NR_ROWS;
    u32 il=ix[lo],ih=ix[hi],m=il<ih?il:ih;
    il-=m;ih-=m;
    if(il>=NR_ROWS||ih>=NR_ROWS)return 0;
    u64 pool=*(const volatile u64 *)(nr+NR_O_POOLS+8u*gi);
    if(!z63g_act_enter(p,NL))return 0;
    *old=tab;*save=b0|b1<<8;
    *(volatile u64 *)(uintptr_t)(w+slot)=pool+(u64)m*stride;
    *(volatile uint8_t *)(uintptr_t)(w+0x2b4)=(uint8_t)il;
    *(volatile uint8_t *)(uintptr_t)(w+0x2b5)=(uint8_t)ih;
    return 1;
}

#ifdef Z63_TARGET_C200
#define NR_FIXED 0xA02AF5760ull
#else
#define NR_FIXED 0xA02AFA3F0ull
#endif

/* Fixed header: 1 with the group entered and the slot at the copy's qword b+3 (*old: the stock slot). */
__attribute__((noinline))
static int nr_fixed(u64 p,u64 w,u32 slot,u32 qb,u64 *old) {
    if(*(volatile const u32 *)(uintptr_t)(w+0x1a0)!=0||!*(volatile const uint8_t *)(uintptr_t)(w+0x448))return 0;
    u64 P=*(volatile const u64 *)(uintptr_t)(w+0x40);
    if(!P||!*(volatile const uint8_t *)(uintptr_t)(P+0xd3)||*(volatile const u32 *)(uintptr_t)(P+0x118)!=0)return 0;
    u64 hdr=w+0x1a8+8ull*qb,ref=NR_FIXED+8ull*qb;
    u64 h0=*(volatile const u64 *)(uintptr_t)hdr,h1=*(volatile const u64 *)(uintptr_t)(hdr+8);
    u64 h2=*(volatile const u64 *)(uintptr_t)(hdr+16),h3=*(volatile const u64 *)(uintptr_t)(hdr+24);
    if(h0!=*(volatile const u64 *)(uintptr_t)ref||h1!=*(volatile const u64 *)(uintptr_t)(ref+8)||
       h2!=*(volatile const u64 *)(uintptr_t)(ref+16)||h3!=*(volatile const u64 *)(uintptr_t)(ref+24)||!h3)return 0;
    u64 tab=*(volatile const u64 *)(uintptr_t)(w+slot);
    if(tab!=h0&&tab!=h1&&tab!=h2)return 0;
    if(!z63g_act_enter(p,NL))return 0;
    *old=tab;
    *(volatile u64 *)(uintptr_t)(w+slot)=h3;
    return 1;
}

#define NR_GEN(name,stock,gi,slot,qb,stride) \
u64 name(u64 w); \
u64 name(u64 w) { \
    u64 old,p=z63g_page(); u32 save=0,m=0; \
    if(p)m=nr_pre(p,w,gi,slot,qb,stride,&old,&save)?1u:nr_fixed(p,w,slot,qb,&old)?2u:0u; \
    if(!m)return stock(w); \
    u64 r=stock(w); \
    *(volatile u64 *)(uintptr_t)(w+(slot))=old; \
    if(m==1){ \
        *(volatile uint8_t *)(uintptr_t)(w+0x2b4)=(uint8_t)save; \
        *(volatile uint8_t *)(uintptr_t)(w+0x2b5)=(uint8_t)(save>>8); \
    } \
    z63g_act_leave(p,NL); \
    return r; \
}
NR_GEN(z63_nl_q4,stock_q4,0,0x2c0,4,16)
NR_GEN(z63_nl_q17,stock_q17,1,0x2e0,17,90)
NR_GEN(z63_nl_q21,stock_q21,2,0x2e8,21,90)
NR_GEN(z63_nl_q29,stock_q29,3,0x2f8,29,136)

u64 z63_nl_q25(u64 w);
u64 z63_nl_q25(u64 w) {
    u64 old,p=z63g_page();
    if(!p||!nr_fixed(p,w,0x2f0,25,&old))return stock_q25(w);
    u64 r=stock_q25(w);
    *(volatile u64 *)(uintptr_t)(w+0x2f0)=old;
    z63g_act_leave(p,NL);
    return r;
}

__asm__(
".text\n"
/* Frame builder 0x40F10F10 (BL; x16/x17 are free at a call). Saves x0-x17 and x29/x30 (the
 * stock callee's arguments are kept), runs the fix-up, then tails to the replaced target. */
".p2align 2\n.global z63_nl_frame\n.type z63_nl_frame,%function\n"
"z63_nl_frame:\n"
"  movz x16,#0xae20\n  movk x16,#0x028c,lsl #16\n  movk x16,#0xa,lsl #32\n  ldar x16,[x16]\n"
"  sub sp,sp,#0xa0\n"
"  stp x0,x1,[sp,#0x00]\n  stp x2,x3,[sp,#0x10]\n  stp x4,x5,[sp,#0x20]\n  stp x6,x7,[sp,#0x30]\n"
"  stp x8,x9,[sp,#0x40]\n  stp x10,x11,[sp,#0x50]\n  stp x12,x13,[sp,#0x60]\n  stp x14,x15,[sp,#0x70]\n"
"  stp x16,x17,[sp,#0x80]\n  stp x29,x30,[sp,#0x90]\n"
"  mov x0,x19\n  mov x1,x20\n  mov w2,w21\n  bl z63_nl_frame_c\n"
"  ldp x0,x1,[sp,#0x00]\n  ldp x2,x3,[sp,#0x10]\n  ldp x4,x5,[sp,#0x20]\n  ldp x6,x7,[sp,#0x30]\n"
"  ldp x8,x9,[sp,#0x40]\n  ldp x10,x11,[sp,#0x50]\n  ldp x12,x13,[sp,#0x60]\n  ldp x14,x15,[sp,#0x70]\n"
"  ldp x16,x17,[sp,#0x80]\n  ldp x29,x30,[sp,#0x90]\n"
"  add sp,sp,#0xa0\n"
"  b stock_frame\n"
".size z63_nl_frame,.-z63_nl_frame\n"
/* Clone +0x7C (BL from the clone; x30 saved by the interpolator's prologue). Replaces
 * ldr x11,[x13,w11,uxtw #3]; x13 is dead after it (mov w13,#0x3c follows) and the next csel
 * reads the flags of cmp w14,#0x12, so this touches only x11, x13 and no flags. */
".p2align 2\n.global z63_nl_row\n.type z63_nl_row,%function\n"
"z63_nl_row:\n"
#ifdef Z63_NL_IDENTITY
#ifdef Z63_TARGET_C200
"  movz x13,#0xa478\n  movk x13,#0x4427,lsl #16\n"
#else
"  movz x13,#0xabe8\n  movk x13,#0x4427,lsl #16\n"
#endif
#else
"  movz x13,#" Z63_STR(Z63_NL_ARRAY_LO) "\n  movk x13,#" Z63_STR(Z63_NL_ARRAY_HI) ",lsl #16\n"
#endif
"  ldr x11,[x13,w11,uxtw #3]\n"
"  ret\n"
".size z63_nl_row,.-z63_nl_row\n"
);
