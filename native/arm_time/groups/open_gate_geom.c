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
/* G10 part 10a: geometry records. Included by open_gate.c (same translation
 * unit). Declared by z63patch/gate_groups/open_gate_geom.py.
 *
 * Two adapter shapes:
 *
 *  og_tail_begin/og_set/og_tail_end (asm; B->B block tail): the five old value
 *    sites ("mov wREG,#STOCK", non-branch words) stay stock; the B that ends each straight-line
 *    block holding them becomes "b NAME". The block between does not touch the site registers and
 *    NZCV is dead at the B (static guards in the tests), so the adapter saves x0-x17, x29, x30,
 *    acquire-loads P (first access outside the stack), calls g10_value(STOCK, OPEN, SIZE) once per
 *    site in address order, puts each result in its wREG, restores every other register and
 *    leaves by "b" to the B's stock target. PASS: STOCK (the register keeps the stock value).
 *    Stack 0xA0 + g10_value.
 *
 *  call-site post-fix (C; BL->BL, or B->B call-and-return for a tail branch, like the lv_display
 *    site): z63g_page() first, the phase, then the stock function once with the caller's x0-x7,
 *    then (LIVE/DRAINING only) an edit of the output the stock function just wrote, only on the
 *    exact input path that executes the old layout's value site (predicate replicated from the
 *    inputs; tests replay the stock leaves with a code trace). Returns stock's x0 (the
 *    classifier: 8 for 10 on its path). The C calling convention is enough here: no caller reads
 *    a caller-saved register after these calls before writing it (static guard in the tests).
 *    No stack arguments at any of these call sites (<= 3 register arguments). */

/* Stock functions the records' adapters call (the replaced calls themselves). */
u64 stock_og_plan(u64,u64,u64,u64,u64,u64,u64,u64);        /* 0x4105D07C */
u64 stock_og_leaf_eb40(u64,u64,u64,u64,u64,u64,u64,u64);   /* 0x4105EB40 4K reduced pair */
u64 stock_og_leaf_ebc0(u64,u64,u64,u64,u64,u64,u64,u64);   /* 0x4105EBC0 coded pair */
u64 stock_og_leaf_ec38(u64,u64,u64,u64,u64,u64,u64,u64);   /* 0x4105EC38 active pair */
u64 stock_og_leaf_ee00(u64,u64,u64,u64,u64,u64,u64,u64);   /* 0x4105EE00 size class pair */
u64 stock_og_classify(u64,u64,u64,u64,u64,u64,u64,u64);    /* 0x41175E5C sensor-mode classifier */
u64 stock_og_dims(u64,u64,u64,u64,u64,u64,u64,u64);        /* 0x4105B32C dims query (plan call, then width/rows out) */
u64 stock_og_memcpy(u64,u64,u64,u64,u64,u64,u64,u64);      /* 0x4163B5C0 memcpy */
#ifdef Z63_TARGET_C200
u64 stock_og_yuvcmp(u64,u64,u64,u64,u64,u64,u64,u64);      /* 0x40C71E68 YUVCMP main-surface config */
u64 stock_og_poster(u64,u64,u64,u64,u64,u64,u64,u64);      /* 0x40CC493C MOV poster-frame YUVCMP setup */
u64 stock_og_hv_resv(u64,u64,u64,u64,u64,u64,u64,u64);     /* 0x410465B0 TENC pool 0x50 reservation */
u64 stock_og_pool_destroy(u64,u64,u64,u64,u64,u64,u64,u64);/* 0x40CDC2C4 media pool destroy */
u64 stock_og_pool_init(u64,u64,u64,u64,u64,u64,u64,u64);   /* 0x40CDC0CC media pool init */
u64 stock_og_sz_idx(u64,u64,u64,u64,u64,u64,u64,u64);      /* 0x4105A230 size-index lookup */
u64 stock_og_e614(u64,u64,u64,u64,u64,u64,u64,u64);        /* 0x4105E614 ISP input plane dims 1 */
u64 stock_og_e658(u64,u64,u64,u64,u64,u64,u64,u64);        /* 0x4105E658 ISP input plane dims 2 */
u64 stock_og_enc_tbl(u64,u64,u64,u64,u64,u64,u64,u64);     /* 0x402FBE64 H.265/H.264 mode table */
u64 stock_og_lv_mode(u64,u64,u64,u64,u64,u64,u64,u64);     /* 0x4105E24C movie sensor-mode selector */
u64 stock_og_fe_mode(u64,u64,u64,u64,u64,u64,u64,u64);     /* 0x4105E40C ISP front-end mode selector */
#endif

#define OG_LOAD_P \
    "  movz x16,#0xae20\n" \
    "  movk x16,#0x028c,lsl #16\n" \
    "  movk x16,#0xa,lsl #32\n" \
    "  ldar x16,[x16]\n"
#define OG_ARGS u64 a0,u64 a1,u64 a2,u64 a3,u64 a4,u64 a5,u64 a6,u64 a7
#define OG_PASS a0,a1,a2,a3,a4,a5,a6,a7

__asm__(
".macro og_set reg, stock, open, size\n"
"  movz w0,#\\stock\n"
"  movz w1,#\\open\n"
"  movz w2,#\\size\n"
"  bl g10_value\n"
"  .if \\reg < 18\n"
"  str x0,[sp,#(0x10+8*\\reg)]\n"
"  .else\n"
"  mov w\\reg,w0\n"
"  .endif\n"
".endm\n"
".macro og_tail_begin name\n"
".text\n"
".p2align 2\n"
".global \\name\n"
".type \\name,%function\n"
"\\name:\n"
"  stp x29,x30,[sp,#-0xa0]!\n"
"  mov x29,sp\n"
"  stp x0,x1,[sp,#0x10]\n"
"  stp x2,x3,[sp,#0x20]\n"
"  stp x4,x5,[sp,#0x30]\n"
"  stp x6,x7,[sp,#0x40]\n"
"  stp x8,x9,[sp,#0x50]\n"
"  stp x10,x11,[sp,#0x60]\n"
"  stp x12,x13,[sp,#0x70]\n"
"  stp x14,x15,[sp,#0x80]\n"
"  stp x16,x17,[sp,#0x90]\n"
OG_LOAD_P
".endm\n"
".macro og_tail_end name, target\n"
"  ldp x0,x1,[sp,#0x10]\n"
"  ldp x2,x3,[sp,#0x20]\n"
"  ldp x4,x5,[sp,#0x30]\n"
"  ldp x6,x7,[sp,#0x40]\n"
"  ldp x8,x9,[sp,#0x50]\n"
"  ldp x10,x11,[sp,#0x60]\n"
"  ldp x12,x13,[sp,#0x70]\n"
"  ldp x14,x15,[sp,#0x80]\n"
"  ldp x16,x17,[sp,#0x90]\n"
"  ldp x29,x30,[sp],#0xa0\n"
"  b \\target\n"
".size \\name,.-\\name\n"
".endm\n"
/* 2.2 size function 0x4105D550: the five old value sites (open_gate.S sites 24, 14, 15, 3, 4) stay
 * stock; each straight-line block that holds them ends in a B, which becomes the record. */
"og_tail_begin g10_t_d78c\n"                       /* b 0x4105DD44 after 0x4105D784 */
"og_set 20, 0xd68, 0xfc8, 6\n"                     /*   N-RAW 6K size readout rows (plans 10/12) */
"og_tail_end g10_t_d78c, stock_og_sz_dd44\n"
"og_tail_begin g10_t_d804\n"                       /* b 0x4105E078 after 0x4105D7F0, 0x4105D7F8 */
"og_set 23, 0xd68, 0xfc8, 4\n"                     /*   4K size readout rows */
"og_set 20, 0x8f0, 0xa84, 4\n"                     /*   4K size reduced rows */
"og_tail_end g10_t_d804, stock_og_sz_e078\n"
"og_tail_begin g10_t_da18\n"                       /* b 0x4105E184 after 0x4105D9F0, 0x4105DA0C */
"og_set 20, 0xd68, 0xfc8, 6\n"                     /*   size readout rows (plan 5 branch) */
"og_set 13, 0xd4a, 0xfc0, 6\n"                     /*   size active rows (plan 5 branch) */
"og_tail_end g10_t_da18, stock_og_sz_e184\n"
#ifdef Z63_TARGET_C200
"og_tail_begin g10_t_daa0\n"                       /* C2.00: b 0x4105DCB4 after 4K FX oversampled 0x4105DA90..0x4105DA9C */
"og_set 20, 0xd68, 0xfc8, 2\n"                     /*   H.265 4K 3:2 readout rows 3432 -> 4040 */
"og_set 13, 0xca8, 0xf00, 2\n"                     /*   H.265 4K 3:2 oversampled active rows 3240 -> 3840 */
"og_tail_end g10_t_daa0, stock_og_sz_dcb4\n"
#endif
);

