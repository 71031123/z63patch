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
"""G2, shared menu and settings saves.

G2 owns the patch's video-menu rows, their sub-pages, the text slots that label them and the one
persistence path of the gate (native/arm_time/save_api.h, with the save-result observer). It reads
the settings word 0xA03F0EEF4 as stored (never the published copy) and writes it only through
z63s_commit. Native code: native/arm_time/groups/menu.c.

Records (6 plus the core's page record P, video-menu set 1, rank 1):
  events  data64 0xA028CAE28  -> z63_g2_events (48 event-table pointers, asset)   video_menu rank 2
  count   u16    0xA028CAE30  0x2D -> 0x30 (48 rows)                           video_menu rank 3
  refresh site video_refresh 0xA028F5600 (core adapter; hook z63h_video_refresh_g2) video_menu rank 4
  entry   data64 0xA028F55E0  -> z63_g2_video_entry                               video_menu rank 5
  sub     data64 0xA028F5928  -> z63_g2_sub_entry                                 video_menu rank 6
  save    code32 0x41003A7C   bl 0x41003538 -> bl z63_g2_save_result (TX0 pin, no Q)
The core copies the 48-row template z63_g2_rows to page +0 when G2 is selected (rows=...).
Install runs P, events, count, refresh, entry, sub; restore the reverse, so every intermediate
count is at most the length of the arrays in place (45 or 48).

Rows (fixed whatever the composition, so G2's bytes never depend on it): the 45 stock rows with
three rows inserted after the stock N-RAW quality row (index 9), made from it:
  10 quality   item 10675  label 252 value 253   always enabled (it holds "Reset patch settings")
  11 desqueeze item 11677  label 260 value 261   enabled only while G7 is live
  12 log type  item 11763  label 276 value 277   enabled only while G8 is live
Every inserted row and option uses an item id that no stock row uses (checked against the image
in tests/test_arm_time_s7_menu.py; the old layout's 11699..11713 are stock ids, see the report).

Contract for the groups whose settings G2 shows and saves (G4, G5, G6, G7, G8; G10 saves its own
field through save_api.h). Groups cannot call each other's code, so the contract is data only:

 1. The field. Each group owns one field of the shared v2/v3 record (native/feature_settings.c,
    Z63_SETTINGS_SHARED_V3): G4 `prores` (word bits 8-9), G5 `h265` (10-12), G7 `desqueeze`
    (13-15), G8 `log_colour` (16-17), G6 `nraw` (18-19, meaningful in a v3 record only), G10
    `open_gate` (20). A consumer reads only its own field, from z63g_effective() inside an ACT
    hold, decoded with z63_settings_decode (FOREIGN or EMPTY = its default 0, which is stock).
    G2 never writes another bit; every save keeps the other fields and the low byte (Nikon's).
 2. Liveness. A group's row or options are live in G2's menu exactly when z63g_phase(page, id)
    is nonzero for that group (selected at arming, LIVE or DRAINING, not broken). Otherwise the
    row shows "Off" and is greyed (desqueeze, log), its parent guard refuses the sub-page, and
    the quality sub-page lists only "Reset patch settings". A save of a group's field is admitted
    (z63s_commit, TX0) only while that group is LIVE, so an unarmed group's field never changes.
    Nothing has to be declared by the other group: it attaches by being armed.
 3. Where the choices are. The quality row's sub-page follows the recording file type read from
    Z63_SLOT_FILE_TYPE (0xA03F0EEE0): type 4 -> G4 grades HQ/Standard/LT/Proxy (prores 0-3);
    types 2 and 3 -> G5 tiers 100/60/45/30/20 % (h265 0-4); type 6 -> G6 tiers High/Fine/Normal/
    Basic (nraw 0-3, saved as a v3 record, only within Nikon's class: High/Fine while key
    0x05000F55 (slot Z63_SLOT_KEY_0F55) and key 0x0400201B are 1, Normal/Basic while both are
    0; G2 never calls the stock setter, so a change of class stays with the stock N-RAW row);
    any other type -> no options. "Reset patch settings" is always the last option and
    clears bits 8-31 through the same save. The desqueeze row (G7) offers 8 ratios
    (desqueeze 0-7), the log row (G8) N-Log/S-Log3/Log3G10 (log_colour 0-2).
 4. Labels. G2 draws every label and value into its own text slots 252-281. A group that needs a
    different label set (G4/G5 target-rate labels, G8's tone page) is a core change; it does
    not write G2's slots.
 5. Publication. G2 does not publish. The core publishes the stored word at the armed poll (
    under Q, or after 4 polls of native idle when every selected group has movie_publish), so a
    consumer sees a new value at its next ACT hold after a save. G2 sets movie_publish=True: it
    never reads the published word (it shows the stored one), so publication timing cannot change
    anything G2 does during a recording.

Stock-derived tables (the 45 stock rows, the 45 stock event pointers, the stock N-RAW-row
transition table, the stock sub-page elements, option row and OK transition table) are not in
the repository: they are generated at build time from the user's own MAIN (SHA-256 checked) into
a header the compiler force-includes: Group.stock_header names stock_header() below, and
gate.link_group writes its output into the build's temporary directory and passes -include
(this replaced the tempdir cache of G2-REQUESTS R1). menu.c refuses to
compile without it. The generated bytes are a pure function of the stock image, so the group's code
and asset hashes do not depend on where the image was found."""
import hashlib
import struct
import json
import os
from pathlib import Path

