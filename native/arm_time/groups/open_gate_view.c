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
/* G10, H.265 3:2 stage only (built with -DZ63_OG_HEVC; included by open_gate.c after
 * open_gate_hevc.c): the 3:2 view while an H.265 3:2 session records, through the hooks of the
 * shared sites lv_window and lv_mask. Declared by z63patch/gate_groups/open_gate_view.py (only the
 * H.265 3:2 variants contribute to those sites).
 *
 * Standby keeps stock's view: the 1140-row 16:9 band in the window {0,54,1024,630}. While the
 * session records, the source is the full 3840 x 2560 frame; stock keeps the 16:9 window, so the
 * frame is drawn vertically compressed. Here the window becomes {0,0,1024,682} for the recording
 * and goes back at its end; the per-frame screen output (the rectangle at spec+0x1C0, read by the
 * size function 0x41058828) follows the window as stock copies it after a view pass.
 *
 * Stock writes the window only in a view pass, and only when the pass's change mask (w22 of
 * 0x40F18B58) is nonzero; at record start and stop the mask is 0. Stock runs one pass at the
 * record key, before the recording plan and the re-reservation, and one after the stop, after the
 * standby plan (both with the view-pass mode word 0xA03D804AC = 8; menu closes 2, the mode lever
 * 6). No word at the start pass tells it from the stop pass, so the decision is a state of this
 * group: +0x30 (OGV_REC) 1 from a record-start pass of an admitted session until the recording-end
 * event below or the next view pass of any kind, 2 from that event until the next pass, else 0.
 *  - mask hook (before the stock memcmp, every pass): the wanted state is 1 only at a mode-8 pass
 *    with OGV_REC 0, G10 and G2 LIVE, the readiness word 1, movie live view running, nothing
 *    recording and the session admitted (hv_on: the reservation stock holds is the four-slot one
 *    of the stored H.265 3:2 choice); every other pass wants 0. A change is stored and forces the
 *    window recompute (mask | 5, as stock's own window bits), so the pass reaches the window leaf;
 *    state 2 becomes 0 with the mask left as it is.
 *  - window hook (after the stock leaf, at both window calls): while OGV_REC is 1, the stock 16:9
 *    movie window of output 0 (class 0-1, x 0..1024, rows 54..630) becomes rows 0..682. Nothing
 *    else is touched.
 * At the stop the standby plan's first jobs run before the stop pass, so the 3:2 window would
 * place the first standby band frames in 0..682. The stock call that announces the end of the
 * recording (BL 0x40F6E398: the mode event 9, right before the standby plan and the reservation
 * release) ends the view there instead: the window this group changed is put back to the stock
 * 16:9 rows and the state becomes 2; the stop pass then only clears it (no forced recompute: the
 * window already holds what the leaf gives, as at a stock stop pass with mask 0). Composed with
 * group 7 (desqueeze), the event also puts back the window group 7 squeezed (ogv_dq_stop).
 * The stored word is not decoded here: hv_on is the session's own decision (made from the stored
 * word at the reservation), so the view follows exactly the session that records.
 * Frames between the record-start pass and the recording plan (still the band) are drawn in the 3:2
 * window. If a stop does not pass the event, the stop pass puts the window back (as state 1 at any
 * pass), and the standby frames before that pass are drawn in the 3:2 window. A record start that
 * does not record keeps the 3:2 window on the band until the next view pass. */
#include "../sites/lv_window.h"
#include "../sites/lv_mask.h"
#define OGV_REC        (OG_AF_BASE+0u)        /* u8 1: the 3:2 recording view is decided; 2: ended at the stop event */
#define OGV_ENDED      2u
#define OGV_WINDOW     0xa03d75e78ull         /* the window of output 0 the view pass's leaf writes (x0, y0, x1, y1) */
#define OGV_STOP_EVENT 9u
#define OGV_LV_MODE    0xa03d804acull         /* view-pass mode word: 8 at the record start and stop passes */
#define OGV_MODE_REC   8u
#define OGV_WIDTH      1024u
#define OGV_Y0_169     54u                    /* stock 16:9 movie window rows (output 0, class 1) */
#define OGV_Y1_169     630u
#define OGV_Y1_32      682u                   /* the 3:2 rows 0..682 (N-RAW open gate's window) */

