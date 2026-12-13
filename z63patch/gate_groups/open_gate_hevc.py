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
"""G10, experimental H.265 3:2 stage only (not a part of GROUP: open_gate.PARTS does not name it;
used by the variant open_gate_oghevc, stage s7-oghevc, built with -DZ63_OG_HEVC). H.265 8-bit
3840 x 2560 from the 6064 x 4040 readout at 29.97/25/23.976p. C: native/arm_time/groups/
open_gate_hevc.h (the decision), open_gate_hevc.c (these records' adapters) and the
Z63_OG_HEVC parts of open_gate_geom.c, open_gate_entries.c and open_gate_rec.c (G10's own
adapters extended at the sites G10 already owns: plan, dims, sensor copy, leaf 0x4105EB40,
window 0x4105EE00, classifier, NCTG height, crop tag, page lookup, cursor and mark).

Stock facts (C2.01 MAIN; read with capstone):
 - Reservation 0x41046A6C(cfg, w1 count), only caller BL 0x40E705BC (mov w1,#5): no-op while byte
   0xA041505FB is set; mode word 0xA041504C8 2 -> table [0xA041500C0], record [tbl+0x280] =
   0xA02B5FC78 (+8 slot 0x9F3400); units 0x41049E18([cfg+0x3A4]) = 5 when that word is 5, else 1;
   request {base [0xA04150358], slot*units*count, slot*units, count} -> 0x40CDCC1C(req, 0x50,
   0xA04150650); pool table 0xA032DB770 + 0x50*0x70 (+8: ten node pointers); a node is
   {id<<16|index, base, size, slot, count} (+0, +8, +0x10, +0x18, +0x1C). Release 0x41046BA0
   (only caller BL 0x40E709F0) frees the handle and zeroes it and the flag.
 - Class pair 0x4105A6EC(w0) = 0xA02BC4EF4 + 4*w0 ({w, h} u16); class 2 = {3840, 2160}.
 - Readout leaves 0x4105EAD0 (table 0x7962 if [x0+8] == 0 else 0x790A, index [x0+4]), 0x4105EB14
   (0x7936): entry 3 of 0x7962 / 0x7936 and entry 14 of 0x790A are {6064, 3432}.
 - Rate selector 0x402FBE64(key, dst): key {1, 0, 2, rate} -> row 19 + rate of 0x42AC02FC
   (rows 25..27, +8 height 0x870).
 - Stop path 0x40E5AC90: x23 = x0 (0x40E5AC9C, its only write before the BL 0x40E5AD54).
 - Page rows: 0x3109..0x310B rows 12-14 (records {2, 6..8, 3}, label 0x448, forced hides
   0x4058F850/F86C/F888); twins 0x3110..0x3112 rows 24-26 (records {2, 6..8, 2}).

Records (one all-or-none set 'hevc', needs_q; install order = rank). Each new adapter passes
through unless hv_on (G10 LIVE or DRAINING, the reservation latch, the same handle held), except
the reservation itself (which makes the decision), the three show records (page shown for
H.265 8-bit) and the seven display records (summary value, i-menu tile and the shooting-screen
frame-size indicator: a short 3:2 text while
G10 and G2 are LIVE and the stored word chooses the current slots' pair; before each stock bind,
in every phase, a widget left at one of those texts is put back; nothing stored changes). Partial installs are safe: without the reservation record no session is ever on;
with it and without others, the four-slot ring holds stock geometry (fits)."""
from . import Code, Data, Asset, bl_word

