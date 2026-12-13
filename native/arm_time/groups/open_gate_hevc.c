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
/* G10, experimental H.265 3:2 stage only (built with -DZ63_OG_HEVC; included by open_gate.c after
 * the parts). The records' own adapters; the extensions of G10's existing adapters are in the
 * part files under the same switch. The decision rule is in open_gate_hevc.h. Every adapter
 * replaces a stock B or BL (or the one NCTG getter pointer word) and calls the function that word
 * called. Declared by z63patch/gate_groups/open_gate_hevc.py. */

u64 stock_hv_resv(u64,u64,u64,u64,u64,u64,u64,u64);       /* 0x41046A6C id 0x50 reservation (cfg, count) */
u64 stock_hv_pair(u64,u64,u64,u64,u64,u64,u64,u64);       /* 0x4105A6EC class -> (w, h) pair pointer */
u64 stock_hv_writer(u64,u64,u64,u64,u64,u64,u64,u64);     /* 0x40C71E68 encoder table writer */
u64 stock_hv_stop(u64,u64,u64,u64,u64,u64,u64,u64);       /* 0x40CC493C stop-path builder entry (w0..w3) */
u64 stock_hv_ead0(u64,u64,u64,u64,u64,u64,u64,u64);       /* 0x4105EAD0 readout pair (tables 0x790A / 0x7962) */
u64 stock_hv_eb14(u64,u64,u64,u64,u64,u64,u64,u64);       /* 0x4105EB14 readout pair (table 0x7936) */
u64 stock_hv_rate(u64,u64,u64,u64,u64,u64,u64,u64);       /* 0x402FBE64 rate-row selector (key, dst) */
u64 stock_hv_nctg_101(u64,u64,u64,u64,u64,u64,u64,u64);   /* 0x40707244 NCTG tag 0x101 getter */
#ifdef Z63_OG_HEVCL
u64 stock_hv_nctg_w(u64,u64,u64,u64,u64,u64,u64,u64);     /* 0x40706F18 NCTG width getter */
#endif

/* ---- the reservation: BL 0x40E705BC -> 0x41046A6C(x0 = cfg, w1 = count), its only caller ----
 * Stock: no-op returning 1 while the flag byte is set; else the mode-2 record 0xA02B5FC78
 * ([[0xA041500C0] + 0x280]) gives the slot (+8, word 0xA02B5FC80, stock 0x9F3400), units =
 * ([cfg+0x3A4] == 5 ? 5 : 1), and the request {base [0xA04150358], slot * units * count, slot *
 * units, count} goes to the pool (handle to 0xA04150650, flag set on success).
 * The adapter (G10 LIVE or DRAINING; PASS calls stock with the caller's registers):
 *  - flag set: the stock no-op; the held session keeps its decision;
 *  - otherwise the latch and token are cleared first (state, before any stock reservation);
 *  - the four-slot form only when every input says this is the stored H.265 3:2 choice: G10 and
 *    G2 LIVE, no N-RAW open-gate latch, w1 == 5, mode word 2, the record and its slot word stock,
 *    units 1, file type H.265 8-bit, size UHD, rate 6..8 and the stored binding for that rate.
 *    Then, inside the G10 fix hold: the slot word 0xBB5600 for the call only, count 4, the stock
 *    call, the slot word back to stock, and the latch only if stock admitted exactly {stock base,
 *    0x2ED5800, 0xBB5600, 4} under the handle it stored. The base and the record's total are
 *    never written. */
#define HV_TABLE2       0xa041500c0ull         /* mode-2 layout table pointer */
#define HV_REC50        0xa02b5fc78ull         /* id 0x50 record of the mode-2 table (+0x280) */
#define HV_SLOT_WORD    (HV_REC50+8u)
#define HV_SLOT_STOCK   0x009f3400u
#define HV_SLOT_OPEN    0x00c70000u
#define HV_COUNT_STOCK  5u
#define HV_COUNT_OPEN   4u
#define HV_BASE_WORD    0xa04150358ull         /* id 0x50 base (written by the mode-2 layout walk) */
#define HV_POOL50       0xa032dda70ull         /* pool table 0xA032DB770 + 0x50 * 0x70 */
#define HV_POOL_OBJECT 0xa0324d4a8ull
u64 stock_pool_destroy(u64,u64,u64,u64,u64,u64,u64,u64);
u64 stock_pool_init(u64,u64,u64,u64,u64,u64,u64,u64);
static __attribute__((noinline)) void og_pool50_reinit(u32 k2) {
    u64 p50=HV_POOL_OBJECT;
    u32 want_stride=k2?0x00c70000u:0x009f3400u;
    u32 want_total=k2?0x031c0000u:0x031c0400u;
    u64 base=z63g_ld64(p50);
    /* "+8" is the pool's own stride x slots word. Checking the stride alone was not enough:
     * after the first Open Gate session the stride is already 0xC70000 while the slots are
     * still the stock 5, so the stride test said "nothing to do", the pool kept
     * 5 x 0xC70000 = 0x3E30000 against a 0x31C0400 pool, and the next reservation overflowed.
     * Compare the product as well, so a pool whose stride and slots disagree is rebuilt. */
    if(base&&!in8(HV_FLAG)&&!in8(p50+0x5ec0u)&&z63g_ld32(HV_MODE)==2u&&
       z63g_ld32(p50+0x5e3cu)==1u&&
       (z63g_ld32(p50+0xcu)!=want_stride||z63g_ld32(p50+0x8u)!=want_total)&&
       z63g_ld64(p50+0x5e10u)==p50+0x5e10u&&z63g_ld32(p50+0x5e50u)==0u) {
        u32 cfg[8]={
            z63g_ld32(p50+0x5e38u),
            want_total,
            want_stride,
            k2?4u:5u,
            (u32)base,(u32)(base>>32),
            1u,z63g_ld32(p50+0x10u)
        };
        if(stock_pool_destroy(0x50u,0,0,0,0,0,0,0)&1u) {
            (void)stock_pool_init((u64)(uintptr_t)cfg,0x50u,0,0,0,0,0,0);
        }
    }
}