from . import Group, Code, Data, Value16, Shared, Entry, Asset, Sanitise, SAVE_TERM, VIDEO_MENU_SET, bl_word

STAGES = {'s7-menu': ('marker', 'menu'), 's7-menu-h265': ('marker', 'menu', 'h265'),
          's7-blackseq-optin-row': ('marker', 'menu_optin', 'blacklevel_seq_optin')}

MAIN_SHA256 = '236bbd874e0942fd91fb54a99af456f4ebcc0fd966af930753c43efd1839fe87'
BASE, DATA_VA, DATA_OFFSET = 0x40160000, 0xA02808000, 0x5095000
VIDEO_ROWS, VIDEO_EVENTS, VIDEO_COUNT = 0xA028CAE20, 0xA028CAE28, 0xA028CAE30
ROWS_STOCK, EVENTS_STOCK = 0x43CB3868, 0x43CB4028
SUB_PAGE = 0xA028CB2C0
SUB_STOCK = (0x43CB7C58, 0x43CB7D68, 0x43CB7DC0, 2)        # elements, items, events, count
VIDEO_ENTRY, VIDEO_ENTRY_STOCK = 0xA028F55E0, 0x40595E3C
SUB_ENTRY, SUB_ENTRY_STOCK = 0xA028F5928, 0x4058FDC0
# C2.01 Setup Menu (byte-verified against stock_c201_main.raw, S45 B3)
SETUP_PAGE, SETUP_ROWS, SETUP_EVENTS, SETUP_COUNT = 0xA028D5590, 0xA028D55A0, 0xA028D55A8, 0xA028D55B0
SETUP_ROWS_STOCK, SETUP_EVENTS_STOCK = 0x43E2A6F0, 0x43E2AF88
SETUP_ENTRY, SETUP_ENTRY_STOCK = 0xA028F9848, 0x405C1910
SETUP_REFRESH, SETUP_REFRESH_STOCK = 0xA028F9868, 0x405C1B24
SETUP_SET = 'setup_menu'
OBSERVER = 0x41003A7C
OBSERVER_OLD = bl_word(OBSERVER, 0x41003538)                  # bl 0x41003538
ASSET = (0x401A6000, 0x401AB000)
OPEN_SUBPAGE, OK_EVENT, PARENT_GUARD, GUARD_2AE = 0x119, 691, 0x403C2D14, 0x403C2D0C
# Item ids G2 puts in rows (checked against every stock row by the tests).
ITEMS = dict(ITEM_VIDEO=10675, ITEM_OPT_0=11601, ITEM_OPT_1=11603, ITEM_OPT_2=11671, ITEM_OPT_3=11673,
             ITEM_OPT_4=11675, ITEM_RESET=11717, ITEM_DESQ=11677, ITEM_DQ_0=11679, ITEM_DQ_1=11681,
             ITEM_DQ_2=11683, ITEM_DQ_3=11685, ITEM_DQ_4=11719, ITEM_DQ_5=11749, ITEM_DQ_6=11751,
             ITEM_DQ_7=11761, ITEM_LOG=11763, ITEM_LG_0=11605, ITEM_LG_1=11780, ITEM_LG_2=11720,
             ITEM_PROBE_MENU=0x4DD5, ITEM_PROBE_0=0x4DD6, ITEM_PROBE_1=0x4DD7,
             ITEM_PROBE_2=0x4DD8, ITEM_PROBE_3=0x4DD9)
TEXT_SLOTS = (252, 253, 254, 255, 256, 257, 258, 259, 260, 261, *range(262, 270), 273, 274, 275, 276, 277, 278, 279, 280, 281, 282, 283, 284)