/* Value sites: STOCK in PASS; OPEN when the plan kind (og_plan_kind: the latch) is SIZE (0:
 * either). Re-plan build: the tables are no longer moved here; they move with the latch only
 * (g10_replan, the plan post-fix lowering, restore and break), so a site never changes them. */
__attribute__((used)) u64 g10_value(u32 stock,u32 open,u32 size) {
    u64 p=z63g_page();
    u32 k=og_plan_kind_i(p);
#ifdef Z63_TARGET_C200
    return k&&(!size||size==k||(size==6u&&k==7u))?open:stock;
#else
    return k&&(!size||size==k)?open:stock;
#endif
}

/* Common post-fix entry: the plan kind, 0x100 when live with no open-gate plan, 0 in PASS. Loads
 * only (the tables follow the latch, not the reader). */
static u32 og_post_kind(u64 p) {
    if(!p||!z63g_phase(p,G10))return 0;
    u32 k=og_plan_kind_i(p);
    return k?k:0x100u;
}
static u32 in32(u64 base,u32 at){return z63g_ld32(base+at);}
static u32 in8(u64 base){return *(volatile const u8 *)(uintptr_t)base;}
/* The record pointer must not alias the inputs (the predicate is read after the stock call). */
static u32 og_apart(u64 in,u64 out){return in&&out&&(out+4u<=in||out>=in+0x30u);}

/* 2.1 plan function 0x4105D07C(w0, w1, x2 = plan spec): records 0x4105B368 (bl) and 0x4105AE3C
 * (b, tail call-and-return). Jump table 0xA02BC76F8 on spec type [x2] (<= 0x17): types 5, 10, 12
 * and 6, 9 with area [x2+4] == 4 reach 0x4105D13C (6K: 6064 x 3432, frontend block 0xA02BC8090
 * into record 0xA0298ECA0 +0x202); types 11, 13 with area 4 reach 0x4105D178 (4K record
 * 0xA0298EEBC: only the block is copied). The old value sites 0x4105D140 / 0x4105D144 /
 * 0x4105D17C (3432 -> 4040, block 0xA02BC8090 -> 0xA02BC8070, the photo-path values) become
 * post-fixes of that record on exactly those paths. The plan latch in state follows. */
#define OG_REC6 0xa0298eca0ull
#define OG_REC4 0xa0298eebcull
#ifdef Z63_TARGET_C200
#define OG_BLOCK_STOCK 0xa02bc3400ull
#define OG_BLOCK_OPEN  0xa02bc33e0ull
#else
#define OG_BLOCK_STOCK 0xa02bc8090ull
#define OG_BLOCK_OPEN 0xa02bc8070ull
#endif
static u32 og_plan_path(u64 spec) {
    if(!spec)return 0;
    u32 t=in32(spec,0),area=in32(spec,4);
    if(area!=4u)return 0;
    if(t==5u||t==6u||t==9u||t==10u||t==12u)return 6;
    if(t==11u||t==13u)return 4;
    return 0;
}
/* 1 when the stock plan took a branch that chooses and writes a record (every branch except the
 * fall-through to 0x4105D290, which writes no geometry), replicated from the jump table
 * 0xA02BC76F8 and its branches: types 0, 1, 23 always; 2, 3, 4, 8 with [x2+8] >= 2 in area 4 or
 * 5, else 4 and 8 in area 4; 5, 10, 12 in area 4; 6, 9, 11, 13 in area 4 or 5; everything else
 * (7, 14-22, > 23, and 2, 3 with [x2+8] < 2) only with w1 bit 0, in area 0 or 1. The stock
 * function rewrites its one output record (0xA0298ECA0; 0xA0298EEBC for the 4K branch) on each
 * such call, so the record the caller gets is the last call's: the latch follows that call
 * (R-PLAY-3: before this, only the open-gate paths wrote it, so after an open-gate plan any
 * other plan, e.g. the 4000-wide area-5 branch 0x4105D1DC or a 16:9 movie type 2/3/4/8, left
 * og_active at 1 and G7 used open-gate maps for a stock movie). */
static u32 og_plan_selects(u64 spec,u32 flags) {
    if(!spec)return 0;
    u32 t=in32(spec,0),area=in32(spec,4);
    u32 bit=t<32u?1u<<t:0u;        /* masks, not a switch: no jump table (no indirect branch) */
    if(bit&(1u<<0|1u<<1|1u<<23))return 1;
    if(bit&(1u<<2|1u<<3|1u<<4|1u<<8)) {
        if(in32(spec,8)>=2u)return area==4u||area==5u;
        if(bit&(1u<<4|1u<<8))return area==4u;
    } else if(bit&(1u<<5|1u<<10|1u<<12))return area==4u;
    else if(bit&(1u<<6|1u<<9|1u<<11|1u<<13))return area==4u||area==5u;
    return (flags&1u)&&area<=1u;
}
/* Re-plan build, per-frame rule (emulator: the plan function runs 20-100 times a second
 * on two CPUs, not only when stock re-plans; a card pull drops the readiness word with no re-plan).
 * The post-fix NEVER lowers the latch, the plan mode or the tables on a call whose plan the readers
 * still hold, and never decides open gate either: it only re-applies the latch to the record stock
 * has just rewritten, so per-frame calls keep record, tables and readers where the last real re-plan
 * put them. Lowering belongs to g10_replan (the applier, also with readiness 0 while the plan mode
 * holds), the photo-plan branch here, and the restore and break callbacks.
 *  - Hold (og_hold, from the one state snapshot): readiness word 0xA048BB160 == 1, or plan mode set
 *    and movie live view running (og_running_movie). The same rule as the readers (og_plan_kind_i),
 *    so the post-fix applies exactly while the readers act.
 *  - Photo plan: no hold and not an open-gate path. The readers are already stock (same rule), so
 *    the plan mode goes off and the tables to stock here (idempotent per frame: photo frames repeat it).
 *  - Apply: latch 6 or 4, hold, the path is the latched kind's, slots still allow it (file type 6,
 *    size slot == kind, rate slot 6..8; no readiness term). The tables go to the latch first, then
 *    the record's patched fields, each of which must hold its stock or open value (another core may
 *    be mid-way through either). A field holding neither, the wrong record or a wrong width marks
 *    OG_PLAN_MARK (+0x18) and leaves everything alone: the next g10_replan lowers. A slot change or
 *    another path also leaves everything alone (g10_replan re-decides from the slots at the applier).
 *  - Two cores: after its stores the post-fix re-reads the state word; if a writer changed it since
 *    the snapshot (a lowering by g10_replan or the photo branch, a raise to the other kind), it puts
 *    the tables to what that state holds and the record fields back to stock when no hold remains
 *    for the kind it applied: a lowering is never undone by a late apply. Lowering writers store
 *    the state before the tables, with a barrier, so either they see the apply's tables or the apply
 *    sees their state.
 *  - Everything runs inside an ACT hold (index OG_FIX_ACT; the break callback and the restore pass
 *    wait for every ACT count 0, and the hold re-reads the phase after its increment). */