static u32 hv_node_ok(u32 h) {
    if(((h>>16)&0xffu)!=0x50u||(h&0xffffu)>=10u)return 0;
    u64 n=z63g_ld64(HV_POOL50+8u+8u*(h&0xffffu));
    if(!n||z63g_ld32(n)!=h)return 0;
    return z63g_ld64(n+8u)==z63g_ld64(HV_BASE_WORD)&&z63g_ld32(n+0x10u)==HV_SLOT_OPEN*HV_COUNT_OPEN&&
           z63g_ld32(n+0x18u)==HV_SLOT_OPEN&&z63g_ld32(n+0x1cu)==HV_COUNT_OPEN;
}
#ifdef Z63_OG_HEVCL
#define HV_REC49_AT     0x248u                 /* id 0x49 record of the mode-2 table */
#define HV_REC49        0xa02b5fb38ull
#define HV_SURFACE_MIN  0x00e10000u
#endif
static void hv_clear(u64 p) {
    if(og_st(p)[HV_LATCH])og_put8(p,HV_LATCH,0);
    if(hv_tok(p))og_put32(p,HV_TOKEN,0);
}
static u32 hv_wanted(u64 p,u64 cfg,u32 count) {
    if(z63g_phase(p,G10)!=Z63_LIVE||z63g_phase(p,Z63S_G2)!=Z63_LIVE||og_st(p)[OG_KIND])return 0;
    /* The count must be the stock 5 on the FIRST entry, and it is 4 on every later one: the
     * pool keeps the Open Gate stride after the view session ends (og_unsync runs only when the
     * whole Open Gate mode is left, not when LiveView is re-entered), so the framework's own
     * reservation call arrives with count 4 while the stride is already 0xC70000.
     * Demanding 5 every time made the adapter sit out every re-entry: the pool was left at
     * stride 0xC70000 with the stock 5 slots, 5 x 0xC70000 = 0x3E30000 overflows the
     * 0x31C0400 pool, the reservation failed, and the ACT it had taken never came back, so
     * og_replan_ok refused every re-plan from then on and the screen stayed black until the
     * battery was pulled. Accepting 4 as well is what C2.00's adapter does: it rewrites a1 to 4
     * whenever the Open Gate kind holds, without requiring the incoming count to be 5. */
    if((count!=HV_COUNT_STOCK&&count!=HV_COUNT_OPEN)||!cfg||z63g_ld32(HV_MODE)!=2u)return 0;
    if(z63g_ld64(z63g_ld64(HV_TABLE2)+0x280u)!=HV_REC50||(z63g_ld32(HV_SLOT_WORD)!=HV_SLOT_STOCK&&z63g_ld32(HV_SLOT_WORD)!=HV_SLOT_OPEN))return 0;
    if(z63g_ld32(cfg+0x3a4u)==5u)return 0;                       /* units 5: not this ring */
    if(hv_slots()>=Z63_OG_HEVC_NONE)return 0;
#ifdef Z63_OG_HEVCL
    /* the two-class stage: the class of the slots (hv_slot_class), and for the large class the coming
     * id 0x49 reservation (encoder input surfaces; BL 0x40E7086C runs after this one in each view
     * session, so its record is read, not a held node) must be the stock mode-2 record with a slot
     * that holds a 4800 x 3200 10-bit surface by the stock footprint rule: compressed stride
     * align512(1.25 x 4800) = 0x1800, luma 0x1800 x 3200 / 2 = 0x960000, chroma half of it,
     * 0xE10000 in all (stock slot 0xFC0000). Returns the class, 0 for none. */
    u32 c=hv_slot_class();
    if(c==HV_CLASS_LARGE) {
        u64 r=z63g_ld64(z63g_ld64(HV_TABLE2)+HV_REC49_AT);
        if(r!=HV_REC49||z63g_ld32(r+8u)<HV_SURFACE_MIN)return 0;
    }
    return hv_word_chosen(z63g_acq32(Z63S_WORD))?c:0u;
#else
    return hv_word_chosen(z63g_acq32(Z63S_WORD));
#endif
}
u64 g10_hv_resv(OG_ARGS) {
    u64 p=z63g_page();
    u32 ph=p?z63g_phase(p,G10):0;
    if(hv_ld8(HV_FLAG))return stock_hv_resv(OG_PASS);
    if(!ph){og_pool50_reinit(0u);return stock_hv_resv(OG_PASS);}
    hv_clear(p);
    z63g_dmb();
    /* C2.00's adapter decides from the PLAN KIND and nothing else. The gate used to be hv_wanted()
     * alone, and hv_wanted() demands !OG_KIND: now that H.265 3:2 is a real plan kind that test can
     * never pass, so the adapter fell through to og_pool50_reinit(0) and left the live pool on the
     * stock five-slot ring while og_sync_tables had already put the TENC record to 0xC70000 x 4 --
     * 5 x 0xC70000 = 0x3E30000 against a 0x31C0000 pool. The plan kind short-circuits it; hv_wanted
     * still gates the preview window, where no kind is latched yet. */
    u32 k=og_plan_kind(p);
    u32 c=(k==2u||k==7u)?(k==7u?2u:1u):hv_wanted(p,a0,(u32)a1);
    if(!c){og_pool50_reinit(0u);return stock_hv_resv(OG_PASS);}
    if(!og_fix_enter(p))return stock_hv_resv(OG_PASS);
    og_pool50_reinit(1u);
    if(z63g_ld32(HV_POOL_OBJECT+0xcu)!=HV_SLOT_OPEN){og_fix_leave(p);return stock_hv_resv(OG_PASS);}
    u32 saved_slot=z63g_ld32(HV_SLOT_WORD);
    *(volatile u32 *)(uintptr_t)HV_SLOT_WORD=HV_SLOT_OPEN;
    z63g_dmb();
    u64 r=stock_hv_resv(a0,HV_COUNT_OPEN,a2,a3,a4,a5,a6,a7);
    *(volatile u32 *)(uintptr_t)HV_SLOT_WORD=saved_slot;
    z63g_dmb();
    u32 h=z63g_ld32(HV_HANDLE);
    if((r&1u)&&hv_ld8(HV_FLAG)==1u&&h&&hv_node_ok(h)) {
        og_put32(p,HV_TOKEN,h);
        z63g_dmb();
#ifdef Z63_OG_HEVCL
        og_put8(p,HV_LATCH,c);                   /* the class: 1 the 4K class, 2 the large class */
#else
        og_put8(p,HV_LATCH,1);
#endif
    }
    og_fix_leave(p);
    return r;
}

