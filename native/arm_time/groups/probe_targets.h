// SPDX-License-Identifier: AGPL-3.0-only
// SPDX-FileCopyrightText: 2026 RdWing

#ifndef Z63_PROBE_TARGETS_H
#define Z63_PROBE_TARGETS_H

#include <stdint.h>

/* C2.01 probe targets. REBUILT 2026-12-13: 60 verified + 19 added.
 * flags: bit0 = PROBE_FLAG_CORE (trace fast set),
 *        bits1-2 = poll tier: 0 FAST (every tick), 1 NORMAL (/64), 2 SLOW (/512).
 * added P2 entries carry C2.00+0x4000 guessed addresses; confirm by observed value.
 */
#define PROBE_BASE         0xA02800000ULL
#define PROBE_FLAG_CORE    0x01u
#define PROBE_FLAG_TIER1   0x02u   /* NORMAL: poll every 64 ticks */
#define PROBE_FLAG_TIER2   0x04u   /* SLOW:   poll every 512 ticks */
#define PROBE_TIER_MASK    0x06u
#define PROBE_TARGET_COUNT 79u
#define PROBE_CORE_COUNT   12u

typedef struct {
    uint32_t off;      /* byte offset from PROBE_BASE */
    uint8_t  size;     /* read length in bytes (1..64) */
    uint8_t  flags;    /* bit0 CORE, bits1-2 tier */
    uint16_t name_off; /* byte offset into g_probe_names[] */
} probe_target_t;

_Static_assert(sizeof(probe_target_t) == 8u, "probe_target_t must be 8 bytes");

#ifndef PROBE_RODATA
#define PROBE_RODATA
#endif

PROBE_RODATA static const char g_probe_names[1175] =
    "ui.lang_id\0" "gui.palette_ptr\0" "isp.lut1.nlog_hdr\0" "og.pipe_state\0"
    "og.pipe_class\0" "og.movie_word\0" "og.capture_work\0" "og.movie_work\0"
    "og.movie_out\0" "plan.rec6_hdr\0" "plan.rec6_tail_b\0" "plan.rec4_hdr\0"
    "plan.rec4_tail_b\0" "geom.area3_rows\0" "geom.6k_4k_active\0" "lv.mode\0"
    "lv.phase\0" "lv.override\0" "pb.cur_rec\0" "pb.nctg_hdr\0"
    "batt.info_hdr\0" "batt.body_mv\0" "therm.state_flags\0"
    "lens.model_str\0" "lens.z_mount_flag\0" "lens.z_buf_idx\0"
    "af.rt_mode_state\0" "af.sw1_infocus\0" "af.pt_mask_cur\0"
    "af.subj_det_cnt\0" "af.subj_det_flag\0" "af.ui_box_xy\0"
    "af.np2k_anm_ptr\0" "v03.release_ok\0" "v03.shutter_sm\0"
    "v03.shutter_phase\0" "v03.curtain_bar\0" "v03.curtain_rdy\0"
    "v03.lv_sm_state\0" "ch.seq_cnt_stop\0" "ch.stop_state\0"
    "ch.cap_seq_cnt\0" "ch.cap_evt_flags\0" "ch.lane_ev_flags\0"
    "ch.lane_mod4_cnt\0" "ch.fe_evt_flags\0" "vid.lv_ft_byte\0"
    "vid.h265_sel_cfg\0" "vid.prores_req\0" "vid.e1542_ch_shdw\0"
    "vid.e1543_ctl_shdw\0" "h265.tenc_pool\0" "h265.tenc_stride\0"
    "h265.tenc_slots\0" "h265.isp_h0\0" "h265.isp_h1\0" "h265.isp_route_a\0"
    "h265.isp_route_b\0" "geom.rect_rows_4a\0" "lv.shutter_h\0" "tenc.rec50\0"
    "pool.flag\0" "pool.handle\0" "pool.base_word\0" "pool.layout_ptr\0"
    "pool.object\0" "pool.table\0" "nctg.desc_ptr\0" "geom.crop_799c\0"
    "geom.size_8142\0" "geom.row_790a\0" "geom.row_7936\0" "geom.row_7962\0"
    "vid.h26x_sz_ft\0" "vid.h265_sz_rate\0" "vid.raw_sz_rate\0"
    "slot.file_type\0" "slot.nraw_size\0" "slot.nraw_rate\0"
;