def load_setup_abi(manifest=None):
    """Explicit trusted Flash-base input; absence retains stock-only test mode.

    An explicitly named missing/invalid manifest is always fatal. Default discovery is
    workspace-local out/cardloader_manifest.json. Never infer base VAs from stock.
    """
    source = manifest or os.environ.get('Z63_CARDLOADER_MANIFEST')
    if source == 'stock':
        return None
    path = Path(source) if source else Path(__file__).resolve().parents[2] / 'out/cardloader_manifest.json'
    if not source and not path.exists():
        return None
    doc = json.loads(path.read_text(encoding='utf-8-sig'))
    target = doc.get('target', {})
    if target.get('firmware') != 'C2.01' or target.get('stock_eg_sha256') != MAIN_SHA256:
        raise ValueError('Flash setup ABI: exact C2.01 target required')
    abi = doc['setup_abi']
    num = lambda v: int(v, 0) if isinstance(v, str) else int(v)
    out = {k: num(abi[k]) for k in ('setup_rows_va', 'setup_events_va', 'setup_count',
           'setup_entry_va', 'setup_refresh_va', 'sub_entry_va', 'row50_event_ptr')}
    out['row50_record'] = tuple(num(v) for v in abi['row50_record'])
    out['reserved_text_slots'] = tuple(num(v) for v in abi['reserved_text_slots'])
    ids = {k: num(v) for k, v in abi['item_ids'].items()}
    if out['setup_count'] != 51 or ids.get('ITEM_SAPP_MENU') != 0x4DD0:
        raise ValueError('Flash setup ABI: expected 51 rows and ITEM_SAPP_MENU=0x4DD0')
    row = out['row50_record']
    if len(row) != 11 or not all(0 <= v < 2**32 for v in row) or (row[6] != 0x4DD0 or row[0] != 250 or row[5] != 251):
        raise ValueError('Flash setup ABI: invalid row50 record')
    if not {250, 251, 296, 297, 298} <= set(out['reserved_text_slots']) <= {250, 251, 296, 297, 298, 299}:
        raise ValueError('Flash setup ABI: reserved text slots differ')
    for key in ('setup_rows_va', 'setup_events_va', 'row50_event_ptr'):
        if not 0x40196000 <= out[key] < 0x401A0000 or out[key] % 4:
            raise ValueError('Flash setup ABI: table outside base rodata: ' + key)
    for key in ('setup_entry_va', 'setup_refresh_va', 'sub_entry_va'):
        if not (0x40194180 <= out[key] < 0x40194EE0 or 0x40196000 <= out[key] < 0x401A0000) or out[key] % 4:
            raise ValueError('Flash setup ABI: handler outside base text: ' + key)
    return out


def setup_baseline(abi):
    if abi is None:
        return {}
    return dict(zip((SETUP_ROWS, SETUP_EVENTS, SETUP_COUNT, SETUP_ENTRY, SETUP_REFRESH, SUB_ENTRY),
                    (abi['setup_rows_va'], abi['setup_events_va'], 51, abi['setup_entry_va'],
                     abi['setup_refresh_va'], abi['sub_entry_va'])))


SETUP_ABI = load_setup_abi()
BASELINE = setup_baseline(SETUP_ABI)
SETUP_LENGTH = 52 if SETUP_ABI else 51


def off(va):
    if BASE <= va < BASE + DATA_OFFSET:
        return va - BASE
    if DATA_VA <= va < DATA_VA + 0x3D9028:
        return va - DATA_VA + DATA_OFFSET
    raise ValueError(f'unmapped {va:#x}')


def _need(ok, why):
    if not ok:
        raise ValueError(f'G2 stock tables: {why}')