/* ---- class pair 0x4105A6EC(w0 = class) -> &table[class] ({w, h} u16): 7 BL and the tail B
 * 0x40412770. Class 2 (3840 x 2160) gives {3840, 2560} from this group's asset in the session. */
#define HV_ASSET __attribute__((section(".z63asset.401f0000"),used))
HV_ASSET static const u16 hv_pair[2]={0xf00u,0xa00u};
#ifdef Z63_OG_HEVCL
/* The two-class stage: class 2 only in a 4K-class session; class 7 (5376 x 3024, entry 0xA02BC4F10)
 * gives {4800, 3200} in a large-class session. */
HV_ASSET static const u16 hv_pair_large[2]={0x12c0u,0xc80u};
u64 g10_hv_pair(OG_ARGS) {
    u64 p=z63g_page();
    u64 r=stock_hv_pair(OG_PASS);
    if((u32)a0==2u&&HV_ON4(p))return (u64)(uintptr_t)hv_pair;
    if((u32)a0==7u&&hv_on_cls(p,HV_CLASS_LARGE))return (u64)(uintptr_t)hv_pair_large;
    return r;
}
#else
u64 g10_hv_pair(OG_ARGS) {
    u64 p=z63g_page();
    u64 r=stock_hv_pair(OG_PASS);
    if((u32)a0!=2u||!hv_on(p))return r;
    return (u64)(uintptr_t)hv_pair;
}
#endif

/* ---- encoder table writer 0x40C71E68(x0, x1 = descriptor): two callers. The descriptor is the
 * writer's input; it is changed before the call, only from the stock UHD values:
 *  registration BL 0x40CC56A0: +0x30 height 0x870, +0x24 width 0xF00, +0x20 size 0x7E9000 ->
 *    0xA00, size 0x960000, +0x28 0x500000;
 *  builder BL 0x40CC4E60: +0x30 0x870 or 0x880, +0x20 0x440000 or 0x550000, +0x28 one of
 *    0xA8C000, 0xAA0000, 0x7E9000, 0x7F8000 -> 0xA00, 0x500000 / 0x640000, 0xC80000 / 0x960000. */
#ifdef Z63_OG_HEVCL
/* The two-class stage, large class (hv_on_cls 2; the 4K-class forms below act only in a 4K-class
 * session): the stock 5.4K 10-bit (class 0) descriptors, 4800 x 3200 instead of 5376 x 3024. Two
 * strides, by the stock rules for 10-bit (equal at 5376, so the 5.4K 10-bit values do not tell them
 * apart; the 8-bit values 0x1600 / 0x1500 do): the compressed stride c = align512(1.25 x width)
 * (0x1C00 at 5376; 0x2600 for 8K, data 0x42B6B740) and the uncompressed stride u = 4 x width / 3
 * (0x1C00 at 5376). For 4800: c 0x1800, u 0x1900. Rows 3200 (a multiple of 64), split rows 0x640.
 *  registration BL 0x40CC56A0 (class 0 block 0x40CC54E0, 10-bit): +0x30 rows 0xBD0, +0x24 u 0x1C00,
 *    +0x20 u x rows 0x14AC000, +0x28 c x split 0xA80000, +0x2C width << 16 | c 0x15001C00 -> 0xC80,
 *    0x1900, 0x1388000, 0x960000, 0x12C01800;
 *  builder BL 0x40CC4E60, record start (the split path 0x40CC4A70, 10-bit): +0x20 c x split
 *    0xA80000, +0x24 c 0x1C00, +0x28 u x 2 split 0x1500000, +0x2C width << 16 | u 0x15001C00, +0x30
 *    split 0x600, +0x48 / +0x4C c x 0x21 / 0x11, +0x50 / +0x54 u x 0x41 / 0x21 (tail 0x40CC4C44),
 *    +0x58 0x40 << 16 | floor32(rows / 2 + 15) 0x4005E0 -> 0x960000, 0x1800, 0x1388000, 0x12C01900,
 *    0x640, 0x1800 x 0x21 / 0x11, 0x1900 x 0x41 / 0x21, 0x400640;
 *  builder BL 0x40CC4E60, stop (class-0 block 0x40CC4B3C, data 0x42B6B6F0): +0x20 c x split
 *    0xA80000, +0x24 c 0x1C00, +0x28 u x rows 0x14AC000, +0x2C width << 16 | u 0x15001C00, +0x30 rows
 *    0xBD0 -> 0x960000, 0x1800, 0x1388000, 0x12C01900, 0xC80. */