PROBE_RODATA static const probe_target_t g_probe_targets[79] = {
    { 0x0085F8B0u,  4u, 0x00u,    0u }, /* ui.lang_id (0xA0305F8B0) */
    { 0x0085F8D8u,  8u, 0x00u,   11u }, /* gui.palette_ptr (0xA0305F8D8) */
    { 0x001E93CCu, 16u, 0x00u,   27u }, /* isp.lut1.nlog_hdr (0xA029E93CC) */
    { 0x01542100u,  4u, 0x01u,   45u }, /* og.pipe_state (0xA03D42100) */
    { 0x01542108u,  4u, 0x01u,   59u }, /* og.pipe_class (0xA03D42108) */
    { 0x020BB160u,  4u, 0x01u,   73u }, /* og.movie_word (0xA048BB160) */
    { 0x020BB044u,  4u, 0x01u,   87u }, /* og.capture_work (0xA048BB044) */
    { 0x00B24CE0u,  4u, 0x01u,  103u }, /* og.movie_work (0xA03324CE0) */
    { 0x00B24DC8u,  4u, 0x01u,  117u }, /* og.movie_out (0xA03324DC8) */
    { 0x0018ECA0u, 16u, 0x00u,  130u }, /* plan.rec6_hdr (0xA0298ECA0) */
    { 0x0018EE94u, 32u, 0x00u,  144u }, /* plan.rec6_tail_b (0xA0298EE94) */
    { 0x0018EEBCu, 16u, 0x00u,  161u }, /* plan.rec4_hdr (0xA0298EEBC) */
    { 0x0018F0B0u, 32u, 0x00u,  175u }, /* plan.rec4_tail_b (0xA0298F0B0) */
    { 0x003C7944u, 46u, 0x00u,  192u }, /* geom.area3_rows (0xA02BC7944) */
    { 0x003C80F2u, 42u, 0x00u,  208u }, /* geom.6k_4k_active (0xA02BC80F2) */
    { 0x015804ACu,  4u, 0x01u,  226u }, /* lv.mode (0xA03D804AC) */
    { 0x015804CCu,  4u, 0x01u,  234u }, /* lv.phase (0xA03D804CC) */
    { 0x0158086Cu,  4u, 0x01u,  243u }, /* lv.override (0xA03D8086C) */
    { 0x02081950u, 24u, 0x00u,  255u }, /* pb.cur_rec (0xA04881950) */
    { 0x01FFA6A0u, 32u, 0x00u,  266u }, /* pb.nctg_hdr (0xA047FA6A0) */
    { 0x01548220u, 32u, 0x00u,  278u }, /* batt.info_hdr (0xA03D48220) */
    { 0x01548580u, 12u, 0x00u,  292u }, /* batt.body_mv (0xA03D48580) */
    { 0x00794FB8u, 40u, 0x00u,  305u }, /* therm.state_flags (0xA02F94FB8) */
    { 0x020363DCu, 48u, 0x04u,  323u }, /* lens.model_str (0xA048363DC) */
    { 0x020561C4u,  4u, 0x04u,  338u }, /* lens.z_mount_flag (0xA048561C4) */
    { 0x02047B80u,  8u, 0x04u,  356u }, /* lens.z_buf_idx (0xA04847B80) */
    { 0x0158EA04u,  8u, 0x05u,  371u }, /* af.rt_mode_state (0xA03D8EA04) */
    { 0x0158E9D8u, 24u, 0x05u,  388u }, /* af.sw1_infocus (0xA03D8E9D8) */
    { 0x015763FCu, 44u, 0x04u,  403u }, /* af.pt_mask_cur (0xA03D763FC) */
    { 0x01578070u, 20u, 0x00u,  418u }, /* af.subj_det_cnt (0xA03D78070) */
    { 0x01576360u,  1u, 0x00u,  434u }, /* af.subj_det_flag (0xA03D76360) */
    { 0x00C3C104u,  8u, 0x00u,  451u }, /* af.ui_box_xy (0xA0343C104) */
    { 0x01590618u, 40u, 0x04u,  464u }, /* af.np2k_anm_ptr (0xA03D90618) */
    { 0x0158E81Cu,  1u, 0x00u,  480u }, /* v03.release_ok (0xA03D8E81C) */
    { 0x01585940u, 40u, 0x04u,  495u }, /* v03.shutter_sm (0xA03D85940) */
    { 0x01585988u,  4u, 0x04u,  510u }, /* v03.shutter_phase (0xA03D85988) */
    { 0x0158077Cu, 16u, 0x04u,  528u }, /* v03.curtain_bar (0xA03D8077C) */
    { 0x00B8DC10u,  4u, 0x04u,  544u }, /* v03.curtain_rdy (0xA0338DC10) */
    { 0x0158621Cu,  4u, 0x01u,  560u }, /* v03.lv_sm_state (0xA03D8621C) */
    { 0x01584014u, 12u, 0x04u,  576u }, /* ch.seq_cnt_stop (0xA03D84014) */
    { 0x01580FE0u,  4u, 0x00u,  592u }, /* ch.stop_state (0xA03D80FE0) */
    { 0x024E55F8u,  4u, 0x00u,  606u }, /* ch.cap_seq_cnt (0xA04CE55F8) */
    { 0x024E51F0u,  8u, 0x04u,  621u }, /* ch.cap_evt_flags (0xA04CE51F0) */
    { 0x01526008u, 32u, 0x04u,  638u }, /* ch.lane_ev_flags (0xA03D26008) */
    { 0x0152AEB0u,  4u, 0x04u,  655u }, /* ch.lane_mod4_cnt (0xA03D2AEB0) */
    { 0x01876F20u,  8u, 0x00u,  672u }, /* ch.fe_evt_flags (0xA04076F20) */
    { 0x00C3BED0u,  1u, 0x00u,  688u }, /* vid.lv_ft_byte (0xA0343BED0) */
    { 0x007CD270u, 28u, 0x00u,  703u }, /* vid.h265_sel_cfg (0xA02FCD270) */
    { 0x00B24D68u, 16u, 0x00u,  720u }, /* vid.prores_req (0xA03324D68) */
    { 0x005C8898u, 40u, 0x00u,  735u }, /* vid.e1542_ch_shdw (0xA02DC8898) */
    { 0x005C88C0u, 20u, 0x00u,  753u }, /* vid.e1543_ctl_shdw (0xA02DC88C0) */
    { 0x0035FC7Cu,  4u, 0x00u,  772u }, /* h265.tenc_pool (0xA02B5FC7C) */
    { 0x0035FC80u,  4u, 0x00u,  787u }, /* h265.tenc_stride (0xA02B5FC80) */
    { 0x0035FC84u,  4u, 0x00u,  804u }, /* h265.tenc_slots (0xA02B5FC84) */
    { 0x003C4EFEu,  2u, 0x00u,  820u }, /* h265.isp_h0 (0xA02BC4EFE) */
    { 0x003C4F1Eu,  2u, 0x00u,  832u }, /* h265.isp_h1 (0xA02BC4F1E) */
    { 0x003C7BA8u, 42u, 0x00u,  844u }, /* h265.isp_route_a (0xA02BC7BA8) */
    { 0x003C7E0Cu, 50u, 0x00u,  861u }, /* h265.isp_route_b (0xA02BC7E0C) */
    { 0x003C820Eu,  2u, 0x00u,  878u }, /* geom.rect_rows_4a (0xA02BC820E) */
    { 0x0158109Cu,  4u, 0x00u,  896u }, /* lv.shutter_h (0xA03D8109C) */
    { 0x0035FC78u, 24u, 0x00u,  909u }, /* tenc.rec50 (0xA02B5FC78) */
    { 0x019505FBu,  1u, 0x00u,  920u }, /* pool.flag (0xA041505FB) */
    { 0x01950650u,  4u, 0x00u,  930u }, /* pool.handle (0xA04150650) */
    { 0x01950358u,  4u, 0x00u,  942u }, /* pool.base_word (0xA04150358) */
    { 0x019500C0u,  4u, 0x00u,  957u }, /* pool.layout_ptr (0xA041500C0) */
    { 0x00A4D4A8u, 16u, 0x00u,  973u }, /* pool.object (0xA0324D4A8) */
    { 0x00ADB770u, 16u, 0x00u,  985u }, /* pool.table (0xA032DB770) */
    { 0x001936F0u,  4u, 0x00u,  996u }, /* nctg.desc_ptr (0xA029936F0) */
    { 0x003C799Cu,  2u, 0x00u, 1010u }, /* geom.crop_799c (0xA02BC799C) */
    { 0x003C8142u,  2u, 0x00u, 1025u }, /* geom.size_8142 (0xA02BC8142) */
    { 0x003C790Au,  2u, 0x00u, 1040u }, /* geom.row_790a (0xA02BC790A) */
    { 0x003C7936u,  2u, 0x00u, 1054u }, /* geom.row_7936 (0xA02BC7936) */
    { 0x003C7962u,  2u, 0x00u, 1068u }, /* geom.row_7962 (0xA02BC7962) */
    { 0x0170EED0u, 12u, 0x02u, 1082u }, /* vid.h26x_sz_ft (0xA03F0EED0) */
    { 0x0170EFC4u, 16u, 0x02u, 1097u }, /* vid.h265_sz_rate (0xA03F0EFC4) */
    { 0x0170F108u,  8u, 0x02u, 1114u }, /* vid.raw_sz_rate (0xA03F0F108) */
    { 0x0170EEE0u,  4u, 0x02u, 1130u }, /* slot.file_type (0xA03F0EEE0) */
    { 0x0170F110u,  4u, 0x02u, 1145u }, /* slot.nraw_size (0xA03F0F110) */
    { 0x0170F118u,  4u, 0x02u, 1160u }, /* slot.nraw_rate (0xA03F0F118) */
};

static inline const char *probe_target_name(uint32_t i) {
    return g_probe_names + g_probe_targets[i].name_off;
}

#endif /* Z63_PROBE_TARGETS_H */