static u32 og_plan_slots(u32 k) {
    u32 ft=z63g_ld32(OG_SLOT_FILE_TYPE);
    if(ft==6u) {
        if(z63g_ld32(Z63_SLOT_KEY_0F4E)!=k)return 0;
        u32 rate=z63g_ld32(Z63_SLOT_KEY_0F50);
        return rate>=4u&&rate<=8u;
    }
#ifdef Z63_TARGET_C200
    if(k==2u&&ft==3u) {
        u32 rate=z63g_ld32(Z63_SLOT_KEY_0F42);
        return z63g_ld32(Z63_SLOT_KEY_0F41)==2u&&rate>=4u&&rate<=8u;
    }
    if(k==7u&&ft==3u) {
        u32 rate=z63g_ld32(Z63_SLOT_KEY_0F42);
        return z63g_ld32(Z63_SLOT_KEY_0F41)==7u&&rate>=6u&&rate<=8u;
    }
    if(k==2u&&ft==2u) {
        u32 rate=z63g_ld32(Z63_SLOT_KEY_0F40);
        return z63g_ld32(Z63_SLOT_KEY_0F3F)==2u&&rate>=4u&&rate<=8u;
    }
#endif
    return 0;
}
#define OG_FIX_ACT 3u
static u32 og_fix_enter(u64 p) {
    volatile u32 *act=(volatile u32 *)(uintptr_t)(p+Z63_GATE_OFF+Z63_G_ACT+4u*OG_FIX_ACT);
    u32 r=z63g_inc8(act);
    if(r) {if(r==1)z63g_fault(p,Z63_F_OVERFLOW);return 0;}
    z63g_dmb();
    if(z63g_phase(p,G10))return 1;
    r=z63g_dec64(act);if(r)z63g_fault(p,r==1?Z63_F_UNDERFLOW:Z63_F_LEAK);
    return 0;
}
static void og_fix_leave(u64 p) {
    u32 r=z63g_dec64((volatile u32 *)(uintptr_t)(p+Z63_GATE_OFF+Z63_G_ACT+4u*OG_FIX_ACT));
    if(r)z63g_fault(p,r==1?Z63_F_UNDERFLOW:Z63_F_LEAK);
}
/* 1 when every u16 of the 16-byte block at `at` holds its stock or its open-gate value. */
static u32 og_block_mixed(u64 at) {
    u32 ok=1;
    #pragma clang loop unroll(full)
    for(u32 i=0;i<16u;i+=2u){u32 v=og_ld16(at+i);ok&=v==og_ld16(OG_BLOCK_STOCK+i)||v==og_ld16(OG_BLOCK_OPEN+i);}
    return ok;
}
static void og_put_block(u64 to,u64 from) {  /* 16 bytes, u16 stores (the record field is 2-aligned) */
    #pragma clang loop unroll(full)
    for(u32 i=0;i<16u;i+=2u)*(volatile u16 *)(uintptr_t)(to+i)=og_ld16(from+i);
}
static u32 og_row_mixed(u64 a){u32 v=og_ld16(a);return v==3432u||v==4040u;}
static void og_rec6_rows(u32 v) {
    *(volatile u16 *)(uintptr_t)(OG_REC6+2)=(u16)v;
    *(volatile u16 *)(uintptr_t)(OG_REC6+0x19e)=(u16)v;
    *(volatile u16 *)(uintptr_t)(OG_REC6+0x1f4)=(u16)v;
}
static u32 og_snap(u64 p){return z63g_acq32((u64)(uintptr_t)og_st(p));}
#ifdef Z63_TARGET_C200
static u32 og_snap_kind(u32 s){u32 k=(s>>8)&0xffu;return k==6u||k==4u||k==2u||k==7u?k:0u;}
#else
static u32 og_snap_kind(u32 s){u32 k=(s>>8)&0xffu;return k==6u||k==4u?k:0u;}
#endif
static u32 og_hold(u32 s){return z63g_ld32(OG_MOVIE_WORD)==1u||((s>>24)&0xffu&&og_running_movie());}
u64 g10_plan(OG_ARGS) {
    u64 p=z63g_page(),spec=a2;
    u32 ph=p?z63g_phase(p,G10):0;
    u32 selects=ph?og_plan_selects(spec,(u32)a1):0;     /* read before the call (the spec is the caller's) */
    u64 result=stock_og_plan(OG_PASS);
    if(!selects||!og_fix_enter(p))return result;
    u32 snap=og_snap(p),on=og_snap_kind(snap),path=og_plan_path(spec);
    if(!og_hold(snap)) {
        /* No hold: readers are stock. A photo plan (no open-gate path) turns the plan mode off and
         * the tables to stock (state first, then tables). An open-gate path without hold: nothing. */
        if(!path) {
            u32 left=(snap>>24)&0xffu;
            if(left)og_latch(p,0,0);
            else og_mode(p,0);
            z63g_dmb();
            if(og_st(p)[OG_SYNC_STATE])og_sync(p,0);
            if(left)og_put8(p,OG_REPLAN_LAST,0xA0u);     /* diagnostic: lowered by the plan post-fix */
        }
        og_fix_leave(p);
        return result;
    }
#ifdef Z63_TARGET_C200
    u32 need_path=(on==2u||on==7u)?6u:on;
    if(!on||path!=need_path||!og_plan_slots(on)) {og_fix_leave(p);return result;}
    og_sync(p,on);
    u32 applied=0;
    if(on==6u||on==2u||on==7u) {
        if(result==OG_REC6&&og_ld16(OG_REC6+6)==6064u&&og_row_mixed(OG_REC6+2)&&og_row_mixed(OG_REC6+0x19e)&&
           og_row_mixed(OG_REC6+0x1f4)&&og_block_mixed(OG_REC6+0x202)) {
            og_rec6_rows(4040);og_put_block(OG_REC6+0x202,OG_BLOCK_OPEN);applied=6;
        }
    } else if(result==OG_REC4&&og_block_mixed(OG_REC4+0x202)) {og_put_block(OG_REC4+0x202,OG_BLOCK_OPEN);applied=4;}
#else
    if(!on||path!=on||!og_plan_slots(on)) {og_fix_leave(p);return result;}   /* not this latch's plan: left */
    og_sync(p,on);                                       /* tables to the latch first (FOREIGN: reported in +2, g10_replan lowers) */
    u32 applied=0;
    if(on==6u) {
        if(result==OG_REC6&&og_ld16(OG_REC6+6)==6064u&&og_row_mixed(OG_REC6+2)&&og_row_mixed(OG_REC6+0x19e)&&
           og_row_mixed(OG_REC6+0x1f4)&&og_block_mixed(OG_REC6+0x202)) {
            og_rec6_rows(4040);og_put_block(OG_REC6+0x202,OG_BLOCK_OPEN);applied=6;
        }
    } else if(result==OG_REC4&&og_block_mixed(OG_REC4+0x202)) {og_put_block(OG_REC4+0x202,OG_BLOCK_OPEN);applied=4;}
#endif
    if(!applied)og_put8(p,OG_PLAN_MARK,0x80u|on);       /* a foreign record: lowered at the next re-plan */
    else if(!((snap>>24)&0xffu))z63g_cas32((u64)(uintptr_t)og_st(p),snap,snap|0x01000000u);   /* plan mode on, only over the snapshot */
    z63g_dmb();
    u32 now=og_snap(p);
    if(((now^snap)&0xffffu)||((snap>>24)&&!(now>>24))) {   /* +0/+1 changed, or the plan mode went off (+2 is og_sync's own) */
        /* another writer changed the latch or the plan mode since the snapshot: follow it */
        u32 k=og_snap_kind(now),keep=k==on&&og_hold(now);
        og_sync(p,k&&og_hold(now)?k:0u);
        if(!keep&&applied==6u){og_rec6_rows(3432);og_put_block(OG_REC6+0x202,OG_BLOCK_STOCK);}
        else if(!keep&&applied==4u)og_put_block(OG_REC4+0x202,OG_BLOCK_STOCK);
    }
    og_fix_leave(p);
    return result;
}