#define HVL_C           0x1800u
#define HVL_U           0x1900u
#define HVL_ROWS        0xc80u
#define HVL_SPLIT       0x640u
#define HVL_WU          0x12c01900u
#define HVL_WC          0x12c01800u
static void hvl_put32(u64 a,u32 v){*(volatile u32 *)(uintptr_t)a=v;}
#endif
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
static void hv_yuv_fix(u64 a1) {
    if(a1) {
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
    }
}

u64 g10_hv_reg(OG_ARGS) {
    u64 p=z63g_page();
#ifdef Z63_OG_HEVCL
    if(a1&&hv_on_cls(p,HV_CLASS_LARGE)&&og_ld16(a1+0x30u)==0xbd0u&&og_ld16(a1+0x24u)==0x1c00u&&
       z63g_ld32(a1+0x20u)==0x14ac000u&&z63g_ld32(a1+0x28u)==0xa80000u&&z63g_ld32(a1+0x2cu)==0x15001c00u) {
        hvl_put32(a1+0x20u,HVL_U*HVL_ROWS);
        hvl_put32(a1+0x28u,HVL_C*HVL_SPLIT);
        hvl_put32(a1+0x2cu,HVL_WC);
        *(volatile u16 *)(uintptr_t)(a1+0x24u)=(u16)HVL_U;
        *(volatile u16 *)(uintptr_t)(a1+0x30u)=(u16)HVL_ROWS;
        return stock_hv_writer(OG_PASS);
    }
#endif
    if(HV_ON4(p))hv_yuv_fix(a1);
    return stock_hv_writer(OG_PASS);
}
u64 g10_hv_bld(OG_ARGS) {
    u64 p=z63g_page();
#ifdef Z63_OG_HEVCL
    if(a1&&hv_on_cls(p,HV_CLASS_LARGE)&&z63g_ld32(a1+0x20u)==0xa80000u&&og_ld16(a1+0x24u)==0x1c00u&&
       z63g_ld32(a1+0x2cu)==0x15001c00u) {
        u32 h=z63g_ld32(a1+0x30u),d=z63g_ld32(a1+0x28u);
        if(h==0x600u&&d==0x1500000u&&z63g_ld32(a1+0x58u)==0x4005e0u&&z63g_ld32(a1+0x48u)==0x1c00u*0x21u&&
           z63g_ld32(a1+0x4cu)==0x1c00u*0x11u&&z63g_ld32(a1+0x50u)==0x1c00u*0x41u&&z63g_ld32(a1+0x54u)==0x1c00u*0x21u) {
            hvl_put32(a1+0x48u,HVL_C*0x21u);
            hvl_put32(a1+0x4cu,HVL_C*0x11u);
            hvl_put32(a1+0x50u,HVL_U*0x41u);
            hvl_put32(a1+0x54u,HVL_U*0x21u);
            hvl_put32(a1+0x58u,0x400000u|HVL_SPLIT);
            hvl_put32(a1+0x30u,HVL_SPLIT);
        } else if(!(h==0xbd0u&&d==0x14ac000u))return stock_hv_writer(OG_PASS);
        else hvl_put32(a1+0x30u,HVL_ROWS);
        hvl_put32(a1+0x20u,HVL_C*HVL_SPLIT);
        hvl_put32(a1+0x28u,HVL_U*HVL_ROWS);
        hvl_put32(a1+0x2cu,HVL_WU);
        *(volatile u16 *)(uintptr_t)(a1+0x24u)=(u16)HVL_C;
        return stock_hv_writer(OG_PASS);
    }
#endif
    if(HV_ON4(p))hv_yuv_fix(a1);
    return stock_hv_writer(OG_PASS);
}

/* ---- stop path: BL 0x40E5AD54 -> 0x40CC493C(w0 = [x23+4], w1 = class, w2 = 0, w3 = 2) ----
 * The class comes from the surface height [x23+0x12] (0x870 -> 2, 0xBD0 -> 0, 0x10E0 -> 1, any
 * other -> 3). x23 is the function's argument (mov x23,x0 at 0x40E5AC9C, its only write before the
 * call; callee-saved across the two calls in between). The asm entry loads P first and passes x23
 * as the fifth argument; the C part keeps the caller's w0..w3 and changes only w1, 3 -> 2, for
 * the session's 2560-row surface (w0 must equal [x23+4], as the caller loaded it). The callee
 * reads w0..w3 only. */
__attribute__((used,noinline)) u64 g10_hv_stop_c(u64 a0,u64 a1,u64 a2,u64 a3,u64 surface) {
    u64 p=z63g_page();
#ifdef Z63_OG_HEVCL
    /* the two-class stage: the large class's 3200-row surface -> class 0 (as 0xBD0, the 5.4K class) */
    if((u32)a1==3u&&surface&&hv_on_cls(p,HV_CLASS_LARGE)&&z63g_ld32(surface+4u)==(u32)a0&&og_ld16(surface+0x12u)==0xc80u)a1=0u;
#endif
    if((u32)a1==3u&&surface&&HV_ON4(p)&&z63g_ld32(surface+4u)==(u32)a0&&og_ld16(surface+0x12u)==0xa00u)a1=2u;
    return stock_hv_stop(a0,a1,a2,a3,0,0,0,0);
}
__asm__(
".text\n"
".p2align 2\n"
".global g10_hv_stop\n"
".type g10_hv_stop,%function\n"
"g10_hv_stop:\n"
OG_LOAD_P
"  mov x4,x23\n"
"  b g10_hv_stop_c\n"
".size g10_hv_stop,.-g10_hv_stop\n"
);