def stock_tables(stock):
    """The stock-derived inputs of G2's tables, read and checked from the user's MAIN."""
    _need(hashlib.sha256(stock).hexdigest() == MAIN_SHA256, 'stock C2.01 MAIN required')
    q = lambda va: struct.unpack_from('<Q', stock, off(va))[0]
    _need((q(VIDEO_ROWS), q(VIDEO_EVENTS), struct.unpack_from('<H', stock, off(VIDEO_COUNT))[0]) == (ROWS_STOCK, EVENTS_STOCK, 45),
          'video page words')
    _need((q(SUB_PAGE + 8), q(SUB_PAGE + 16), q(SUB_PAGE + 24), struct.unpack_from('<H', stock, off(SUB_PAGE + 32))[0]) == SUB_STOCK,
          'sub-page descriptor')
    _need((q(VIDEO_ENTRY), q(VIDEO_ENTRY + 0x20), q(SUB_ENTRY)) == (VIDEO_ENTRY_STOCK, 0x40596140, SUB_ENTRY_STOCK), 'handler words')
    _need(struct.unpack_from('<I', stock, off(OBSERVER))[0] == OBSERVER_OLD, 'observer call')
    rows = [struct.unpack_from('<11I', stock, off(ROWS_STOCK + 44 * i)) for i in range(45)]
    events = list(struct.unpack_from('<45Q', stock, off(EVENTS_STOCK)))

    def table(at):
        out = []
        for i in range(80):
            r = struct.unpack_from('<4Q', stock, off(at + 32 * i))
            out.append(r)
            if r[0] == 1010:
                return out
        raise ValueError('G2 stock tables: unterminated event table')
    nraw = table(events[9])
    opens = [r for r in nraw if r[3] == OPEN_SUBPAGE]
    _need(opens and all(r[2] in (0, PARENT_GUARD) for r in opens), 'N-RAW row transitions')
    _need(rows[9][6] == 0x31B5, 'stock row 9 is not the N-RAW quality row')
    elements = [struct.unpack_from('<17I', stock, off(SUB_STOCK[0] + 68 * i)) for i in range(4)]
    _need(sum(1 for e in elements if e[1] == 1) == 1, 'sub-page title element')
    item = struct.unpack_from('<11I', stock, off(SUB_STOCK[1]))
    sub = table(q(SUB_STOCK[2]))
    ok = {r[1] for r in sub if r[0] == OK_EVENT}
    _need(len(ok) == 1 and next(iter(ok)), 'ambiguous OK action')
    _need((q(SETUP_ROWS), q(SETUP_EVENTS), struct.unpack_from('<H', stock, off(SETUP_COUNT))[0]) ==
          (SETUP_ROWS_STOCK, SETUP_EVENTS_STOCK, 50), 'setup page words')
    _need((q(SETUP_ENTRY), q(SETUP_REFRESH)) == (SETUP_ENTRY_STOCK, SETUP_REFRESH_STOCK), 'setup handler words')
    setup_rows = [struct.unpack_from('<11I', stock, off(SETUP_ROWS_STOCK + 44 * i)) for i in range(50)]
    setup_events = list(struct.unpack_from('<50Q', stock, off(SETUP_EVENTS_STOCK)))
    return dict(rows=rows, events=events, nraw=nraw, elements=elements, item=item, sub=sub, ok=next(iter(ok)),
                setup_rows=setup_rows, setup_events=setup_events)


def stock_header(stock):
    """The generated C header (X-macros of the stock tables) for native/arm_time/groups/menu.c."""
    t = stock_tables(stock)
    u = lambda v: f'{v:#x}u'
    ull = lambda v: f'{v:#x}ull'
    lines = ['/* Generated by z63patch/gate_groups/menu.py from the stock C2.01 MAIN at build time. Not in the',
             ' * repository. */', '#define Z63_G2_STOCK 1']
    for i, r in enumerate(t['rows']):
        lines.append(f'#define Z63_G2_ROW_{i}(X) X({",".join(u(w) for w in r)})')
    for i, e in enumerate(t['events']):
        lines.append(f'#define Z63_G2_EVENT_{i} {ull(e)}')
    lines.append(f'#define Z63_G2_NRAW_ROWS {len(t["nraw"])}u')
    lines.append('#define Z63_G2_NRAW(X) ' + ' '.join(f'X({",".join(ull(w) for w in r)})' for r in t['nraw']))
    lines.append(f'#define Z63_G2_SUB_ROWS {len(t["sub"])}u')
    lines.append('#define Z63_G2_SUB_EVENTS(X) ' + ' '.join(f'X({",".join(ull(w) for w in r)})' for r in t['sub']))
    lines.append(f'#define Z63_G2_SUB_OK {ull(t["ok"])}')
    lines.append('#define Z63_G2_ELEMENTS(X) ' + ' '.join(f'X({",".join(u(w) for w in e)})' for e in t['elements']))
    lines.append(f'#define Z63_G2_SUB_ITEM(X,slot,id) X(slot,id,{",".join(u(w) for w in t["item"])})')
    lines.append('#define Z63_G2_SETUP_ROWS(X) ' + ' '.join(f'X({",".join(u(w) for w in r)})' for r in t['setup_rows']))
    lines.append('#define Z63_G2_SETUP_EVENTS ' + ','.join(ull(e) for e in t['setup_events']))
    if load_setup_abi() != SETUP_ABI:
        raise ValueError('Flash setup ABI changed after declarations were loaded')
    lines.append(f'#define Z63_G2_SETUP_COUNT {SETUP_LENGTH}u')
    lines.append('#define Z63_G2_BASE_ROW(X) ' +
                 (f'X({",".join(u(w) for w in SETUP_ABI["row50_record"])})' if SETUP_ABI else ''))
    lines.append('#define Z63_G2_BASE_EVENT ' + (ull(SETUP_ABI['row50_event_ptr']) + ',' if SETUP_ABI else ''))
    return '\n'.join(lines) + '\n' 