/* The state this pass wants: 1 only at a record-start pass of an admitted session (see above). */
static u32 ogv_want(u64 p,u32 rec) {
    if(hv_preview(p)&&og_ld16(0xa0298eca2ull)!=1140u)return 1u;
    if(rec||z63g_ld32(OGV_LV_MODE)!=OGV_MODE_REC)return 0;
    if(z63g_phase(p,G10)!=Z63_LIVE||z63g_phase(p,2u)!=Z63_LIVE)return 0;
    if(z63g_ld32(OG_MOVIE_WORD)!=1u||z63g_ld32(OG_MOVIE_WORK)||z63g_ld32(OG_MOVIE_OUT)||!og_running_movie())return 0;
    return hv_on(p);
}
u32 z63h_lv_mask_g10(u64 p,u32 ph,u32 mask) {
    (void)ph;
    if(!z63g_act_enter(p,G10))return mask;
    u32 rec=og_st(p)[OGV_REC],want=ogv_want(p,rec);
    if(rec==OGV_ENDED)og_put8(p,OGV_REC,0);
    else if(want!=rec) {
        og_put8(p,OGV_REC,want);
        mask|=5u;
    }
    z63g_act_leave(p,G10);
    return mask;
}
struct ogv_rect{u16 x0,y0,x1,y1;};
void z63h_lv_window_g10(u64 p,u32 ph,u32 output,u32 window_class,void *rect,u64 r) {
    (void)ph;
    if(!(u32)r||!rect||output||window_class>1u)return;
    if(!z63g_act_enter(p,G10))return;
    volatile struct ogv_rect *w=(volatile struct ogv_rect *)rect;
    if(og_st(p)[OGV_REC]==1u&&w->x0==0&&w->x1==OGV_WIDTH&&w->y0==OGV_Y0_169&&w->y1==OGV_Y1_169) {
        w->y0=0;
        w->y1=OGV_Y1_32;
    }
    z63g_act_leave(p,G10);
}
u64 stock_ogv_mode(u64,u64,u64,u64,u64,u64,u64,u64);     /* 0x40F62768 view mode event (w0) */
/* BL 0x40F6E398 -> 0x40F62768(w0 = 9): the callee reads w0 only. While the view is decided, the
 * window still holding the 3:2 rows this group wrote goes back to the stock 16:9 rows before the
 * stock call, compared and written as one aligned 64-bit word (the window is copied to the specs
 * outside the view pass, so no reader sees half of it); any other window is left as it is. */
#define OGV_RECT(y0,y1) (((u64)(y1)<<48)|((u64)OGV_WIDTH<<32)|((u64)(y0)<<16))
#ifndef Z63_OG_VIEW_PASS
/* Composed with group 7 (desqueeze; the stages without the view-pass option): with a ratio, group 7
 * squeezes the 3:2 rows this group's view gives, so during the recording the window holds the 3:2
 * rows 0..682 squeezed by that ratio. At the event, that window goes back to the stock 16:9 rows
 * squeezed by the same ratio (group 7's rule on 54..630: nearest even height, ties to even, centred
 * on an even row), the window group 7 gives in standby, so the first standby frames are drawn there
 * rather than in the recording's rows until the stop pass. The pairs below are rows y0 | y1 << 16
 * at ratios 1..7 (x 1.25, 1.30, 1.33, 1.50, 1.60, 1.80, 2.00); any other window is left as it is. */
static const u32 ogv_dq_rows[7][2]={
    {68u|614u<<16,112u|572u<<16},{78u|602u<<16,120u|564u<<16},{84u|596u<<16,124u|558u<<16},
    {114u|568u<<16,150u|534u<<16},{128u|554u<<16,162u|522u<<16},{152u|530u<<16,182u|502u<<16},
    {170u|510u<<16,198u|486u<<16}};
static void ogv_dq_stop(void) {
    u64 w=z63g_ld64(OGV_WINDOW);
    if((w&0xffff0000ffffull)!=((u64)OGV_WIDTH<<32))return;      /* x0 0, x1 1024 */
    u32 rows=((u32)(w>>16)&65535u)|(u32)(w>>48)<<16;
#pragma clang loop unroll(full)
    for(u32 k=0;k<7u;k++)
        if(rows==ogv_dq_rows[k][0]) {
            *(volatile u64 *)(uintptr_t)OGV_WINDOW=OGV_RECT(ogv_dq_rows[k][1]&65535u,ogv_dq_rows[k][1]>>16);
            return;
        }
}
#endif
u64 g10_ogv_stop(OG_ARGS) {
    u64 p=z63g_page();
    if((u32)a0==OGV_STOP_EVENT&&p&&hv_preview(p)&&og_ld16(0xa0298eca2ull)!=1140u)
        return stock_ogv_mode(OG_PASS);
    if((u32)a0==OGV_STOP_EVENT&&p&&z63g_act_enter(p,G10)) {
        if(og_st(p)[OGV_REC]==1u) {
            if(z63g_ld64(OGV_WINDOW)==OGV_RECT(0u,OGV_Y1_32))
                *(volatile u64 *)(uintptr_t)OGV_WINDOW=OGV_RECT(OGV_Y0_169,OGV_Y1_169);
#ifndef Z63_OG_VIEW_PASS
            ogv_dq_stop();
#endif
            og_put8(p,OGV_REC,OGV_ENDED);
        }
        z63g_act_leave(p,G10);
    }
    return stock_ogv_mode(OG_PASS);
}