/* ---- readout leaves (the RAM tables' entry {6064, 3432} that open gate's tables move; here the
 * output after the leaf, never the table) ----
 *  0x4105EAD0(x0, x1 = out): table 0xA02BC7962 when [x0+8] == 0, else 0xA02BC790A, index [x0+4]:
 *    entry 3 of 0x7962 and entry 14 of 0x790A are {6064, 3432}. Callers: 5 BL.
 *  0x4105EB14(x0, x1): table 0xA02BC7936, index [x0+4]: entry 3. Callers: 2 BL.
 *  (0x4105EB40's fall-back reads 0x7962 entry 3: G10's g10_eb40, extended under the switch.) */
static u32 hv_apart(u64 in,u64 out){return in&&out&&(out+4u<=in||out>=in+0x28u);}
static void hv_rows(u64 out) {
    if(og_ld16(out)==6064u&&og_ld16(out+2u)==3432u)*(volatile u16 *)(uintptr_t)(out+2u)=4040;
}
u64 g10_hv_ead0(OG_ARGS) {
    u64 p=z63g_page(),in=a0,out=a1;
    u32 sel=in?z63g_ld32(in+8u):1u,idx=in?z63g_ld32(in+4u):0u;    /* read before the call */
    u64 r=stock_hv_ead0(OG_PASS);
    if(hv_apart(in,out)&&(sel?idx==14u:idx==3u)&&hv_on(p))hv_rows(out);
    return r;
}
u64 g10_hv_eb14(OG_ARGS) {
    u64 p=z63g_page(),in=a0,out=a1;
    u32 idx=in?z63g_ld32(in+4u):0u;
    u64 r=stock_hv_eb14(OG_PASS);
    if(hv_apart(in,out)&&idx==3u&&hv_on(p))hv_rows(out);
    return r;
}

/* ---- rate rows: the selector 0x402FBE64(x0 = key {a, b, c, d}, x1 = dst) copies row k of
 * 0x42AC02FC (36 B) to dst. Key {1, 0, 2, rate} (jump table 0x42AC02F8 [2] = 29 -> 0x402FBF48)
 * gives k = 19 + rate: rows 25..27 for 29.97/25/23.976p UHD 8-bit, height +8 0x870. Callers:
 * BL 0x402FCD78, 0x402FD5AC, 0x402FFE0C and the tail B 0x402FB934. The copy's height becomes
 * 0xA00 in the session. The key is read before the call (dst may overlap nothing of it). */
u64 g10_hv_rate(OG_ARGS) {
    u64 p=z63g_page(),key=a0,dst=a1;
    u32 k0=key?z63g_ld32(key):9u,k1=key?z63g_ld32(key+4u):9u,k2=key?z63g_ld32(key+8u):9u,k3=key?z63g_ld32(key+12u):0u;
    u64 r=stock_hv_rate(OG_PASS);
#ifdef Z63_OG_HEVCL
    /* the two-class stage, large class: key {1, 1, 0, rate} (k = 0x25 + rate - 4): rows 39..41,
     * 5.4K 10-bit at 29.97/25/23.976p, +4 0x1500000A (width << 16 | depth), +8 0xBD0 -> 0x12C0000A,
     * 0xC80. */
    if(k0==1u&&k1==1u&&k2==0u&&k3-6u<3u&&dst&&hv_on_cls(p,HV_CLASS_LARGE)&&z63g_ld32(dst+4u)==0x1500000au&&
       z63g_ld32(dst+8u)==0xbd0u) {
        *(volatile u32 *)(uintptr_t)(dst+4u)=0x12c0000au;
        *(volatile u32 *)(uintptr_t)(dst+8u)=HVL_ROWS;
        return r;
    }
#endif
#ifdef Z63_OG_HEVC10
    /* key {1, 1, 2, rate}: the 10-bit UHD rows 49..51 (+4 0x0F00000A) */
    if(k0==1u&&k1<2u&&k2==2u&&k3-6u<3u&&dst&&HV_ON4(p)&&z63g_ld32(dst+8u)==0x870u)
#else
    if(k0==1u&&k1==0u&&k2==2u&&k3-6u<3u&&dst&&HV_ON4(p)&&z63g_ld32(dst+8u)==0x870u)
#endif
        *(volatile u32 *)(uintptr_t)(dst+8u)=0xa00u;
    return r;
}

/* ---- NCTG tag 0x101 getter 0x40707244(x0 = context, x1 = record), through its descriptor
 * pointer word 0xA029936F0: main file (+0xEC 0), mode +0xC == 2: the record's size pair
 * +0xC4 {0xF00, 0x870} -> {0xF00, 0xA00} in the session. */
u64 g10_hv_nctg_101(OG_ARGS) {
    u64 p=z63g_page();
    u32 mode=a0?z63g_ld32(a0+0xcu):0u,proxy=a0?hv_ld8(a0+0xecu):1u;
    u64 r=stock_hv_nctg_101(OG_PASS);
    if(a1&&!proxy&&mode==2u&&HV_ON4(p)&&z63g_ld32(a1+0xc4u)==0x08700f00u)*(volatile u32 *)(uintptr_t)(a1+0xc4u)=0x0a000f00u;
    return r;
}

#ifdef Z63_OG_HEVCL
/* ---- NCTG width getter 0x40706F18(x0 = context, x1 = record) -> 1, through its descriptor pointer
 * word 0xA029934B0 (the two-class stage only): main file (+0xEC 0), mode +0xC (<= 7) through table
 * 0x441BB192, mode 7 0x1500 -> record +0xA4. In a large-class session 5376 -> 4800. Inputs are read
 * before the stock call. */