_PURPOSE_SAN = 'restoration sanitiser: the sub-page descriptor left on a G2 page goes back to the stock N-RAW page'
GROUP = Group(
    id=2, name='menu', title='shared menu and settings saves',
    source='native/arm_time/groups/menu.c',
    slot=(0x401B7000, 0x401BC000),
    records=(
        Data(address=VIDEO_EVENTS, old=EVENTS_STOCK, symbol='z63_g2_events', cls='D', wrapper='S', target='data',
             set=VIDEO_MENU_SET, rank=2, needs_q=True,
             purpose='video menu event-table pointers 0xA028CAE28 -> z63_g2_events (48 rows; N-RAW row through z63_g2_open_nraw)'),
        Value16(address=VIDEO_COUNT, old=0x2D, new=0x30, cls='D', set=VIDEO_MENU_SET, rank=3, needs_q=True,
                purpose='video menu row count 0xA028CAE30: 45 -> 48'),
        Data(address=VIDEO_ENTRY, old=VIDEO_ENTRY_STOCK, symbol='z63_g2_video_entry', cls='D', wrapper='C',
             set=VIDEO_MENU_SET, rank=5, needs_q=True, stores=True,
             purpose='video menu entry handler 0xA028F55E0 -> z63_g2_video_entry (texts, then the stock entry)'),
        Data(address=SUB_ENTRY, old=BASELINE.get(SUB_ENTRY, SUB_ENTRY_STOCK), symbol='z63_g2_sub_entry', cls='D', wrapper='C',
             set=VIDEO_MENU_SET, rank=6, needs_q=True, stores=True,
             purpose='sub-page entry handler 0xA028F5928 -> z63_g2_sub_entry (G2 pages; the stock entry for every other page)'),
        Code(address=OBSERVER, old=OBSERVER_OLD, symbol='z63_g2_save_result', link=True, cls='S', wrapper='S',
             needs_q=False, stores=True, tx=1,
             purpose='settings worker save call 0x41003A7C: bl 0x41003538 -> bl z63_g2_save_result (records the result of a G2-admitted save)'),
        Data(address=SETUP_ROWS, old=BASELINE.get(SETUP_ROWS, SETUP_ROWS_STOCK), symbol='z63_g2_setup_rows', cls='D', wrapper='S', target='data',
             set=SETUP_SET, rank=1, all_or_none=True, needs_q=True,
             purpose='C2.01 Setup Menu rows 0xA028D55A0 -> z63_g2_setup_rows (base rows preserved + ITEM_PROBE_MENU 0x4DD5)'),
        Data(address=SETUP_EVENTS, old=BASELINE.get(SETUP_EVENTS, SETUP_EVENTS_STOCK), symbol='z63_g2_setup_events', cls='D', wrapper='S', target='data',
             set=SETUP_SET, rank=2, all_or_none=True, needs_q=True,
             purpose='C2.01 Setup Menu events 0xA028D55A8 -> z63_g2_setup_events (base event tables + probe)'),
        Value16(address=SETUP_COUNT, old=BASELINE.get(SETUP_COUNT, 50), new=SETUP_LENGTH, cls='D', set=SETUP_SET, rank=3, all_or_none=True, needs_q=True,
                purpose='C2.01 Setup Menu row count 0xA028D55B0: base count -> plugin count'),
        Data(address=SETUP_ENTRY, old=BASELINE.get(SETUP_ENTRY, SETUP_ENTRY_STOCK), symbol='z63_g2_setup_entry', cls='D', wrapper='C',
             set=SETUP_SET, rank=4, all_or_none=True, needs_q=True, stores=True,
             purpose='C2.01 Setup Menu entry handler 0xA028F9848 -> z63_g2_setup_entry'),
        Data(address=SETUP_REFRESH, old=BASELINE.get(SETUP_REFRESH, SETUP_REFRESH_STOCK), symbol='z63_g2_setup_refresh', cls='D', wrapper='C',
             set=SETUP_SET, rank=5, all_or_none=True, needs_q=True, stores=True,
             purpose='C2.01 Setup Menu refresh handler 0xA028F9868 -> z63_g2_setup_refresh'),
    ),
    shared=(Shared(site='video_refresh'),),
    entries=(Entry('z63_g2_open_nraw', wrapper='S', stores=True), Entry('z63_g2_open_quality', wrapper='S', stores=True),
             Entry('z63_g2_open_desqueeze', wrapper='S', stores=True), Entry('z63_g2_open_log', wrapper='S', stores=True),
             Entry('z63_g2_guard_desqueeze', wrapper='S'), Entry('z63_g2_guard_desqueeze_parent', wrapper='S'),
             Entry('z63_g2_guard_log', wrapper='S'), Entry('z63_g2_guard_log_parent', wrapper='S'),
             Entry('z63_g2_pick_quality', wrapper='A', stores=True), Entry('z63_g2_pick_reset', wrapper='A', stores=True),
             Entry('z63_g2_pick_desqueeze', wrapper='A', stores=True), Entry('z63_g2_pick_log', wrapper='A', stores=True),
             Entry('z63_g2_open_probe', wrapper='S', stores=True),
             Entry('z63_g2_guard_probe', wrapper='S'), Entry('z63_g2_guard_probe_parent', wrapper='S'),
             Entry('z63_g2_pick_probe', wrapper='A', stores=True)),
    rows=('z63_g2_rows', 48),
    assets=(Asset(ASSET[0], ASSET[1], 'G2 menu tables: 48-row template, event pointers, transitions, sub-page items'),),
    sanitise=(Sanitise(SUB_PAGE + 8, 8, SUB_STOCK[0], ASSET[0], ASSET[1], _PURPOSE_SAN + ' (elements)'),
              Sanitise(SUB_PAGE + 16, 8, SUB_STOCK[1], ASSET[0], ASSET[1], _PURPOSE_SAN + ' (items)'),
              Sanitise(SUB_PAGE + 24, 8, SUB_STOCK[2], ASSET[0], ASSET[1], _PURPOSE_SAN + ' (events)'),
              Sanitise(SUB_PAGE + 32, 2, SUB_STOCK[3], 1, 2, _PURPOSE_SAN + ' (count 1, reset only)', when=(0, 1, 2)),
              Sanitise(SUB_PAGE + 32, 2, SUB_STOCK[3], 3, 9, _PURPOSE_SAN + ' (count 3-8)', when=(0, 1, 2))),
    text_slots=TEXT_SLOTS,
    state=(0x840, 112),
    stock_calls={'stock_video_entry': VIDEO_ENTRY_STOCK, 'stock_sub_entry': BASELINE.get(SUB_ENTRY, SUB_ENTRY_STOCK), 'stock_setup_entry': BASELINE.get(SETUP_ENTRY, SETUP_ENTRY_STOCK), 'stock_setup_refresh': BASELINE.get(SETUP_REFRESH, SETUP_REFRESH_STOCK),
                 'stock_save_worker': 0x41003538, 'stock_save_request': 0x41003BC0,
                 'stock_row_value': 0x4052C900, 'stock_text_store': 0x404068F0, 'stock_text_bind': 0x4040A1AC,
                 'stock_widget_find': 0x403ADA94, 'stock_widget_show': 0x40409F74, 'stock_row_enable': 0x404054A8,
                 'stock_entry_guard': 0x403BF168, 'stock_set_cursor': 0x403C0F8C, 'stock_set_mark': 0x403C0FFC,
                 'stock_parent_guard': PARENT_GUARD, 'stock_font_cache': 0x40339E44, 'stock_language': 0x4033994C,
                 'stock_font_face': 0x40339F9C, 'stock_font_size': 0x4033A0A8, 'stock_font_align': 0x4033A170},
    save_calls={'stock_save_request': 0x41003BC0},
    install_needs_q=True, terms=(SAVE_TERM,),
    hook_stores=True,
    stock_header='z63patch.gate_groups.menu:stock_header',   # -include from the build's temporary directory (gate.link_group)
    replay_tests=('tests/test_arm_time_s7_menu.py',),
    movie_publish=True)   # G2 never reads the published word (menus show the stored word)

