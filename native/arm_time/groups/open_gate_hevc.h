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
/* G10, experimental H.265 3:2 stage only (built with -DZ63_OG_HEVC; included by open_gate.c before
 * the parts, so the geometry, record and entry parts can test the session). Declared by
 * z63patch/gate_groups/open_gate_hevc.py, which has the stock facts.
 *
 * H.265 8-bit 3840 x 2560 from the 6064 x 4040 readout at 29.97/25/23.976p. One decision per
 * session, made at the id 0x50 reservation (g10_hv_resv, open_gate_hevc.c) and nowhere else:
 *   HV_LATCH (+0x1B) 1 and HV_TOKEN (+0x1C) the handle stock stored for the admitted reservation,
 *   only when that reservation is the four-slot one (slot 0xBB5600, count 4, stock base); both 0
 *   otherwise. Cleared by the wrapper before every reservation it lets stock make.
 * Every 4040-row adapter acts only while hv_on(): G10 LIVE or DRAINING, the latch, and the same
 * handle still held (flag 0xA041505FB set, mode word 2). The release 0x41046BA0 zeroes the handle,
 * which ends the session for every adapter at once; the next reservation decides again. So the
 * 4040-row geometry never runs with the stock five-slot ring (the outputs would overlap and the
 * last would end past the region), while the four-slot ring with stock geometry fits. In PASS
 * (a break) every adapter is stock at once: stock geometry in the session's four slots. */
#ifndef Z63_OPEN_GATE_HEVC_H
#define Z63_OPEN_GATE_HEVC_H

#define HV_LATCH        0x1Bu                  /* u8  1: this session is H.265 3:2 (state +0x1B) */
#define HV_TOKEN        0x1Cu                  /* u32 the admitted reservation's handle (state +0x1C) */
#define HV_FLAG         0xa041505fbull         /* u8  id 0x50 reservation held (set by the reservation, cleared by the release) */
#define HV_MODE         0xa041504c8ull         /* u32 layout mode: 2 H.265/MOV, 3 N-RAW */
#define HV_HANDLE       0xa04150650ull         /* u32 the reservation's handle (0 after the release) */
#define HV_FILE_TYPE    2u                     /* H.265 8-bit */
#define HV_SIZE_UHD     2u                     /* H.265 8-bit frame size: 3840 x 2160 */

static inline u32 hv_ld8(u64 a){return *(volatile const u8 *)(uintptr_t)a;}
static inline u32 hv_tok(u64 p){return *(volatile const u32 *)(og_st(p)+HV_TOKEN);}

/* The session predicate (loads only).
 *
 * This used to be the ONLY way in for every H.265 encoder hook, and it required all four of:
 * a latch, the latch's handle still equal to the pool's handle, the pool flag set, and the mode
 * word 2. Those four are the state a session holds while it owns a TENC reservation, so the hooks
 * went quiet whenever the reservation had not been admitted yet (or had already been released)
 * even though the camera had thoroughly decided to shoot H.265 3:2. That is what black-screened
 * the device: the ISP geometry follows the plan kind and moved to 3:2, while the encoder hooks
 * stayed stock at 16:9 and the pipeline never came back.
 *
 * C2.00's encoder hooks do not ask any of that; they ask `k == 2 || k == 7`, the plan kind. The
 * kind is now a real kind here too (og_rule_slots returns 2 and 7), so this predicate becomes:
 *   - the plan kind is an H.265 kind (2 or 7)  -> on, exactly like C2.00; or
 *   - the old reservation-held form still holds -> on, for the preview window that runs before a
 *     kind is latched (hv_preview's 0x10 path relies on it).
 * Either way the hooks follow the setting, not the lifetime of one pool allocation. */
static inline __attribute__((always_inline)) u32 hv_on(u64 p) {
    if(!p||!z63g_phase(p,G10))return 0;
    u32 k=og_plan_kind(p);
    if(k==2u||k==7u)return 1u;
    if(!og_st(p)[HV_LATCH])return 0;
    u32 t=hv_tok(p);
    return t&&z63g_ld32(HV_HANDLE)==t&&hv_ld8(HV_FLAG)==1u&&z63g_ld32(HV_MODE)==2u;
}
#ifdef Z63_OG_HEVCL
/* The two-class stage: the latch holds the session's class (1 the 4K class, 2 the large class);
 * hv_on is the session predicate for both, hv_on_cls(p, c) for one class only. */