RESV, RESV_BL = 0x41046A6C, 0x40E705BC
PAIR = 0x4105A6EC
PAIR_BL = (0x40E7EB10, 0x4104452C, 0x41058BCC, 0x41058E20, 0x4105A338, 0x4105EE5C, 0x4105F1E4)
PAIR_B = 0x40412770
WRITER, REG_BL, BLD_BL = 0x40C71E68, 0x40CC56A0, 0x40CC4E60
STOPFN, STOP_BL = 0x40CC493C, 0x40E5AD54
EAD0, EAD0_SITES = 0x4105EAD0, (0x41054498, 0x41054E68, 0x41054F50, 0x41055374, 0x410555F8)
EB14, EB14_SITES = 0x4105EB14, (0x41054D38, 0x41054E20)
RATE, RATE_BL, RATE_B = 0x402FBE64, (0x402FCD78, 0x402FD5AC, 0x402FFE0C), 0x402FB934
NCTG_101, NCTG_101_AT = 0x40707244, 0xA029936F0
NCTG_W, NCTG_W_AT = 0x40706F18, 0xA029934B0     # two-class stage only: NCTG width getter word (G10 does not take it)
SHOW_SITESL = ((0x4058FB98, 0x31A8, 117, 0x31FC), (0x4058FBB4, 0x31A9, 118, 0x31FD), (0x4058FBD0, 0x31AA, 119, 0x31FE))   # two-class stage only
ROW_STATE = 0x403C2F78
SHOW_SITES = ((0x4058F850, 0x3109, 12, 0x3110), (0x4058F86C, 0x310A, 13, 0x3111), (0x4058F888, 0x310B, 14, 0x3112))
SHOW_SITES10 = ((0x4058F8A4, 0x311A, 36, 0x3121), (0x4058F8C0, 0x311B, 37, 0x3122), (0x4058F8DC, 0x311C, 38, 0x3123))
TEXT_SLOTS = (240, 241, 242, 243, 244, 245)   # 240..242 page / i-menu title labels, 243..245 short labels
FIND = 0x4052C900                  # (page, row id, child id) -> child widget (lookup)
SUM_FIND_BL, SUM_NEXT_BL = 0x405963F4, 0x4059653C   # around the summary bind bl 0x4040A1AC at 0x4059652C (G3's word)
TILE_CELL, TILE_CELL_BL = 0x404FC354, 0x404EDC50   # before the tile bind bl 0x40409F44 at 0x404EDCDC (G3's word)
TILE_DONE, TILE_DONE_BL = 0x404EDD80, 0x404EDCE4   # right after it
SET_COLOUR = 0x40409F64            # (widget, colour) -> +0x18, as the stock text tiles call it
LV_SET = 0x4042A4B0                # (element, item, icon, colour): live-view item icon bind (widget = item + 0x40)
LV_FILL_BLS = (0x40435A58, 0x40435AE4)   # in 0x40435914: the fill call (usual path, display-type-2 path)
LV_OUTLINE_B = 0x40435A7C          # in 0x40435914: the outline call (usual path, tail b)
REDRAW, FONT, TINT = 0x404057A8, 0x406C8A9C, 0x4040A304   # (widget, 1); (style) -> font; (widget, colour)
LABELS = ('[3:2] 3840x2560;  30p', '[3:2] 3840x2560;  25p', '[3:2] 3840x2560;  24p')
TERMS = {6: 0xAA, 7: 0xC3, 8: 0xCC}          # H.265 8-bit UHD rate -> binding term (with bit 20)
ASSET = (0x401F0000, 0x401F0100)
STOCK_CALLS = {'stock_hv_resv': RESV, 'stock_hv_pair': PAIR, 'stock_hv_writer': WRITER, 'stock_hv_stop': STOPFN,
               'stock_hv_ead0': EAD0, 'stock_hv_eb14': EB14, 'stock_hv_rate': RATE, 'stock_hv_nctg_101': NCTG_101,
               'stock_hv_find': FIND, 'stock_hv_tcell': TILE_CELL, 'stock_hv_tdone': TILE_DONE,
               'stock_hv_colour': SET_COLOUR, 'stock_hv_lvset': LV_SET, 'stock_hv_redraw': REDRAW,
               'stock_hv_font': FONT, 'stock_hv_tint': TINT}


def b_word(at, callee):
    return 0x14000000 | (((callee - at) >> 2) & 0x3FFFFFF)