# ---- the stills black level opt-in row (built with -DZ63_BL_OPTIN) ----
# Custom settings: object 0x193, page record 0xA028C1F40 {+0x10 rows, +0x18 event pointers, +0x20
# count 97}, handler table 0xA028F6CB0 {+0 entry 0x4053B07C, +8 leave 0x4053B39C, +0x20 refresh}.
# Row 29 (id 0x3487, label 0x448 "Disable") is hidden by the entry's call 0x4053B150 on every pass;
# its stock event table opens object 0x1BF and no other table does. The row is re-used, unchanged in
# rodata: shown with a text-slot label while G2 and G13 are live, its event pointer replaced in a
# copy of the 97 pointers so its OK events open G2's own sub-page (object 0x119, the descriptor
# 0xA028CB2C0 every G2 page uses) with Off / On. Every other pointer, row and table stays stock.
# Two stock paths that would carry the stock id onward are closed while the row can be shown:
#  - Recent Settings records the current row on OK when its registry record is addable (custom
#    record 51 at 0xA0284ACDC: {0x3487, picker 0x3F55, page 0x193, target 0x1BF, addable 1}); the
#    addable half-word is 0 while installed, so 0x3487 never enters the stored list (key 0x481E);
#  - the page's leave handler stores the cursor's in-group offset (0xA0348A48C, key 0x18BA), and
#    the group-open handlers put the cursor back there without a hidden-row check: the wrapper
#    turns an offset naming row 29 into row 28's (same group d) after the stock leave.
CS_PAGE, CS_ROWS, CS_EVENTS_STOCK, CS_COUNT = 0xA028C1F40, 0x43B486F0, 0x43B497A0, 97
CS_EVENTS = CS_PAGE + 0x18
CS_HANDLERS, CS_ENTRY, CS_LEAVE = 0xA028F6CB0, 0x4053B07C, 0x4053B39C
CS_ROW, CS_ID, CS_LABEL, CS_TARGET = 29, 0x3487, 0x448, 0x1BF
CS_SHOW, ROW_STATE = 0x4053B150, 0x403C2F78                  # entry: bl 0x403C2F78(window, 29, 1)
CS_VALUE, ROW_VALUE = 0x4053D68C, 0x4052C900                 # refresh: bl 0x4052C900(window, 0x3487, 0x4DC0)
CS_REGISTRY = 0xA0284AADE + 51 * 10                          # custom family record 51
CS_ADDABLE = CS_REGISTRY + 8
CS_GROUP, CS_FIRST = 3, 27                                   # group d (0x42BC0E94[3] = 0x32A6, row 27)
CS_OFFSET_SET = 0x4052E988                                   # (group, offset) -> 0xA0348A48C[group]
CS_SET = 'custom_menu'
OPTIN_ITEMS = dict(ITEM_BL_0=11813, ITEM_BL_1=11815)
OPTIN_TEXT_SLOTS = (270, 271, 272)
OPEN_DONE = 0x403C2C5C                                       # the stock open handler of row 29's sub-page events
REFUSE = GUARD_2AE                                           # 0x403C2D0C: returns 0