u64 g10_hv_nctg_w(OG_ARGS) {
    u64 p=z63g_page();
    u32 mode=a0?z63g_ld32(a0+0xcu):0u,proxy=a0?hv_ld8(a0+0xecu):1u;
    u64 r=stock_hv_nctg_w(OG_PASS);
    if(a1&&!proxy&&(u32)r==1u&&mode==7u&&hv_on_cls(p,HV_CLASS_LARGE)&&og_ld16(a1+0xa4u)==0x1500u)
        *(volatile u16 *)(uintptr_t)(a1+0xa4u)=0x12c0u;
    return r;
}
#endif

/* ---- display of the stored choice (pure display: no setting, state, reservation or geometry is
 * written; only the stock widget the stock code just bound). Two value widgets show a short text
 * slot instead of the twin's UHD icon while hv_shows (the stored choice names the current slots'
 * pair, G10 and G2 LIVE). Before each stock bind, in every phase, a widget left at one of these
 * slots is cleared (type 0), because the stock setter 0x40331D04 keeps a nonzero type and would
 * refuse the icon. A setter that refuses the text gets the stock icon back (from type 0).
 * Summary (Video recording menu refresh; row 0x2EE5 "Frame size/frame rate", value child 0x4DC0,
 * bound with bl 0x4040A1AC(child, record icon) at 0x4059652C; H.265 UHD 30/25/24p icons 0x10F3 /
 * 0x10F1 / 0x10EF, 8-bit and 10-bit):
 *   0x405963F4 bl 0x4052C900(page, 0x2EE5, 0x4DC0), the lookup of that child before its bind:
 *     stock, then the restore on the child found (back to type 1 with its pair's icon).
 *   0x4059653C bl 0x4052C900(page, 0x31B8, 0x4DC0), the next lookup, after the bind (also reached
 *     when the child was missing): only while hv_shows for the current slots, the child looked up
 *     again with the same stock lookup and the text when it holds the icon; then the stock call.
 * i-menu tile (refresh 0x404EDAD0, x19 the element, bound with bl 0x40409F44(element, kind,
 * value) at 0x404EDCDC; the frame-size strip icons of UHD 30/25/24p 0x767 / 0x763 / 0x75F):
 *   0x404EDC50 bl 0x404FC354(cell), on the only path to that bind: stub passes x19; the restore
 *     on the element, then the stock call.
 *   0x404EDCE4 bl 0x404EDD80(element), right after the bind: the text (and the text colour, as
 *     stock's text tiles set it) when the element holds one of those icons at type 1, then the
 *     stock call. The same tile shows text slots on other items
 *     through the same bind (kind 3), so the widget class draws type 3. */
u64 stock_hv_find(u64,u64,u64,u64,u64,u64,u64,u64);       /* 0x4052C900 (page, row id, child id) -> child */
u64 stock_hv_tcell(u64,u64,u64,u64,u64,u64,u64,u64);      /* 0x404FC354 (cell) -> value */
u64 stock_hv_tdone(u64,u64,u64,u64,u64,u64,u64,u64);      /* 0x404EDD80 (element) tile finish */
u64 stock_hv_colour(u64,u64,u64,u64,u64,u64,u64,u64);     /* 0x40409F64 (widget, colour) -> +0x18 */
#define HV_SHORT0       243u                   /* short labels, slots 243..245 */
#define HV_SUM_ROW      0x2ee5u
#define HV_SUM_CHILD    0x4dc0u
#define HV_SUM_ICON0    0x10f3u                /* 30p; 25p and 24p two and four below */
#define HV_TILE_ICON0   0x767u                 /* 30p; 25p and 24p four and eight below */
#define HV_TILE_COLOUR  1u                     /* what 0x406C8A9C gives style 3 (table 0x43ABF5BC) */
HV_ASSET static const char hv_s0[]="3:2 30";
HV_ASSET static const char hv_s1[]="3:2 25";
HV_ASSET static const char hv_s2[]="3:2 24";
#ifdef Z63_OG_HEVCL
/* The two-class stage: the large class's short labels share slots 243..245 (only the stored choice
 * is ever shown, and it is of one class): j 3..5 store them. Its icons ascend (5.4K 10-bit rows
 * 41..43 +0x14 0x1823 / 0x1825 / 0x1827 for the summary; strip positions 2..4 of 0xA028BFF64
 * 0x1847 / 0x184B / 0x184F, outlines one above, for the tile and the indicator), so their steps
 * below are negative (they wrap). */
HV_ASSET static const char hv_t0[]="4.8K 30";
HV_ASSET static const char hv_t1[]="4.8K 25";
HV_ASSET static const char hv_t2[]="4.8K 24";
#define HVL_SUM_ICON0   0x1823u
#define HVL_TILE_ICON0  0x1847u
__attribute__((noinline)) static void hv_short_store(u32 j) {
    if(j==0u)ENT_STORE(243u,hv_s0);
    else if(j==1u)ENT_STORE(244u,hv_s1);
    else if(j==2u)ENT_STORE(245u,hv_s2);
    else if(j==3u)ENT_STORE(243u,hv_t0);
    else if(j==4u)ENT_STORE(244u,hv_t1);
    else ENT_STORE(245u,hv_t2);
}
#else
__attribute__((noinline)) static void hv_short_store(u32 j) {
    if(j==0u)ENT_STORE(243u,hv_s0);
    else if(j==1u)ENT_STORE(244u,hv_s1);
    else ENT_STORE(245u,hv_s2);
}
#endif
/* The restore: a widget at type 3 with one of the short slots (only these adapters make one) is
 * cleared and, when `icon0` is given, put back to type 1 with the icon of its pair (icon0 - k *
 * step): the summary's stock bind 0x4040A1AC binds at the widget's own type, so it must find
 * type 1. The tile's bind passes its kind and takes type 0. */