static inline __attribute__((always_inline)) u32 hv_on_cls(u64 p,u32 c) {
    return hv_on(p)&&og_st(p)[HV_LATCH]==c;
}
#define HV_ON4(p)       hv_on_cls(p,1u)
#else
#define HV_ON4(p)       hv_on(p)
#endif
/* The slots of an H.265 3:2 choice: file type H.265 8-bit, size UHD, rate 6..8 -> the pair index
 * 0..2, else Z63_OG_HEVC_NONE. */
#ifdef Z63_OG_HEVC10
/* The 10-bit part (built with -DZ63_OG_HEVC10 as well): file type 3 (H.265 10-bit) with its own
 * size / rate slots (keys 0x07000F41 / 0x07000F42); the same UHD size code 2 and rates 6..8. */
#define HV_FILE_TYPE10  3u
#define HV_SLOT_SIZE10  0xa03f0efccull
#define HV_SLOT_RATE10  0xa03f0efd0ull
static inline u32 hv_ft_ok(u32 ft){return ft==HV_FILE_TYPE||ft==HV_FILE_TYPE10;}
#ifdef Z63_OG_HEVCL
/* The two-class stage: the class of the current slots' choice, from the stored stock size code of
 * the current file type: 1 the 4K class (size 2), 2 the large class (H.265 10-bit size 7), 0 none. */
#define HV_SIZE_LARGE   7u                     /* H.265 10-bit frame size 5376 x 3024: the large class */
#define HV_CLASS_4K     1u
#define HV_CLASS_LARGE  2u
static inline __attribute__((always_inline)) u32 hv_slot_class(void) {
    u32 ft=z63g_ld32(OG_SLOT_FILE_TYPE);
    u32 s=ft==HV_FILE_TYPE10?z63g_ld32(HV_SLOT_SIZE10):ft==HV_FILE_TYPE?z63g_ld32(Z63_SLOT_KEY_0F3F):0u;
    return s==HV_SIZE_UHD?HV_CLASS_4K:ft==HV_FILE_TYPE10&&s==HV_SIZE_LARGE?HV_CLASS_LARGE:0u;
}
#endif
static inline __attribute__((always_inline)) u32 hv_slots(void) {
    u32 ft=z63g_ld32(OG_SLOT_FILE_TYPE);
#ifdef Z63_OG_HEVCL
    if(ft==HV_FILE_TYPE10&&z63g_ld32(HV_SLOT_SIZE10)==HV_SIZE_LARGE)return z63_og_hevcl_index(HV_SIZE_LARGE,z63g_ld32(HV_SLOT_RATE10));
#endif
    if(ft==HV_FILE_TYPE10)return z63_og_hevc_index(z63g_ld32(HV_SLOT_SIZE10),z63g_ld32(HV_SLOT_RATE10));
    if(ft!=HV_FILE_TYPE)return Z63_OG_HEVC_NONE;
    return z63_og_hevc_index(z63g_ld32(Z63_SLOT_KEY_0F3F),z63g_ld32(Z63_SLOT_KEY_0F40));
}
#else
static inline u32 hv_ft_ok(u32 ft){return ft==HV_FILE_TYPE;}
static inline __attribute__((always_inline)) u32 hv_slots(void) {
    if(z63g_ld32(OG_SLOT_FILE_TYPE)!=HV_FILE_TYPE)return Z63_OG_HEVC_NONE;
    return z63_og_hevc_index(z63g_ld32(Z63_SLOT_KEY_0F3F),z63g_ld32(Z63_SLOT_KEY_0F40));
}
#endif
/* The STORED word chooses H.265 3:2 for the current H.265 slots: a v2/v3 record with a good CRC,
 * bit 20, and the H.265 term of the current pair (z63_settings_decode with the switch). */