/* ---- consumers of the shared record (emulator: 3 in ~7,450 per-frame calls
 * the dims query read rows 3432 at 0x4105B38C, 6-17 us after the OTHER core's stock store at
 * 0x4105D158 and before that core's post-fix) ----
 * The record 0xA0298ECA0 is rewritten to stock by every plan call on either CPU, so a reader of the
 * record can see stock rows between another core's stock store and its post-fix, whatever this core's
 * post-fix did. The two static readers of the patched fields (scratch recscan.py) get their outputs
 * fixed AFTER they have read, under the same single-snapshot hold as g10_plan, so what they hand on no
 * longer depends on the record:
 *  - g10_dims, BL->BL at the five calls of the dims query 0x4105B32C (0x4105B2C4/B3C4/B44C/B4D4/B55C,
 *    its only callers; parents read only x19/x21 and w0 is rewritten after the call, NZCV not read):
 *    on the latched 6K path (spec, slots) the rows it wrote at [x1+2] (from +0x19E or +0x1F4) go
 *    3432 -> 4040; a value that is neither, or a width other than 6064 at [x1], is left. 4K: the rows
 *    it reads (REC4 +0x19E/+0x1F4) are og_sync table words that stock's plan never stores (0x4105D178
 *    branch: only the block), so there is nothing to race and nothing is changed.
 *  - g10_sens, BL->BL at the sensor setup's second memcpy 0x410AD7AC (stock BL 0x4163B5C0, dst
 *    0xA04AFCA5C, src record + 0x19C, 0x78 bytes; the first memcpy 0x410AD79C copied record +0..0x1B
 *    to 0xA04AFCA40 just before, nothing reads either copy in between; after the call only x23/x24/
 *    x20/x22 and fresh registers are read, NZCV not read): latched 6K and source 0xA0298ECA0 with
 *    width 6064 in the copy and every patched field stock-or-open in the COPY: rows (copy1 +2, copy2
 *    +2, +0x58) 4040 and the block (copy2 +0x66) open; latched 4K and source 0xA0298EEBC: the block.
 *    The record's path is not known here (no spec): the content test is enough because the only plan
 *    branches that write 6064 with rows 3432 or 4040 and blocks 0x8090/0x8070 are the 6K movie path
 *    0x4105D13C (stock 3432, block 0x8090) and the photo path 0x4105D218 (4040 and 0x8070, already
 *    the open values), so the fix-up maps the first to its open values and leaves the second as is.
 * Both run in the ACT[3] hold (the break callback and restore wait for it). */