def optin_tables(stock):
    """The stock inputs of the opt-in row, read and checked from the user's MAIN."""
    t = stock_tables(stock)
    q = lambda va: struct.unpack_from('<Q', stock, off(va))[0]
    w = lambda va: struct.unpack_from('<I', stock, off(va))[0]
    h = lambda va: struct.unpack_from('<H', stock, off(va))[0]
    _need((q(CS_PAGE + 0x10), q(CS_EVENTS), h(CS_PAGE + 0x20)) == (CS_ROWS, CS_EVENTS_STOCK, CS_COUNT), 'custom page words')
    _need((q(CS_HANDLERS), q(CS_HANDLERS + 8)) == (CS_ENTRY, CS_LEAVE), 'custom page handlers')
    rows = [struct.unpack_from('<11I', stock, off(CS_ROWS + 44 * i)) for i in range(CS_COUNT)]
    _need(rows[CS_ROW][:3] == (CS_LABEL,) * 3 and rows[CS_ROW][6] == CS_ID and [r[6] for r in rows].count(CS_ID) == 1, 'custom row 29')
    _need(rows[CS_FIRST][6] == 0x32A6 and rows[CS_ROW - 1][6] == 0x32AB, 'custom group d rows')
    _need(w(CS_SHOW - 0x18) == 0x528690E1 and w(CS_SHOW - 4) == 0x52800022 and w(CS_SHOW) == bl_word(CS_SHOW, ROW_STATE), 'hide call of row 29')
    _need(w(CS_VALUE - 0xC) == 0x528690E1 and w(CS_VALUE - 8) == 0x5289B802 and w(CS_VALUE) == bl_word(CS_VALUE, ROW_VALUE), 'refresh lookup of row 29')
    _need(struct.unpack_from('<5H', stock, off(CS_REGISTRY)) == (CS_ID, 0x3F55, 0x193, CS_TARGET, 1), 'registry record of row 29')
    events = list(struct.unpack_from(f'<{CS_COUNT}Q', stock, off(CS_EVENTS_STOCK)))
    table = []
    for i in range(80):
        r = struct.unpack_from('<4Q', stock, off(events[CS_ROW] + 32 * i))
        table.append(r)
        if r[0] == 1010:
            break
    _need(table[-1][0] == 1010, 'row 29 event table')
    opens = [r for r in table if r[3] == CS_TARGET]
    _need([r[0] for r in opens] == [0x2B3, 0x2B8, 0x2CC, 0x2DB] and all(r[1] == OPEN_DONE and r[2] == 0 for r in opens), 'row 29 transitions')
    _need(sum(1 for e in events if e == events[CS_ROW]) == 1, 'row 29 event table shared')
    return dict(t, cs_events=events, cs_table=table)


def optin_header(stock):
    """stock_header plus the opt-in row's stock tables."""
    t = optin_tables(stock)
    ull = lambda v: f'{v:#x}ull'
    ev = t['cs_events']
    lines = [stock_header(stock).rstrip('\n'),
             '#define Z63_G2_CS_EVENTS_A ' + ','.join(ull(e) for e in ev[:CS_ROW]),
             '#define Z63_G2_CS_EVENTS_B ' + ','.join(ull(e) for e in ev[CS_ROW + 1:]),
             f'#define Z63_G2_CS_ROWS {len(t["cs_table"])}u',
             '#define Z63_G2_CS_TABLE(X) ' + ' '.join(f'X({",".join(ull(v) for v in r)})' for r in t['cs_table'])]
    return '\n'.join(lines) + '\n' 