def _records(ten=False, large=False):
    out = []

    def code(at, callee, symbol, link, purpose):
        out.append(Code(address=at, old=(bl_word if link else b_word)(at, callee), symbol=symbol, link=link, cls='A',
                        wrapper='C', purpose=purpose, set='hevc', rank=len(out) + 1, needs_q=True, all_or_none=True,
                        stores=True))
    # Readers first, the reservation (the only decision) after them: while the set is partly
    # installed no session can be on.
    for at in PAIR_BL:
        code(at, PAIR, 'g10_hv_pair', True, 'class pair call: bl 0x4105A6EC -> bl g10_hv_pair (class 2 -> {3840, 2560} in the H.265 3:2 session)')
    code(PAIR_B, PAIR, 'g10_hv_pair', False, 'class pair tail: b 0x4105A6EC -> b g10_hv_pair (call-and-return; same rule)')
    code(REG_BL, WRITER, 'g10_hv_reg', True, 'registration writer call: bl 0x40C71E68 -> bl g10_hv_reg (UHD descriptor -> 3840x2560 sizes, session only)')
    code(BLD_BL, WRITER, 'g10_hv_bld', True, 'builder writer call: bl 0x40C71E68 -> bl g10_hv_bld (UHD descriptor -> 3840x2560 sizes, session only)')
    code(STOP_BL, STOPFN, 'g10_hv_stop', True, 'stop class call: bl 0x40CC493C -> bl g10_hv_stop (class 3 -> 2 for the session surface of 2560 rows)')
    for at in EAD0_SITES:
        code(at, EAD0, 'g10_hv_ead0', True, 'readout leaf 0x4105EAD0 call: {6064, 3432} -> 4040 rows for entry 3 (0x7962) / 14 (0x790A), session only')
    for at in EB14_SITES:
        code(at, EB14, 'g10_hv_eb14', True, 'readout leaf 0x4105EB14 call: {6064, 3432} -> 4040 rows for entry 3, session only')
    for at in RATE_BL:
        code(at, RATE, 'g10_hv_rate', True, 'rate-row selector call: bl 0x402FBE64 -> bl g10_hv_rate (UHD 8-bit 30/25/24p row copy height 0x870 -> 0xA00, session only)')
    code(RATE_B, RATE, 'g10_hv_rate', False, 'rate-row selector tail: b 0x402FBE64 -> b g10_hv_rate (call-and-return; same rule)')
    out.append(Data(address=NCTG_101_AT, old=NCTG_101, symbol='g10_hv_nctg_101', cls='D', wrapper='C',
                    purpose='NCTG tag 0x101 getter word: 0x40707244, then record +0xC4 {3840, 2160} -> {3840, 2560} (main file, mode 2, session only)',
                    set='hevc', rank=len(out) + 1, needs_q=True, all_or_none=True, stores=True))
    if large:
        out.append(Data(address=NCTG_W_AT, old=NCTG_W, symbol='g10_hv_nctg_w', cls='D', wrapper='C',
                        purpose='NCTG width getter word: 0x40706F18, then record +0xA4 5376 -> 4800 (main file, mode 7, large-class session only)',
                        set='hevc', rank=len(out) + 1, needs_q=True, all_or_none=True, stores=True))
    for at, rid, idx, twin in SHOW_SITES + (SHOW_SITES10 if ten else ()):
        code(at, ROW_STATE, 'g10_hv_show', True,
             f'frame-size page forced hide of row {rid:#x} (index {idx}): bl 0x403C2F78 -> bl g10_hv_show (G10/G2 LIVE, H.265 {"10" if rid >= 0x311A else "8"}-bit: '
             f'child 0x4DC0 = twin {twin:#x}\'s icon, row widget = its 3:2 text slot, state 0)')
    for at, rid, idx, twin in (SHOW_SITESL if large else ()):
        code(at, ROW_STATE, 'g10_hv_show', True,
             f'frame-size page forced hide of row {rid:#x} (index {idx}): bl 0x403C2F78 -> bl g10_hv_show (G10/G2 LIVE, H.265 10-bit only: '
             f'child 0x4DC0 = 5.4K twin {twin:#x}\'s icon, row widget = its large-class 3:2 text slot 296..298, state 0)')
    code(SUM_FIND_BL, FIND, 'g10_hv_sumfind', True,
         'Video recording menu: lookup of row 0x2EE5\'s value child before its bind: bl 0x4052C900 -> bl g10_hv_sumfind '
         '(display only, every phase: stock, then a child left at a short 3:2 text slot 243..245 cleared)')
    code(SUM_NEXT_BL, FIND, 'g10_hv_sum', True,
         'Video recording menu: the next lookup (row 0x31B8) after that bind: bl 0x4052C900 -> bl g10_hv_sum (display only: '
         'the child holding UHD icon 0x10F3/0x10F1/0x10EF -> short 3:2 text slot 243..245 while the stored choice names the current pair)')
    code(TILE_CELL_BL, TILE_CELL, 'g10_hv_tcell', True,
         'i-menu tile refresh: cell value call before the bind: bl 0x404FC354 -> bl g10_hv_tcell (display only, every phase: '
         'the element x19 left at a short 3:2 text slot 243..245 cleared, then stock)')
    code(TILE_DONE_BL, TILE_DONE, 'g10_hv_tile', True,
         'i-menu tile refresh: call after the bind: bl 0x404EDD80 -> bl g10_hv_tile (display only: the element holding UHD '
         'strip icon 0x767/0x763/0x75F -> short 3:2 text slot 243..245 while the stored choice names the current pair, then stock)')
    for at in LV_FILL_BLS:
        code(at, LV_SET, 'g10_hv_lvf', True,
             'shooting-screen frame-size indicator, fill item: bl 0x4042A4B0 -> bl g10_hv_lvf (display only: element 0x22 item 1; '
             'every phase a widget left at a short 3:2 text slot 243..245 cleared before stock; after it, UHD fill 0x767/0x763/0x75F '
             '-> that text slot while the stored choice names the current pair)')
    code(LV_OUTLINE_B, LV_SET, 'g10_hv_lvo', False,
         'shooting-screen frame-size indicator, outline item: b 0x4042A4B0 -> b g10_hv_lvo (call-and-return; display only: element '
         '0x22 item 0 cleared after stock while item 1 shows the matching short 3:2 text)')
    code(RESV_BL, RESV, 'g10_hv_resv', True,
         'id 0x50 reservation call: bl 0x41046A6C -> bl g10_hv_resv (the session decision: for the stored H.265 3:2 choice, '
         'slot word 0xC70000 during the call and count 4; latch and handle only for the admitted four-slot reservation)')
    for at, target, symbol, link in (
            (0x4105BB18, 0x4105E708, 'g10_lv_mode', False),
            (0x40F76EEC, 0x4105E8C8, 'g10_fe_mode', True),
            (0x40F79254, 0x4105E8C8, 'g10_fe_mode', True),
            (0x4105DF5C, 0x4105E170, 'g10_t_daa0', False),
            (0x4105E24C, 0x4163B5C0, 'g10_sz_h265_4k', True)):
        code(at, target, symbol, link, 'C2.01 true 3:2 sensor/ISP and 4K size correction')
    return tuple(out)