static u32 og_hold_kind(u64 p,u32 *snap) {
    u32 s=og_snap(p),k=og_snap_kind(s);
    *snap=s;
    return k&&og_hold(s)&&og_plan_slots(k)?k:0u;
}
u64 g10_dims(OG_ARGS) {
    u64 p=z63g_page(),spec=a0,out=a1;
    u32 ph=p?z63g_phase(p,G10):0;
    u32 path=ph?og_plan_path(spec):0;                   /* read before the call (the spec is the caller's) */
    u64 result=stock_og_dims(OG_PASS);
    if(path!=6u||!(u32)result||!out||!og_fix_enter(p))return result;
    u32 s;
#ifdef Z63_TARGET_C200
    u32 hk=og_hold_kind(p,&s);
    if((hk==6u||hk==2u||hk==7u)&&og_ld16(out)==6064u&&og_ld16(out+2)==3432u)*(volatile u16 *)(uintptr_t)(out+2)=4040;
#else
    if(og_hold_kind(p,&s)==6u&&og_ld16(out)==6064u&&og_ld16(out+2)==3432u)*(volatile u16 *)(uintptr_t)(out+2)=4040;
#endif
    og_fix_leave(p);
    return result;
}
#ifdef Z63_TARGET_C200
#define OG_SENS_COPY1 0xa04af8600ull
#define OG_SENS_COPY2 0xa04af861cull
#else
#define OG_SENS_COPY1 0xa04afca40ull
#define OG_SENS_COPY2 0xa04afca5cull
#endif
u64 g10_sens(OG_ARGS) {
    u64 p=z63g_page(),dst=a0,src=a1;
    u32 ph=p?z63g_phase(p,G10):0;
    u64 result=stock_og_memcpy(OG_PASS);
    if(!ph||dst!=OG_SENS_COPY2||a2!=0x78u||!og_fix_enter(p))return result;
    u32 s,k=og_hold_kind(p,&s);
#ifdef Z63_TARGET_C200
    if((k==6u||k==2u||k==7u)&&src==OG_REC6+0x19cu) {
#else
    if(k==6u&&src==OG_REC6+0x19cu) {
#endif
        if(og_ld16(OG_SENS_COPY1+6)==6064u&&og_row_mixed(OG_SENS_COPY1+2)&&og_row_mixed(OG_SENS_COPY2+2)&&
           og_row_mixed(OG_SENS_COPY2+0x58)&&og_block_mixed(OG_SENS_COPY2+0x66)) {
            *(volatile u16 *)(uintptr_t)(OG_SENS_COPY1+2)=4040;
            *(volatile u16 *)(uintptr_t)(OG_SENS_COPY2+2)=4040;
            *(volatile u16 *)(uintptr_t)(OG_SENS_COPY2+0x58)=4040;
            og_put_block(OG_SENS_COPY2+0x66,OG_BLOCK_OPEN);
        }
    } else if(k==4u&&src==OG_REC4+0x19cu&&og_block_mixed(OG_SENS_COPY2+0x66))og_put_block(OG_SENS_COPY2+0x66,OG_BLOCK_OPEN);
    og_fix_leave(p);
    return result;
}

/* 2.3 leaf 0x4105EB40 (old site 0x4105EB84, 4K reduced rows 2288 -> 2692): path [x0] byte 0,
 * +0x14 == 1, +0x24 in 3..4, +4 == 3, +0x20 == 4 writes (4040, 2288) at [x1]. Callers: 5 BL
 * (the B at 0x4105EC14 inside 0x4105EBC0 is taken only when +0x14 != 1 or +0x24 is outside 3..4,
 * where this path cannot run). */
static u32 og_leaf_base(u64 in){return !in8(in)&&in32(in,0x14)==1u&&in32(in,0x24)-3u<=1u&&in32(in,4)==3u;}
u64 g10_eb40(OG_ARGS) {
    u64 p=z63g_page(),in=a0,out=a1;
    u32 ph=p?z63g_phase(p,G10):0;
    u64 result=stock_og_leaf_eb40(OG_PASS);
    u32 k=ph?og_post_kind(p):0;
    if(!k||!og_apart(in,out))return result;
    if(k==4u&&og_leaf_base(in)&&in32(in,0x20)==4u) {
        if(og_ld16(out)==4040u&&og_ld16(out+2)==2288u)*(volatile u16 *)(uintptr_t)(out+2)=2692;
    }
#ifdef Z63_TARGET_C200
    else if((k==2u||k==7u)&&!in8(in)&&in32(in,4)==3u&&!(og_leaf_base(in)&&in32(in,0x20)==4u)) {
        if(og_ld16(out)==6064u&&og_ld16(out+2)==3432u)*(volatile u16 *)(uintptr_t)(out+2)=4040;
    }
#endif
    return result;
}
/* Leaf 0x4105EBC0 (old sites 0x4105EC0C 4K coded 2276 -> 2692, 0x4105EC28 6K coded 3410 ->
 * 4040): same base path; +0x20 == 4 writes (4040, 2276), else (6060, 3410). Callers: 2 BL. */
u64 g10_ebc0(OG_ARGS) {
    u64 p=z63g_page(),in=a0,out=a1;
    u32 ph=p?z63g_phase(p,G10):0;
    u64 result=stock_og_leaf_ebc0(OG_PASS);
    u32 k=ph?og_post_kind(p):0;
    if(!k||!og_apart(in,out))return result;
#ifdef Z63_TARGET_C200
    if((k==2u||k==7u)&&!in8(in)&&in32(in,4)==3u) {
        if(og_ld16(out)==6064u&&og_ld16(out+2)==3432u)*(volatile u16 *)(uintptr_t)(out+2)=4040;
        return result;
    }
#endif
    if((k!=4u&&k!=6u)||!og_leaf_base(in))return result;
    u32 four=in32(in,0x20)==4u;
    if(k==4u&&four&&og_ld16(out)==4040u&&og_ld16(out+2)==2276u)*(volatile u16 *)(uintptr_t)(out+2)=2692;
    else if(k==6u&&!four&&og_ld16(out)==6060u&&og_ld16(out+2)==3410u)*(volatile u16 *)(uintptr_t)(out+2)=4040;
    return result;
}
/* Leaf 0x4105EC38 (old site 0x4105ECEC, 4K active 2268 -> 2688): [x0] byte 0, +0x14 == 1,
 * +0x24 in 3..4, +4 == 3, +0x20 == 4 writes (4032, 2268), then [x1] = 3466 when +0x1C == 1.
 * Callers: 3 BL. */
u64 g10_ec38(OG_ARGS) {
    u64 p=z63g_page(),in=a0,out=a1;
    u32 ph=p?z63g_phase(p,G10):0;
    u64 result=stock_og_leaf_ec38(OG_PASS);
    u32 k=ph?og_post_kind(p):0;
#ifdef Z63_TARGET_C200
    if(!k||!og_apart(in,out)||in8(in)||in32(in,0x14)!=1u)return result;
    if(k==4u&&og_leaf_base(in)&&in32(in,0x20)==4u) {
        if(og_ld16(out+2)==2268u&&og_ld16(out)==(in32(in,0x1c)==1u?3466u:4032u))*(volatile u16 *)(uintptr_t)(out+2)=2688;
    } else if((k==6u||k==2u||k==7u)&&in32(in,4)==3u&&og_ld16(out+2)==3402u&&(og_ld16(out)==6048u||og_ld16(out)==5200u)) {
        *(volatile u16 *)(uintptr_t)(out+2)=4032;
    }
    return result;
#else
    if(k!=4u||!og_apart(in,out)||!og_leaf_base(in)||in32(in,0x20)!=4u)return result;
    if(og_ld16(out+2)==2268u&&og_ld16(out)==(in32(in,0x1c)==1u?3466u:4032u))*(volatile u16 *)(uintptr_t)(out+2)=2688;
    return result;
#endif
}
/* Function 0x4105EE00 (old site 0x4105EF20, size class 7 active rows 3402 -> 4032): [x0] byte 0,
 * +0x14 == 1, +0x24 outside 3..4, +0xC == 4 and the selector 7, where the selector is
 * 0x4105E878(+0x2C, +0x20) when +0x2C != 0 (2 -> 7, 1 -> 2, else the value), else 1 when byte
 * +0x28 != 0, else +0x20; writes (6048, 3402). Callers: 9 BL, 3 B (tail; same adapter). The
 * stock word at 0x4105EF20 is "mov w9,#0xd4a", not a branch, so the design's B-tail form is not
 * used (only B/BL words are replaced at these leaves). */
static u32 og_ee00_path(u64 in) {
    if(in8(in)||in32(in,0x14)!=1u||in32(in,0x24)-3u<=1u||in32(in,0xc)!=4u)return 0;
    u32 a=in32(in,0x2c),b=in32(in,0x20),sel;
    if(a)sel=b==2u?7u:b==1u?2u:b;
    else sel=*(volatile const u8 *)(uintptr_t)(in+0x28)?1u:b;
#ifdef Z63_TARGET_C200
    return (sel==7u||sel==2u)?sel:0u;
#else
    return sel==7u;
#endif
}
u64 g10_ee00(OG_ARGS) {
    u64 p=z63g_page(),in=a0,out=a1;
    u32 ph=p?z63g_phase(p,G10):0;
    u64 result=stock_og_leaf_ee00(OG_PASS);
    u32 k=ph?og_post_kind(p):0;
#ifdef Z63_TARGET_C200
    if((k!=6u&&k!=2u&&k!=7u)||!og_apart(in,out))return result;
    u32 sel=og_ee00_path(in);
    if((k==6u||k==7u)&&sel==7u&&og_ld16(out)==6048u&&og_ld16(out+2)==3402u)*(volatile u16 *)(uintptr_t)(out+2)=4032;
    else if(k==2u&&sel==2u&&og_ld16(out)==5760u&&og_ld16(out+2)==3240u)*(volatile u16 *)(uintptr_t)(out+2)=3840;
    else if((k==2u||k==7u)&&!in8(in)&&in32(in,0x14)==1u&&in32(in,0x24)-3u>1u&&in32(in,0xc)==4u&&
            in32(in,4)==3u&&!in32(in,0x2c)&&in8(in+0x28)) {
        /* Standby LV upgraded to f4==3 by g10_fe_mode: stock sel=1 only handles f4==5/6 and
         * leaves out untouched (0x0). Fill the exact full-3:2 active crop matching recording. */
        u32 sz=in32(in,0x20);
        if(k==2u&&sz==2u){*(volatile u16 *)(uintptr_t)out=5760u;*(volatile u16 *)(uintptr_t)(out+2)=3840u;}
        else if(k==7u&&sz==7u){*(volatile u16 *)(uintptr_t)out=6048u;*(volatile u16 *)(uintptr_t)(out+2)=4032u;}
    }
#else
    if(k!=6u||!og_apart(in,out)||!og_ee00_path(in))return result;
    if(og_ld16(out)==6048u&&og_ld16(out+2)==3402u)*(volatile u16 *)(uintptr_t)(out+2)=4032;
#endif
    return result;
}
#ifdef Z63_TARGET_C200
/* C2.00 size function 0x4105D094 post-fix at BL 0x4105DD90 (memcpy(x19+0x38, sp+0x40, 0xc)):
 * for H.265 4K 3:2 (k==2), rewrites output height 2160 -> 2560 at rec+2 and rec+42, and active
 * oversample crop rows (3402->4032, 3240->3840, top 14->4) on the output struct rec = a0 - 0x38. */
u64 g10_sz_h265_4k(OG_ARGS) {
    u64 p=z63g_page();
    u32 ph=p?z63g_phase(p,G10):0;
    u64 result=stock_og_memcpy(OG_PASS);
    u32 k=(ph&&a0&&(u32)a2==0xcu)?og_post_kind(p):0u;
    if(k!=2u&&k!=7u)return result;
    u64 rec=a0-0x38u;
    u32 rw=og_ld16(rec),rh=og_ld16(rec+2u),rw2=og_ld16(rec+38u),rw3=og_ld16(rec+40u),rh2=og_ld16(rec+42u);
    if(k==2u&&rw==3840u&&(rh==2160u||rh==2560u)&&rw2==3840u&&rw3==3840u&&(rh2==2160u||rh2==2560u)) {
        *(volatile u16 *)(uintptr_t)(rec+2u)=2560u;
        *(volatile u16 *)(uintptr_t)(rec+42u)=2560u;
        if(og_ld16(rec+12u)==6048u&&og_ld16(rec+14u)==3402u&&
           og_ld16(rec+16u)==5760u&&og_ld16(rec+18u)==3240u) {
            *(volatile u16 *)(uintptr_t)(rec+14u)=4032u;
            *(volatile u16 *)(uintptr_t)(rec+18u)=3840u;
            if(og_ld16(rec+22u)==14u)*(volatile u16 *)(uintptr_t)(rec+22u)=4u;
            if(og_ld16(rec+26u)==3402u)*(volatile u16 *)(uintptr_t)(rec+26u)=4032u;
        }
        if(og_ld16(rec+30u)==306u)*(volatile u16 *)(uintptr_t)(rec+30u)=362u;
        if(og_ld16(rec+34u)==14u)*(volatile u16 *)(uintptr_t)(rec+34u)=4u;
        if(og_ld16(rec+50u)==306u)*(volatile u16 *)(uintptr_t)(rec+50u)=362u;
        if(og_ld16(rec+54u)==306u)*(volatile u16 *)(uintptr_t)(rec+54u)=362u;
    } else if(k==7u&&((rw==5376u&&rh==3024u)||(rw==4800u&&rh==3200u))&&
              (rw2==5376u||rw2==4800u)&&(rw3==5376u||rw3==4800u)&&(rh2==3024u||rh2==3200u)) {
        *(volatile u16 *)(uintptr_t)(rec)=4800u;
        *(volatile u16 *)(uintptr_t)(rec+2u)=3200u;
        *(volatile u16 *)(uintptr_t)(rec+38u)=4800u;
        *(volatile u16 *)(uintptr_t)(rec+40u)=4800u;
        *(volatile u16 *)(uintptr_t)(rec+42u)=3200u;
        if(og_ld16(rec+12u)==6048u&&og_ld16(rec+14u)==3402u) {
            *(volatile u16 *)(uintptr_t)(rec+14u)=4032u;
            if(og_ld16(rec+22u)==14u)*(volatile u16 *)(uintptr_t)(rec+22u)=4u;
            if(og_ld16(rec+26u)==3402u)*(volatile u16 *)(uintptr_t)(rec+26u)=4032u;
        }
        if(og_ld16(rec+34u)==14u)*(volatile u16 *)(uintptr_t)(rec+34u)=4u;
    }
    return result;
}
/* C2.00 YUVCMP main/thumb-surface config pre-fix at BL 0x40CC4E60 / 0x40CC56A0 -> 0x40C71E68(ctx, cfg):
 * 0x40C71E68 derives UV_bytes = Y_bytes >> 1 and UV_height = Y_height >> 1 automatically from
 * cfg+32/+40 (Y_bytes) and cfg+48 (Y_height); cfg+50/+52 are crop X/Y offsets (0,0).
 * For H.265 4K 3:2 (k==2), scale BOTH uncompressed Y (strides 5120/3840) AND 50%-compressed Y
 * (strides 5120/4096) across FUN_40cc53e8 (0x1f2 LV), FUN_40cc4950 (0x1f4/poster), FUN_40cc4950
 * 0x1f6 split-frame (h==1088, a1+88==1088 -> 1280), and 1/2-scale MOV thumbnail 1920x{1080,1088}. */
static u32 og_yuv_scale(u64 a1,u32 off_sz,u32 off_s,u32 s10,u32 s8u,u32 s8c,
                        u32 h0,u32 h1,u32 th_full,u32 th_half) {
    u32 s=og_ld16(a1+off_s),sz=z63g_ld32(a1+off_sz);
    if((s==s10||s==s8u)&&(sz==s*h0||sz==s*h1)) {
        *(volatile u32 *)(uintptr_t)(a1+off_sz)=s*th_full;
        return 1u;
    }
    if((s==s10||s==s8c)&&(sz==s*(h0>>1)||sz==s*(h1>>1))) {
        *(volatile u32 *)(uintptr_t)(a1+off_sz)=s*th_half;
        return 1u;
    }
    return 0u;
}
u64 g10_yuvcmp(OG_ARGS) {
    u64 p=z63g_page();
    u32 ph=p?z63g_phase(p,G10):0;
    u32 k=(ph&&a1)?og_post_kind(p):0u;
    if(k==2u) {
        u32 w=og_ld16(a1+46u)&0x7fffu,raw_h=og_ld16(a1+48u),h=raw_h&0x3fffu;
        if(w==3840u&&(h==2160u||h==2176u)) {
            u32 hit=og_yuv_scale(a1,32u,36u,5120u,3840u,4096u,2160u,2176u,2560u,1280u);
            hit|=og_yuv_scale(a1,40u,44u,5120u,3840u,4096u,2160u,2176u,2560u,1280u);
            if(hit)*(volatile u16 *)(uintptr_t)(a1+48u)=(u16)((raw_h&0xc000u)|2560u);
        } else if(w==3840u&&h==1088u&&(z63g_ld32(a1+88u)&0xffffu)==1088u) {
            u32 hit=og_yuv_scale(a1,32u,36u,5120u,3840u,4096u,2160u,2176u,2560u,1280u);
            hit|=og_yuv_scale(a1,40u,44u,5120u,3840u,4096u,2160u,2176u,2560u,1280u);
            if(hit) {
                *(volatile u16 *)(uintptr_t)(a1+48u)=(u16)((raw_h&0xc000u)|1280u);
                *(volatile u32 *)(uintptr_t)(a1+88u)=(z63g_ld32(a1+88u)&0xffff0000u)|1280u;
            }
        } else if(w==1920u&&(h==1080u||h==1088u)) {
            u32 hit=og_yuv_scale(a1,32u,36u,2560u,1920u,2048u,1080u,1088u,1280u,640u);
            hit|=og_yuv_scale(a1,40u,44u,2560u,1920u,2048u,1080u,1088u,1280u,640u);
            if(hit)*(volatile u16 *)(uintptr_t)(a1+48u)=(u16)((raw_h&0xc000u)|1280u);
        }
    } else if(k==7u) {
        u32 sz1=z63g_ld32(a1+32u),s1=og_ld16(a1+36u),sz2=z63g_ld32(a1+40u);
        u32 w_s2=z63g_ld32(a1+44u),raw_h=og_ld16(a1+48u),h=raw_h&0x3fffu;
        if(s1==7168u&&w_s2==((5376u<<16)|7168u)) {
            if(h==3024u&&sz1==0x014ac000u&&sz2==0x00a80000u) {
                *(volatile u32 *)(uintptr_t)(a1+32u)=0x01388000u;
                *(volatile u16 *)(uintptr_t)(a1+36u)=6400u;
                *(volatile u32 *)(uintptr_t)(a1+40u)=0x00960000u;
                *(volatile u32 *)(uintptr_t)(a1+44u)=(4800u<<16)|6144u;
                *(volatile u16 *)(uintptr_t)(a1+48u)=(u16)((raw_h&0xc000u)|3200u);
            } else if(sz1==0x00a80000u&&h==1536u&&sz2==0x01500000u&&
                      z63g_ld32(a1+88u)==0x004005e0u&&z63g_ld32(a1+72u)==0x39c00u&&
                      z63g_ld32(a1+76u)==0x1dc00u&&z63g_ld32(a1+80u)==0x71c00u&&
                      z63g_ld32(a1+84u)==0x39c00u) {
                *(volatile u32 *)(uintptr_t)(a1+72u)=0x31800u;
                *(volatile u32 *)(uintptr_t)(a1+76u)=0x19800u;
                *(volatile u32 *)(uintptr_t)(a1+80u)=0x65900u;
                *(volatile u32 *)(uintptr_t)(a1+84u)=0x33900u;
                *(volatile u32 *)(uintptr_t)(a1+88u)=0x00400640u;
                *(volatile u32 *)(uintptr_t)(a1+32u)=0x00960000u;
                *(volatile u16 *)(uintptr_t)(a1+36u)=6144u;
                *(volatile u32 *)(uintptr_t)(a1+40u)=0x01388000u;
                *(volatile u32 *)(uintptr_t)(a1+44u)=(4800u<<16)|6400u;
                *(volatile u16 *)(uintptr_t)(a1+48u)=(u16)((raw_h&0xc000u)|1600u);
            } else if(sz1==0x00a80000u&&h==3024u&&sz2==0x014ac000u) {
                *(volatile u32 *)(uintptr_t)(a1+32u)=0x00960000u;
                *(volatile u16 *)(uintptr_t)(a1+36u)=6144u;
                *(volatile u32 *)(uintptr_t)(a1+40u)=0x01388000u;
                *(volatile u32 *)(uintptr_t)(a1+44u)=(4800u<<16)|6400u;
                *(volatile u16 *)(uintptr_t)(a1+48u)=(u16)((raw_h&0xc000u)|3200u);
            }
        }
    }
    return stock_og_yuvcmp(OG_PASS);
}
/* C2.00 MOV poster-frame YUVCMP setup pre-fix at BL 0x40E5AD44 -> 0x40CC493C(fmt, size_idx, flag, mode):
 * 0x40E5ACE8 compares height==2160/3024 to choose size_idx=2 (4K) / 0 (5.4K); for 3840x2560 or
 * 4800x3200 it falls through to default size_idx=3 (FHD). Redirect 3->2 (k==2) or 3->0 (k==7). */
u64 g10_poster(OG_ARGS) {
    u64 p=z63g_page();
    u32 ph=p?z63g_phase(p,G10):0;
    if(ph&&a1==3u&&a3==2u) {
        u32 k=og_post_kind(p);
        if(k==2u)a1=2u;
        else if(k==7u)a1=0u;
    }
    return stock_og_poster(OG_PASS);
}
/* C2.00 size-index lookup 0x4105A230 (8 sites): return (3840,2560) for idx 2 (k==2) and
 * (4800,3200) for idx 7 (k==7). */
static const u16 og_dim_h265_4k[2]={3840u,2560u};
static const u16 og_dim_h265_48k[2]={4800u,3200u};
u64 g10_sz_idx(OG_ARGS) {
    u64 p=z63g_page();
    u32 ph=p?z63g_phase(p,G10):0;
    u64 result=stock_og_sz_idx(OG_PASS);
    u32 k=ph?og_post_kind(p):0u;
    if(k==2u&&(u32)a0==2u)return (u64)(uintptr_t)og_dim_h265_4k;
    if(k==7u&&(u32)a0==7u)return (u64)(uintptr_t)og_dim_h265_48k;
    return result;
}
/* C2.00 ISP input plane dims 0x4105E614 (5 sites) & 0x4105E658 (2 sites): rewrite (6064,3432) ->
 * (6064,4040) for H.265 4K 3:2 (k==2) and 4.8K 3:2 (k==7) so ISP reads full 3:2 height instead of
 * 16:9-cropped height stretched to 3:2. */
u64 g10_e614(OG_ARGS) {
    u64 p=z63g_page(),in=a0,out=a1;
    u32 ph=p?z63g_phase(p,G10):0;
    u32 f8=in?in32(in,8):1u,f4=in?in32(in,4):0u;
    u64 result=stock_og_e614(OG_PASS);
    u32 k=ph?og_post_kind(p):0u;
    if((k!=2u&&k!=7u)||!og_apart(in,out))return result;
    if((!f8&&f4==3u)||(f8&&f4==0xeu)) {
        if(og_ld16(out)==6064u&&og_ld16(out+2)==3432u)*(volatile u16 *)(uintptr_t)(out+2)=4040u;
    }
    return result;
}
u64 g10_e658(OG_ARGS) {
    u64 p=z63g_page(),in=a0,out=a1;
    u32 ph=p?z63g_phase(p,G10):0;
    u32 ok=in&&in32(in,4)==3u;
    u64 result=stock_og_e658(OG_PASS);
    u32 k=ph?og_post_kind(p):0u;
    if((k!=2u&&k!=7u)||!ok||!og_apart(in,out))return result;
    if(og_ld16(out)==6064u&&og_ld16(out+2)==3432u)*(volatile u16 *)(uintptr_t)(out+2)=4040u;
    return result;
}
/* C2.00 H.265/H.264 61-entry encoder mode lookup 0x402FBE64 (4 sites): rewrite 3840x2160 ->
 * 3840x2560 (k==2) and 5376x3024 -> 4800x3200 (k==7). */
u64 g10_enc_tbl(OG_ARGS) {
    u64 p=z63g_page(),in=a0,out=a1;
    u32 ph=p?z63g_phase(p,G10):0;
    u32 codec=in?in32(in,0):0u,depth=in?in32(in,4):9u,res=in?in32(in,8):9u,fps=in?in32(in,12):0u;
    u64 result=stock_og_enc_tbl(OG_PASS);
    u32 k=ph?og_post_kind(p):0u;
    if(!out||codec!=1u)return result;
    if(k==7u&&depth==1u&&res==0u&&fps>=6u&&fps<=8u) {
        if(z63g_ld32(out+4u)==((5376u<<16)|10u)&&z63g_ld32(out+8u)==3024u) {
            *(volatile u32 *)(uintptr_t)(out+4u)=(4800u<<16)|10u;
            *(volatile u32 *)(uintptr_t)(out+8u)=3200u;
        }
    } else if(k==2u&&depth<2u&&res==2u&&fps>=4u&&fps<=8u) {
        if(z63g_ld32(out+8u)==2160u)*(volatile u32 *)(uintptr_t)(out+8u)=2560u;
    }
    return result;
}
/* C2.00 TENC pool 0x50 reservation pre-fix at BL 0x40E705AC -> 0x410465B0(cfg, count):
 * (1) Caller hardcodes w1=5; for H.265 4K 3:2 (k==2) with slot=0xC70000, pass w1=4 so
 *     4 * 0xC70000 = 0x31C0000 <= 0x31C0400 pool.
 * (2) Switching 16:9 <-> 3:2 while already in Movie mode (mode==2) leaves live pool 0x50 at
 *     0xA032494A8 initialized with the previous stride; when pool 0x50 has 0 active allocations
 *     (internal list 0xA0324F2B8 self-linked, outer list count 0xA0324F2F8 == 0, flag == 0),
 *     destroy and re-init pool 0x50 with the live base and current stride/slots. */
#define OG_HV_FLAG      0xa0414c5a3ull
#define OG_HV_MODE      0xa0414c470ull
#define OG_HV_SLOT_W    0xa02b5aff0ull
#define OG_POOL50       0xa032494a8ull
#define OG_POOL50_INUSE (OG_POOL50+0x5e10u)
#define OG_POOL50_META  (OG_POOL50+0x5e38u)
#define OG_POOL50_MODE  (OG_POOL50+0x5e3cu)
#define OG_POOL50_OCNT  (OG_POOL50+0x5e50u)
#define OG_POOL50_LLOCK (OG_POOL50+0x5ec0u)
static __attribute__((noinline)) void og_pool50_reinit(u32 k2) {
    u64 p50=OG_POOL50;
    u32 want_stride=k2?0x00c70000u:0x009f3400u;
    u64 base=z63g_ld64(p50);
    if(base&&!in8(OG_HV_FLAG)&&!in8(p50+0x5ec0u)&&z63g_ld32(OG_HV_MODE)==2u&&
       z63g_ld32(p50+0x5e3cu)==1u&&z63g_ld32(p50+0xcu)!=want_stride&&
       z63g_ld64(p50+0x5e10u)==p50+0x5e10u&&z63g_ld32(p50+0x5e50u)==0u) {
        u32 cfg[8]={
            z63g_ld32(p50+0x5e38u),
            k2?0x031c0000u:0x031c0400u,
            want_stride,
            k2?4u:5u,
            (u32)base,(u32)(base>>32),
            1u,z63g_ld32(p50+0x10u)
        };
        if(stock_og_pool_destroy(0x50u,0,0,0,0,0,0,0)&1u) {
            (void)stock_og_pool_init((u64)(uintptr_t)cfg,0x50u,0,0,0,0,0,0);
        }
    }
}
u64 g10_hv_resv(OG_ARGS) {
    u64 p=z63g_page();
    if(p&&og_act_enter(p)) {
        if(a0&&(u32)a1==5u&&z63g_ld32(a0+0x39cu)!=5u) {
            u32 k2=og_post_kind(p)==2u;
            og_pool50_reinit(k2);
            if(k2&&z63g_ld32(OG_HV_SLOT_W)==0x00c70000u&&z63g_ld32(OG_POOL50+0xcu)==0x00c70000u)a1=4u;
        }
        og_act_leave(p);
    } else if(a0&&(u32)a1==5u&&z63g_ld32(OG_POOL50+0xcu)==0x00c70000u) {
        og_pool50_reinit(0u);
    }
    return stock_og_hv_resv(OG_PASS);
}
/* C2.00 movie sensor-mode selector tail at B 0x4105B65C -> 0x4105E24C(cfg):
 * In H.265 Open Gate standby LV ([cfg+0xc]!=0, FX area [cfg+0x388]==4), stock returns
 * 1/3 vertical-binned 16:9 modes (3 for 4K, 2 for 5.4K/4.8K -> 6064x1140). Upgrade them
 * to the full 6K modes (6 for 4K, 5 for 4.8K -> 6064x4040) so standby preview runs the
 * exact same true 3:2 pipeline as recording (just like N-RAW 6K standby LV). */
u64 g10_lv_mode(OG_ARGS) {
    u64 p=z63g_page(),cfg=a0;
    u32 ph=p?z63g_phase(p,G10):0;
    u64 result=stock_og_lv_mode(OG_PASS);
    u32 k=ph?og_post_kind(p):0u;
    if((k==2u||k==7u)&&cfg&&in32(cfg,0x388u)==4u&&in8(cfg+0xcu)) {
        u32 ft=in32(cfg,0x39cu),sz=in32(cfg,0x38cu);
        if(k==2u&&(u32)result==3u&&(ft==2u||ft==3u)&&sz==2u&&!in32(cfg,0x378u))return 6u;
        if(k==7u&&(u32)result==2u&&ft==3u&&sz==7u)return 5u;
    }
    return result;
}
/* C2.00 ISP front-end mode selector at BL 0x40F76E98 / 0x40F79200 -> 0x4105E40C(in):
 * Companion to g10_lv_mode: in H.265 Open Gate standby LV ([in+0x2c]!=0, FX [in+0x1c]==4),
 * stock returns 5 (6064x1140) instead of 3 (6064x3432 -> 6064x4040). Upgrade 5 -> 3 so
 * sens.lv_geom, d980, and all ISP front-end tables stay 100% lockstep with sensor 6064x4040. */
u64 g10_fe_mode(OG_ARGS) {
    u64 p=z63g_page(),in=a0;
    u32 ph=p?z63g_phase(p,G10):0;
    u64 result=stock_og_fe_mode(OG_PASS);
    u32 k=ph?og_post_kind(p):0u;
    if((k==2u||k==7u)&&in&&(u32)result==5u&&in32(in,0x1cu)==4u&&in8(in+0x2cu)) {
        u32 sz=in32(in,0x24u);
        if((k==2u&&sz==2u&&!in32(in,0x3cu))||(k==7u&&sz==7u))return 3u;
    }
    return result;
}
#endif
/* 2.4 classifier 0x41175E5C (old site 0x41175F48 "mov w0,#0xa" -> 8 for either size): the jump
 * table 0xA02BC8FF4 sends type [x0] == 5 to 0x41175EF0, which returns 10 exactly when
 * ([x0+4] - 4) >= 3 unsigned (the only branch to 0x41175F48). 17 BL call sites; the result 10 of
 * that path becomes 8 when open gate is on. The stock word is "mov w0,#0xa" (not a branch), so
 * the design's preferred B-tail form is not used; this is its Option A. */
u64 g10_cls(OG_ARGS) {
    u64 p=z63g_page(),in=a0;
    u32 ph=p?z63g_phase(p,G10):0;
    u64 result=stock_og_classify(OG_PASS);
    u32 k=ph?og_post_kind(p):0;
#ifdef Z63_TARGET_C200
    if((k!=4u&&k!=6u&&k!=2u&&k!=7u)||!in||(u32)result!=10u)return result;
#else
    if((k!=4u&&k!=6u)||!in||(u32)result!=10u)return result;
#endif
    if(in32(in,0)!=5u||in32(in,4)-4u<3u)return result;
    return 8u;                      /* as "mov w0,#8": upper half zero */
}