__attribute__((noinline)) static u32 hv_word_chosen(u32 word) {
    struct z63_feature_settings v;
    int kind=z63_settings_decode(word,&v);
    if(!(kind==Z63_RECORD_V2||kind==Z63_RECORD_V3)||!v.open_gate)return 0;
    u32 d=((word>>24)^settings_crc((word>>8)&65535u))&255u;
#ifdef Z63_OG_HEVCL
    /* the large-class form belongs to H.265 10-bit only (decode set open_gate: its own size and rate) */
    if(z63_og_hevcl_find((word>>8)&65535u,d)<Z63_OG_HEVC_NONE)return z63g_ld32(OG_SLOT_FILE_TYPE)==HV_FILE_TYPE10;
#endif
#ifdef Z63_OG_HEVC10
    /* and the choice belongs to the current file type (bit 20 clear: H.265 10-bit) */
    if(!((word>>20)&1u)!=(z63g_ld32(OG_SLOT_FILE_TYPE)==HV_FILE_TYPE10))return 0;
#endif
    return z63_og_hevc_find(d)<Z63_OG_HEVC_NONE;
}
/* Display only (two-class stage: 3..5 for the large-class form): the pair index 0..2 the STORED word's H.265 term names, whatever the slots hold
 * now, else Z63_OG_HEVC_NONE: a v2/v3 record with a good CRC, bit 20 of the form (set: 8-bit; with
 * the 10-bit part, clear for file type H.265 10-bit) and an H.265 term. The decoded open-gate bit
 * is not used: it is set only when the term matches the current slots. For a display keyed on a
 * row of its own (the i-menu strip cursor), where the slots may still hold another pair. */
__attribute__((noinline)) static u32 hv_word_term(u32 word) {
    struct z63_feature_settings v;
    int kind=z63_settings_decode(word,&v);
    if(kind!=Z63_RECORD_V2&&kind!=Z63_RECORD_V3)return Z63_OG_HEVC_NONE;
#ifdef Z63_OG_HEVCL
    /* the two-class stage: the large-class form gives 3 + j (H.265 10-bit only) */
    {
        u32 lj=z63_og_hevcl_find((word>>8)&65535u,((word>>24)^settings_crc((word>>8)&65535u))&255u);
        if(lj<Z63_OG_HEVC_NONE)return z63g_ld32(OG_SLOT_FILE_TYPE)==HV_FILE_TYPE10?3u+lj:Z63_OG_HEVC_NONE;
    }
#endif
#ifdef Z63_OG_HEVC10
    if(((word>>20)&1u)!=(z63g_ld32(OG_SLOT_FILE_TYPE)!=HV_FILE_TYPE10))return Z63_OG_HEVC_NONE;
#else
    if(!((word>>20)&1u))return Z63_OG_HEVC_NONE;
#endif
    return z63_og_hevc_find(((word>>24)^settings_crc((word>>8)&65535u))&255u);
}
/* Display only: G10 and G2 (2) LIVE (the reservation's own phase rule), the current file type H.265
 * with the slots at pair j, and the STORED word choosing it: what the next session decides. */
__attribute__((noinline)) static u32 hv_shows(u64 p,u32 j) {
    return j<Z63_OG_HEVC_NONE&&p&&z63g_phase(p,G10)==Z63_LIVE&&z63g_phase(p,2u)==Z63_LIVE&&
           hv_slots()==j&&hv_word_chosen(z63g_acq32(OG_STORED_WORD));
}
/* "Is this an H.265 3:2 session". Preview may precede reservation; HEVC never publishes an N-RAW
 * kind.
 *
 * It used to mean "no kind latched yet", and every hook that asks it -- g10_plan's 4040-row plan
 * post-fix, g10_lv_mode, g10_fe_mode, g10_sz_h265_4k, g10_ee00, ogv_want and g10_ogv_stop -- went
 * silent the moment og_rule_slots() latched an H.265 kind, because the first test is !OG_KIND.
 * Observed on the device (build 41e416183770f477): the ISP tables went 3:2 at tick 238 while the
 * plan record stayed at the 1/3-binned 1140 x 6064 standby mode, sens.copy1 froze and pipe_state
 * never left 1. Worse, g10_plan's branch calls og_sync(p,0), which relied on this predicate to
 * become og_sync_tables(p,0x10); with it false that call put the already-synced 3:2 tables back to
 * stock. An H.265 plan kind counts as a session here too; the no-kind form stays for the window
 * before a kind is latched. */
static __attribute__((noinline)) u32 hv_preview(u64 p) {
    if(!p||z63g_phase(p,G10)!=Z63_LIVE||z63g_phase(p,2u)!=Z63_LIVE)return 0;
    u32 k=og_plan_kind(p);
    if(k==2u||k==7u)return 1u;
    return !og_st(p)[OG_KIND]&&!(og_st(p)[OG_SYNC_STATE]&OG_SYNC_FOREIGN)&&hv_slots()<Z63_OG_HEVC_NONE&&
           hv_word_chosen(z63g_acq32(OG_STORED_WORD));
}

#endif