def optin_row(group, **changes):
    """`group` (G2 or one of its variants) with the stills black level opt-in row (-DZ63_BL_OPTIN_ROW): the
    record format with the opt-in markers (-DZ63_PRRAW -DZ63_BL_OPTIN, as G13's opt-in variant), the five records
    of the row, its entries, stock calls and text slots. Named `<name>_optin` unless `changes` says."""
    import dataclasses
    defines = tuple(group.defines) + tuple(d for d in ('-DZ63_PRRAW', '-DZ63_BL_OPTIN', '-DZ63_BL_OPTIN_ROW') if d not in group.defines)
    records = (
        Value16(address=CS_ADDABLE, old=1, new=0, cls='D', set=CS_SET, rank=1, all_or_none=True, needs_q=True,
                purpose='Recent Settings registry, custom record 51 (row 0x3487): addable 1 -> 0, so the re-used row id is never recorded'),
        Data(address=CS_HANDLERS + 8, old=CS_LEAVE, symbol='z63_g2_cs_leave', cls='D', wrapper='C', set=CS_SET, rank=2,
             all_or_none=True, needs_q=True, stores=True,
             purpose='custom page leave handler 0xA028F6CB8 -> z63_g2_cs_leave (stock leave, then an offset naming row 29 becomes row 28\'s)'),
        Data(address=CS_EVENTS, old=CS_EVENTS_STOCK, symbol='z63_g2_cs_events', cls='D', wrapper='S', target='data', set=CS_SET,
             rank=3, all_or_none=True, needs_q=True,
             purpose='custom page event pointers 0xA028C1F58 -> z63_g2_cs_events (97, row 29 through z63_g2_open_optin)'),
        Code(address=CS_VALUE, old=bl_word(CS_VALUE, ROW_VALUE), symbol='z63_g2_cs_value', link=True, cls='A', wrapper='C',
             set=CS_SET, rank=4, all_or_none=True, needs_q=True, stores=True,
             purpose='custom page refresh: bl 0x4052C900 (row 0x3487, 0x4DC0) -> z63_g2_cs_value (row shown: its label, no stock value)'),
        Code(address=CS_SHOW, old=bl_word(CS_SHOW, ROW_STATE), symbol='z63_g2_cs_show', link=True, cls='A', wrapper='C',
             set=CS_SET, rank=5, all_or_none=True, needs_q=True, stores=True,
             purpose='custom page entry: bl 0x403C2F78 (row 29 hidden) -> z63_g2_cs_show (G2 and G13 live: label slot 270, shown)'),
    )
    stock_calls = dict(group.stock_calls, stock_cs_row_state=ROW_STATE, stock_cs_leave=CS_LEAVE, stock_cs_offset=CS_OFFSET_SET,
                       stock_widget_value=0x40409F44, stock_widget_clear=0x40405598)
    entries = tuple(group.entries) + (Entry('z63_g2_open_optin', wrapper='S', stores=True), Entry('z63_g2_guard_optin', wrapper='S'),
                                      Entry('z63_g2_guard_optin_parent', wrapper='S'), Entry('z63_g2_pick_optin', wrapper='A', stores=True))
    fields = dict(name=f'{group.name}_optin', title=f'{group.title} with the stills black level opt-in row',
                  defines=defines, records=tuple(group.records) + records, stock_calls=stock_calls, entries=entries,
                  text_slots=tuple(group.text_slots) + OPTIN_TEXT_SLOTS,
                  stock_header='z63patch.gate_groups.menu:optin_header',
                  replay_tests=tuple(group.replay_tests) + ('tests/test_arm_time_s7_menu_optin.py',))
    fields.update(changes)
    return dataclasses.replace(group, **fields)


# The experimental H.265 3:2 stage (gate_groups.OG_HEVC_STAGE): this group with -DZ63_OG_HEVC (the
# record format with the three H.265 3:2 terms, settings_bind.h). Not in s7-all, in no package.
from . import og_hevc_variant as _og_hevc_variant   # noqa: E402
VARIANTS = (_og_hevc_variant(GROUP), _og_hevc_variant(GROUP, ten=True), _og_hevc_variant(GROUP, large=True))
# The experimental ProRes RAW quality stage (gate_groups.prores.PRRAW_STAGE): this group with
# -DZ63_PRRAW (file type 5 gets a quality page HQ/Normal, saved in G4's field). Not in s7-all.
from .prores import prraw_variant as _prraw_variant   # noqa: E402
# The stills black level opt-in row (stage s7-blackseq-optin-row, with G13's opt-in variant).
VARIANTS += (optin_row(GROUP),)
VARIANTS += (_prraw_variant(GROUP),)

# The release 0.2 all-groups stage (gate_groups.ALL2_STAGE): this group with the stage's record format
# and the stills black level opt-in row (G13 there is the opt-in variant built the same way).
from . import all2_variant as _all2_variant   # noqa: E402
VARIANTS += (optin_row(_all2_variant(GROUP), name='menu_all2'),)