__attribute__((noinline)) static void hv_short_restore(u64 w,u32 icon0,u32 step) {
    u32 k=w&&z63g_ld32(w+0xcu)==3u?z63g_ld32(w+8u)-HV_SHORT0:3u;
    if(k>=3u)return;
    stock_ent_clear((void *)(uintptr_t)w);
    if(icon0)stock_ent_set_value((void *)(uintptr_t)w,1u,icon0-k*step);
}
/* A widget at type 1 holding icon v0 - k * step (k 0..2) becomes text slot 243 + k while hv_shows;
 * `colour` nonzero: also the text colour (0x40409F64, as stock's own text tiles set it). */
#ifdef Z63_OG_HEVCL
/* (two-class stage: l 3 for the large class's icons and texts, else 0) */
__attribute__((minsize)) __attribute__((noinline)) static void hv_short_show(u64 p,u64 w,u32 v0,u32 step,u32 colour,u32 l) {
#else
__attribute__((noinline)) static void hv_short_show(u64 p,u64 w,u32 v0,u32 step,u32 colour) {
#endif
    if(!w||z63g_ld32(w+0xcu)!=1u)return;
    u32 v=z63g_ld32(w+8u),j=v==v0?0u:v==v0-step?1u:v==v0-2u*step?2u:Z63_OG_HEVC_NONE;
    if(!hv_shows(p,j))return;
#ifdef Z63_OG_HEVCL
    hv_short_store(j+l);
#else
    hv_short_store(j);
#endif
    stock_ent_clear((void *)(uintptr_t)w);
    if(!(stock_ent_set_value((void *)(uintptr_t)w,3u,HV_SHORT0+j)&1u))stock_ent_set_value((void *)(uintptr_t)w,1u,v);
    else if(colour)stock_hv_colour(w,colour,0,0,0,0,0,0);
}
u64 g10_hv_sumfind(OG_ARGS) {
    (void)z63g_page();                          /* the publication word first (every adapter) */
    u64 r=stock_hv_find(OG_PASS);
    hv_short_restore(r,HV_SUM_ICON0,2u);
    return r;
}
u64 g10_hv_sum(OG_ARGS) {
    u64 p=z63g_page();
#ifdef Z63_OG_HEVCL
    if(a0&&hv_shows(p,hv_slots())) {
        u64 w=stock_hv_find(a0,HV_SUM_ROW,HV_SUM_CHILD,0,0,0,0,0);
        if(hv_slot_class()==HV_CLASS_LARGE)hv_short_show(p,w,HVL_SUM_ICON0,(u32)-2,0,3u);
        else hv_short_show(p,w,HV_SUM_ICON0,2u,0,0u);
    }
#else
    if(a0&&hv_shows(p,hv_slots()))hv_short_show(p,stock_hv_find(a0,HV_SUM_ROW,HV_SUM_CHILD,0,0,0,0,0),HV_SUM_ICON0,2u,0);
#endif
    return stock_hv_find(OG_PASS);
}
__attribute__((used,noinline)) u64 g10_hv_tcell_c(u64 cell,u64 element) {
    hv_short_restore(element,0,0);
    return stock_hv_tcell(cell,0,0,0,0,0,0,0);
}
__asm__(
".text\n"
".p2align 2\n"
".global g10_hv_tcell\n"
".type g10_hv_tcell,%function\n"
"g10_hv_tcell:\n"
OG_LOAD_P
"  mov x1,x19\n"
"  b g10_hv_tcell_c\n"
".size g10_hv_tcell,.-g10_hv_tcell\n"
);
u64 g10_hv_tile(OG_ARGS) {
    u64 p=z63g_page();
#ifdef Z63_OG_HEVCL
    if(p&&hv_slot_class()==HV_CLASS_LARGE)hv_short_show(p,a0,HVL_TILE_ICON0,(u32)-4,HV_TILE_COLOUR,3u);
    else if(p)hv_short_show(p,a0,HV_TILE_ICON0,4u,HV_TILE_COLOUR,0u);
#else
    if(p)hv_short_show(p,a0,HV_TILE_ICON0,4u,HV_TILE_COLOUR);
#endif
    return stock_hv_tdone(OG_PASS);
}

/* ---- shooting-screen frame-size indicator (pure display, as the summary and tile above) ----
 * The live-view owner of element 0x22 (0x404308A0, reached through a pointer table) looks up the
 * H.265 frame size / rate and hands the icon pair to 0x40435914(0x22, 1, 0, fill, outline), which
 * binds item 1 (fill) and item 0 (outline) through 0x4042A4B0(element, item, icon, colour): the
 * item's widget is [[[0x42BA4488 + 8 * element] + 8] + 0x50 * item + 0x40] (count byte +1), bound
 * with 0x40409F44(widget, 1, icon), colour 0x4040A304, shown and redrawn (0x404057A8(widget, 1)).
 * UHD 30/25/24p (H.265 8-bit and 10-bit, the same table) give fill 0x767 / 0x763 / 0x75F, outline
 * one above. Stock's own live-view text items (0x40435E28) bind kind 3 with a text slot and the
 * font of style table 0xA02834618 (8 B per style, the second word on display type 2 at
 * 0xA0343C7DC) through 0x406C8A9C and 0x40409F64.
 * Records in 0x40435914 (no other group uses them; all callers of that function pass here, only
 * element 0x22 is touched):
 *   0x40435A58 bl 0x4042A4B0 (fill, usual path) and 0x40435AE4 bl 0x4042A4B0 (fill, the path
 *     taken on display type 2): before the call, in every phase, the fill widget left at a short
 *     3:2 text slot 243..245 is cleared (the stock bind keeps a nonzero type and would refuse the
 *     icon); after it, while hv_shows for the pair the icon names, the fill widget becomes that
 *     text slot in the font of stock's live-view label style 0x11, with the caller's colour.
 *   0x40435A7C b 0x4042A4B0 (outline, usual path, call-and-return): after the stock call, while
 *     the fill widget shows one of those text slots, the outline widget holding the matching
 *     outline icon is cleared (type 0), so the stock outline is not drawn over the text. The
 *     next stock bind accepts a type-0 widget. (The other path draws no outline icon:
 *     0x40435B8C(element, item, 0x22A).) */
u64 stock_hv_lvset(u64,u64,u64,u64,u64,u64,u64,u64);     /* 0x4042A4B0 (element, item, icon, colour) */
u64 stock_hv_redraw(u64,u64,u64,u64,u64,u64,u64,u64);    /* 0x404057A8 (widget, 1) */
u64 stock_hv_font(u64,u64,u64,u64,u64,u64,u64,u64);      /* 0x406C8A9C (style) -> font */
u64 stock_hv_tint(u64,u64,u64,u64,u64,u64,u64,u64);      /* 0x4040A304 (widget, colour) */
#define HV_LV_TABLE     0x42ba4488ull          /* element -> record (+1 item count, +8 items of 0x50 B) */
#define HV_LV_ELEMENT   0x22u
#define HV_LV_FILL      1u
#define HV_LV_OUTLINE   0u
#define HV_LV_STYLES    0xa02834618ull
#define HV_LV_STYLE     0x11u
#define HV_LV_DISPLAY   0xa0343c7dcull
__attribute__((noinline)) static u64 hv_lv_widget(u32 item) {
    u64 e=z63g_ld64(HV_LV_TABLE+8u*HV_LV_ELEMENT);
    if(!e||hv_ld8(e+1u)<=item)return 0;
    u64 it=z63g_ld64(e+8u);
    return it?z63g_ld64(it+0x50u*item+0x40u):0;
}
/* The pair index of a live-view fill (k 0..2) or outline (k 0..2 of icon0 + 1) icon, else 3. */
static u32 hv_lv_index(u32 v,u32 icon0){return v==icon0?0u:v==icon0-4u?1u:v==icon0-8u?2u:3u;}
#ifdef Z63_OG_HEVCL
/* (two-class stage: the large class's icons ascend: k 0..2 of icon0 + 4k) */
static u32 hvl_lv_index(u32 v,u32 icon0){return v==icon0?0u:v==icon0+4u?1u:v==icon0+8u?2u:3u;}
#endif
__attribute__((minsize)) __attribute__((noinline)) static void hv_lv_show(u64 p,u64 w,u32 colour) {
    if(!w||z63g_ld32(w+0xcu)!=1u)return;
#ifdef Z63_OG_HEVCL
    u32 v=z63g_ld32(w+8u),l=hv_slot_class()==HV_CLASS_LARGE?3u:0u,j=l?hvl_lv_index(v,HVL_TILE_ICON0):hv_lv_index(v,HV_TILE_ICON0);
    if(j>=3u||!hv_shows(p,j))return;
    hv_short_store(j+l);
#else
    u32 v=z63g_ld32(w+8u),j=hv_lv_index(v,HV_TILE_ICON0);
    if(j>=3u||!hv_shows(p,j))return;
    hv_short_store(j);
#endif
    stock_ent_clear((void *)(uintptr_t)w);
    if(!(stock_ent_set_value((void *)(uintptr_t)w,3u,HV_SHORT0+j)&1u))stock_ent_set_value((void *)(uintptr_t)w,1u,v);
    else {
        u32 s=z63g_ld32(HV_LV_STYLES+8u*HV_LV_STYLE+(hv_ld8(HV_LV_DISPLAY)==2u?4u:0u));
        stock_hv_colour(w,stock_hv_font(s,0,0,0,0,0,0,0),0,0,0,0,0,0);
        stock_hv_tint(w,colour&0xffffu,0,0,0,0,0,0);
    }
    stock_hv_redraw(w,1,0,0,0,0,0,0);
}
u64 g10_hv_lvf(OG_ARGS) {
    u64 p=z63g_page();
    u64 w=(a0&0xffu)==HV_LV_ELEMENT&&(a1&0xffu)==HV_LV_FILL?hv_lv_widget(HV_LV_FILL):0;
    hv_short_restore(w,0,0);
    u64 r=stock_hv_lvset(OG_PASS);
    if(w&&p)hv_lv_show(p,w,(u32)a3);
    return r;
}
u64 g10_hv_lvo(OG_ARGS) {
    u64 p=z63g_page();
    u64 r=stock_hv_lvset(OG_PASS);
    if(!p||(a0&0xffu)!=HV_LV_ELEMENT||(a1&0xffu)!=HV_LV_OUTLINE)return r;
    u64 f=hv_lv_widget(HV_LV_FILL),w=hv_lv_widget(HV_LV_OUTLINE);
    if(!f||!w||z63g_ld32(f+0xcu)!=3u||z63g_ld32(w+0xcu)!=1u)return r;
    u32 k=z63g_ld32(f+8u)-HV_SHORT0;
#ifdef Z63_OG_HEVCL
    if(k<3u&&(hv_slot_class()==HV_CLASS_LARGE?hvl_lv_index(z63g_ld32(w+8u),HVL_TILE_ICON0+1u):hv_lv_index(z63g_ld32(w+8u),HV_TILE_ICON0+1u))==k) {
#else
    if(k<3u&&hv_lv_index(z63g_ld32(w+8u),HV_TILE_ICON0+1u)==k) {
#endif
        stock_ent_clear((void *)(uintptr_t)w);
        stock_hv_redraw(w,1,0,0,0,0,0,0);
    }
    return r;
}