STOCK_CALLS.update(stock_og_lv_mode=0x4105E708, stock_og_fe_mode=0x4105E8C8,
                   stock_og_sz_e170=0x4105E170, stock_pool_destroy=0x40CDC2D4,
                   stock_pool_init=0x40CDC0DC)

RECORDS = _records()
# The 10-bit stage (s7-oghevc10, built with -DZ63_OG_HEVC10 as well): the same records plus the
# forced hides of the hidden 10-bit rows 0x311A..0x311C (twins 0x3121..0x3123, rows 48-50), placed
# before the reservation. The other records serve both file types under that switch: registration
# 10-bit form (stride 0x1400), rate rows 49..51 (key {1, 1, 2, rate}), the builder's 10-bit values.
RECORDS10 = _records(ten=True)
# The two-class stage (s7-oghevcl, all three defines): the 10-bit records plus the large class's NCTG
# width word and the forced hides of rows 0x31A8..0x31AA (shown on the H.265 10-bit page only). The other records serve both classes under that switch (class-checked in the C).
RECORDS_L = _records(ten=True, large=True)
TEXT_SLOTS_L = TEXT_SLOTS + (296, 297, 298)
ASSETS = (Asset(ASSET[0], ASSET[1], 'H.265 3:2: class pair {3840, 2560} and the three row labels'),)
STOCK_CALLS_L = dict(STOCK_CALLS, stock_hv_nctg_w=NCTG_W)
