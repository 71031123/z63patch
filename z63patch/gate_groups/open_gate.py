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
"""G10, open gate: full-height FX N-RAW at 6K
(6060 x 4040 coded) and 4K (4040 x 2692 coded), 30/25/24p. One group (id 10), one translation
unit (native/arm_time/groups/open_gate.c), one state block (64 B at 0x8D0), one phase, one
integrity bit, one restore callback, one sanitise list. Built in parts that add files only.

Interface for the parts (stable from 10a; details in native/arm_time/groups/open_gate.h):
  part  module (this package)    C source (native/arm_time/groups/)   owns
  10a   open_gate.py, *_geom.py   open_gate.h, open_gate.c, *_geom.c    state, decision, og_sync,
                                                                       geometry records, budget and
                                                                       rate-row hooks, sanitise,
                                                                       restore z63r_g10
  ENT   open_gate_entries.py      open_gate_entries.c                   frame-size page [FX 3:2]
                                                                       entries
  10b   open_gate_rec.py          open_gate_rec.c                       container 2.5, NCTG/proxy 2.6,
                                                                       crop tag, proxy SPS, writers
  10c   open_gate_af.py           open_gate_af.c (.S)                   AF alias 2.8, AF area, zoom,
                                                                       lit points, display
  10d   open_gate_play.py         open_gate_play.c                      playback 2.11
  10e   (requests only)                                                site registrations, G7 peer
A part module may define RECORDS, SHARED, STOCK_CALLS, ENTRIES, SANITISE, ASSETS, DERIVED,
TEXT_SLOTS, SAVES (True if it calls z63s_commit). This module concatenates whichever exist.

Switches (change here only):
  SELECT_BY: 'frame_size_page' (the stock page's [FX 3:2] entries, part ENT).
    'quality_row' is the alternative (an On/Off row on G2's quality sub-page; G2 change, see
    G10-REQUESTS R-G10-5); with it, part ENT adds no records. The decision (bit 20 of the
    published word, og_size_word) is the same either way.
  PASS_BUDGET_CAP: the budget cap may act in pass-through. The cap is og_budget_cap()
    (PASS-safe by construction, verify_gate._pass_cap). True: it is the
    group's pass_cap, so the core's nraw_budget adapter calls it after the decide hooks in every
    phase, also with no page (G10-REQUESTS R-G10-2). False would leave it inside
    z63h_nraw_budget_g10 only (LIVE/DRAINING).
  REPLAN (re-plan build; supersedes IMMEDIATE_REPLAN below): requirement "choosing or
    leaving open gate on the frame-size page takes effect when the user exits the menu in movie view".
    One rule: every G10 reader decides from the PLAN LATCH (og_plan_kind: state +1, written with
    +0/+4/+6, read only while the movie word is 1), never from the choice. The latch follows the
    stored choice (bit 20 in a v2/v3 record with a good CRC, file type 6, size 6 or 4, rate 6..8):
      raised/switched/lowered in settled photo view by the publication callback z63p_g10 (card-
        detect poll, every count 0, Q checked by the callback), and in movie view by g10_replan at
        stock's applier call 0x40F681FC (LIVE, G2 LIVE, not recording, no ACT[2] or TX);
      lowered also by the plan post-fix when stock's chosen movie record is not one the latch
        applies to (or the record or a table word is foreign);
      cleared by the break and restore callbacks.
    Tables follow the latch at the first movie plan or g10_replan (tables first), and go back to
    stock at a photo plan. The movie-entry word (R-G10-0) no longer decides anything in G10
    geometry. movie_publish stays False.
  TWIN_COMPARE: option C (the trace's fallback), False by default. True would add g10_twin_cmp
    (second compare call 0x40F67FC4) to GROUP; with False it is built only in the variant
    open_gate_twin (stages s7-opengate-twin), for the camera emulator to decide.
  IMMEDIATE_REPLAN: (historical; superseded by REPLAN above). With movie_publish=False (README 6) the published word changes only under
    Q, so an [FX 3:2] choice made in movie view takes effect at the next movie-view entry from
    settled photo live view. The stock re-plan that runs at menu exit (old layout)
    would apply it at once only if the word were published in movie view. Hook points for a raised
    re-plan (not used): the re-plan compare epilogue 0x40F6EF2C and the applier call 0x40F681FC
   . False: no record.
    Evaluated (request: move the entry word at a successful [FX 3:2] commit over
    idle movie view so the menu-close re-plan reads it). Not enabled, three gaps:
    (1) the plan latch does not gate the live readers: the size-function value sites, leaves,
        classifier, AF and display adapters decide on og_size(), which reads the entry word; the
        first such call after the commit moves the og_sync sensor tables to open-gate rows while
        the plan record still holds the stock plan's rows (replay MenuClosePublication in
        tests/test_arm_time_s7_opengate_a.py). Whether stock calls them while the page is open is
        not established; the old layout's page-path arming froze live view.
    (2) the menu-close re-plan for a twin switch (same native size and rate) is seen only in the
        emulator; its static trigger is not traced.
    (3) the entry word is written only by publish() in the card-detect task inside the busy window
        (PUBBUSY by plain release stores, one writer); the commit runs inside the menu task's own
        TX0, so the 'every TX and ACT count 0' fence cannot hold there, and a second writer would
        need a CAS busy protocol in the core (a rule change)."""
import dataclasses
import importlib

from . import Group, Shared, SAVE_TERM

SELECT_BY = 'frame_size_page'
PASS_BUDGET_CAP = True             # The core calls og_budget_cap in every phase (R-G10-2)
IMMEDIATE_REPLAN = False           # historical: the old design; see REPLAN
REPLAN = True                      # g10_replan at 0x40F681FC (always built)
TWIN_COMPARE = False               # option C: only in the variant open_gate_twin

PARTS = ('open_gate_geom', 'open_gate_entries', 'open_gate_imenu', 'open_gate_rec', 'open_gate_af', 'open_gate_play')
# One stage for the group with every part present (each part's tests filter on its own sets), and
# the same with G7 (desqueeze) for the composition replays.
STAGES = {'s7-opengate': ('marker', 'menu', 'open_gate'),
          's7-opengate-dq': ('marker', 'menu', 'desqueeze', 'open_gate')}
if not TWIN_COMPARE:
    STAGES['s7-opengate-twin'] = ('marker', 'menu', 'open_gate_twin')
# The single deliverable recipe: the all-groups image, marker + G2..G10,
# default open-gate variant (not twin, not mark), composed as the
# all-groups integration composition. docs/using-the-patcher.md says how it is packaged.
STAGES['s7-all'] = ('marker', 'menu', 'indicators', 'prores', 'h265', 'nraw', 'desqueeze', 'log', 'viewassist', 'open_gate')

STOCK_CALLS_10A = {}
# og_sync tables (old native/open_gate.c og_sync): put back to stock at every restore pass (restoration sanitiser).
# The 6K plan record 0xA0298ECA0 and both frontend blocks are rewritten by every stock plan (the
# photo plan writes 4040 rows and block 0xA02BC8070 there itself), so they are not sanitised.
_SAN = ((0xA02BC7944, 3432, 4040, 'RAW stream source rows, area 3'),
        (0xA02BC7970, 3432, 4040, 'readout rows, area 3'),
        (0xA0298EEBE, 3432, 4038, '4K reduction record input rows (not written by stock code)'),
        (0xA0298F05A, 3432, 4038, '4K vertical block input rows (not written by stock code)'),
        (0xA0298F0B0, 2288, 2692, '4K vertical block output rows (not written by stock code)'),
        (0xA02BC820E, 3432, 4040, 'size function rectangle rows'),
        (0xA02BC80F2, 3402, 4032, '6K active rows'),
        (0xA02BC80FA, 14, 4, '6K active top'),
        (0xA02BC8112, 2268, 2688, '4K active rows'),
        (0xA02BC811A, 10, 2, '4K active top'))
# Not declared as core Sanitise entries (10 x 40 B of core table would leave the composed core with
# every group at 1,008 B free, below the 1,024 B margin): z63r_g10 puts them back itself, under
# the same rule (Q, the group's terms, known value -> stock by one bounded CAS, anything else left
# and reported). SANITISE_TABLES keeps the list for the tests and the parts.
SANITISE_TABLES = _SAN
SANITISE_10A = ()



def _parts():
    out = []
    for name in PARTS:
        try:
            out.append(importlib.import_module(f'{__package__}.{name}'))
        except ModuleNotFoundError as e:
            if e.name != f'{__package__}.{name}':
                raise
    return out


def _gather():
    parts = _parts()
    cat = lambda attr: tuple(x for m in parts for x in getattr(m, attr, ()))
    calls = dict(STOCK_CALLS_10A)
    for m in parts:
        for k, v in getattr(m, 'STOCK_CALLS', {}).items():
            if calls.get(k, v) != v:
                raise ValueError(f'G10 part {m.__name__}: stock call {k} redeclared')
            calls[k] = v
    saves = any(getattr(m, 'SAVES', False) for m in parts)
    twin = tuple(x for m in parts for x in getattr(m, 'TWIN_RECORDS', ()))
    return dict(records=cat('RECORDS') + (twin if TWIN_COMPARE else ()), twin=() if TWIN_COMPARE else twin, shared=(Shared(site='nraw_budget'), Shared(site='nraw_copy')) + cat('SHARED'),
                stock_calls=calls, entries=cat('ENTRIES'), sanitise=SANITISE_10A + cat('SANITISE'),
                assets=cat('ASSETS'), derived=cat('DERIVED'), text_slots=cat('TEXT_SLOTS'), saves=saves)


_G = _gather()
from . import TARGET as _TARGET
_SAVE = {'stock_save_request': 0x41003AC8 if _TARGET == 'c200' else 0x41003BC0} if _G['saves'] else {}

_C200_MAP = {
    0x40429bec: 0x40429be4, 0x404793e4: 0x404792a0, 0x40480568: 0x40480424, 0x40480570: 0x4048042c,
    0x40486a04: 0x404868c0, 0x40486a98: 0x40486954, 0x4048eec0: 0x4048ed7c, 0x4048f0dc: 0x4048ef98,
    0x4048fa8c: 0x4048f948, 0x404905d8: 0x40490494, 0x404c5e28: 0x404c5cc8, 0x404fb2c4: 0x404fb164,
    0x404fb4c8: 0x404fb368, 0x40504c14: 0x40504ab4, 0x40504c88: 0x40504b28, 0x40505d08: 0x40505ba8,
    0x40505eb0: 0x40505d50, 0x40505ec4: 0x40505d64, 0x40505f68: 0x40505e08, 0x40505f70: 0x40505e10,
    0x40506010: 0x40505eb0, 0x40508b8c: 0x40508a2c, 0x4052c900: 0x4052c7a0, 0x4058f824: 0x4058f6c0,
    0x4058f834: 0x4058f6d0, 0x4058f8f8: 0x4058f794, 0x4058f914: 0x4058f7b0,
    0x4058f930: 0x4058f7cc, 0x4058f94c: 0x4058f7e8, 0x4058f968: 0x4058f804,
    0x4058f9bc: 0x4058f858, 0x4058f9d8: 0x4058f874,
    0x4058f9f4: 0x4058f890, 0x4058fa10: 0x4058f8ac, 0x4058fa2c: 0x4058f8c8, 0x4058fd9c: 0x4058fc38,
    0x405938f0: 0x4059378c, 0x406f065c: 0x406f04f0, 0x40706fa8: 0x40706dec, 0x40707404: 0x40707248,
    0x40707d28: 0x40707b6c, 0x40747278: 0x40746fa8, 0x40747dbc: 0x40747aec, 0x4074800c: 0x40747d3c,
    0x40749cb0: 0x407499e0, 0x40749d24: 0x40749a54, 0x40749da4: 0x40749ad4, 0x407e0558: 0x407e0288,
    0x407e05e4: 0x407e0314, 0x407e3474: 0x407e31a4, 0x407e435c: 0x407e408c, 0x407e50d4: 0x407e4e04,
    0x407e7d28: 0x407e7a6c, 0x407e847c: 0x407e81c0, 0x407e8d4c: 0x407e8a90, 0x407e8db0: 0x407e8af4,
    0x407e9a4c: 0x407e9790, 0x407f1974: 0x407f16b8, 0x407f19bc: 0x407f1700, 0x407f1a34: 0x407f1778,
    0x407f1a64: 0x407f17a8, 0x407f3a44: 0x407f3788, 0x407f3ae4: 0x407f3828, 0x407f4678: 0x407f43bc,
    0x407f6158: 0x407f5e9c, 0x407faad8: 0x407fa81c, 0x407fb5c0: 0x407fb2f4, 0x408088ac: 0x408085e0,
    0x40808be8: 0x4080891c, 0x4081f9dc: 0x4081f710, 0x408a9258: 0x408a8f0c, 0x40cef168: 0x40cef158,
    0x40d32f74: 0x40d32f64, 0x40e7a10c: 0x40e7a0f4, 0x40e7a174: 0x40e7a15c, 0x40eb4de0: 0x40eb4db8,
    0x40eb4e84: 0x40eb4e5c, 0x40f0c0b0: 0x40f0c088, 0x40f0c1d8: 0x40f0c1b0, 0x40f0ffe0: 0x40f0ffb8,
    0x40f10d24: 0x40f10cfc, 0x40f14e98: 0x40f14e68, 0x40f1605c: 0x40f1602c, 0x40f18cf8: 0x40f18cc8,
    0x40f18d14: 0x40f18ce4, 0x40f18d2c: 0x40f18cfc, 0x40f19690: 0x40f19660, 0x40f1a324: 0x40f1a2f4,
    0x40f1aa7c: 0x40f1aa4c, 0x40f1ac60: 0x40f1ac30, 0x40f1ad44: 0x40f1ad14, 0x40f1be68: 0x40f1be38,
    0x40f1c73c: 0x40f1c70c, 0x40f1c8a0: 0x40f1c870, 0x40f1d6b4: 0x40f1d684, 0x40f1e0ec: 0x40f1e0bc,
    0x40f1e9b0: 0x40f1e980, 0x40f1fa28: 0x40f1f9f8, 0x40f1fb44: 0x40f1fb14, 0x40f286ac: 0x40f2867c,
    0x40f67fc4: 0x40f67f78, 0x40f681fc: 0x40f681b0, 0x40f6e8f4: 0x40f6e8ac, 0x40f6f014: 0x40f6efcc,
    0x41003bc0: 0x41003ac8, 0x4104e4a8: 0x4104dfec, 0x4104e528: 0x4104e06c, 0x4104e67c: 0x4104e1c0,
    0x4104e6b4: 0x4104e1f8, 0x4104f06c: 0x4104ebb0, 0x4104f084: 0x4104ebc8, 0x4104f09c: 0x4104ebe0,
    0x4104f0b4: 0x4104ebf8, 0x4104f124: 0x4104ec68, 0x4104f1a8: 0x4104ecec, 0x4104f220: 0x4104ed64,
    0x4104f258: 0x4104ed9c, 0x4104f47c: 0x4104efc0, 0x4104f490: 0x4104efd4, 0x4104f4a4: 0x4104efe8,
    0x4104f4b8: 0x4104effc, 0x4104f610: 0x4104f154, 0x41050544: 0x41050088, 0x410506dc: 0x41050220,
    0x410508b8: 0x410503fc, 0x41050c70: 0x410507b4, 0x41050cc4: 0x41050808, 0x41050dbc: 0x41050900,
    0x41054608: 0x4105414c, 0x41054854: 0x41054398, 0x41054ab4: 0x410545f8, 0x41054adc: 0x41054620,
    0x41055290: 0x41054dd4, 0x41055304: 0x41054e48, 0x41055520: 0x41055064, 0x41055530: 0x41055074,
    0x410557e4: 0x41055328, 0x410566f4: 0x41056238, 0x41056f84: 0x41056ac8, 0x41057234: 0x41056d78,
    0x41057324: 0x41056e68, 0x410574a0: 0x41056fe4, 0x4105761c: 0x41057160, 0x410577b4: 0x410572f8,
    0x4105794c: 0x41057490, 0x41058894: 0x410583d8, 0x4105a4ac: 0x41059ff0, 0x4105aa10: 0x4105a554,
    0x4105ae3c: 0x4105a980, 0x4105b2c4: 0x4105ae08, 0x4105b32c: 0x4105ae70, 0x4105b368: 0x4105aeac,
    0x4105b3c4: 0x4105af08, 0x4105b44c: 0x4105af90, 0x4105b4d4: 0x4105b018, 0x4105b55c: 0x4105b0a0,
    0x4105d07c: 0x4105cbc0, 0x4105d2e0: 0x4105ce24, 0x4105d31c: 0x4105ce60, 0x4105d550: 0x4105d094,
    0x4105d78c: 0x4105d2d0, 0x4105d804: 0x4105d348, 0x4105da18: 0x4105d55c, 0x4105dd44: 0x4105d888,
    0x4105e078: 0x4105dbbc, 0x4105e184: 0x4105dcc8, 0x4105eb40: 0x4105e684, 0x4105ebc0: 0x4105e704,
    0x4105ec38: 0x4105e77c, 0x4105ee00: 0x4105e944, 0x4105f00c: 0x4105eb50, 0x4105f288: 0x4105edcc,
    0x4105f344: 0x4105ee88, 0x4105f3b8: 0x4105eefc, 0x4109e61c: 0x4109e04c, 0x410ad7ac: 0x410ad1dc,
    0x410e14c0: 0x410e0ee8, 0x41160364: 0x4115fd8c, 0x41160738: 0x41160160, 0x411670f0: 0x41166b18,
    0x4116bca4: 0x4116b6cc, 0x4116bd90: 0x4116b7b8, 0x4116bea0: 0x4116b8c8, 0x4116c31c: 0x4116bd44,
    0x41175d68: 0x41175790, 0x41175e5c: 0x41175884, 0x411760d8: 0x41175b00, 0x41176344: 0x41175d6c,
    0x41178418: 0x41177e40, 0x4117896c: 0x41178394, 0x41178b48: 0x41178570, 0x41178d24: 0x4117874c,
    0x41179140: 0x41178b68, 0x41179368: 0x41178d90, 0x41179718: 0x41179140, 0x4163b5c0: 0x4163a940,
}


def _remap_rec(r):
    a0 = _C200_MAP.get(r.address, r.address)
    if r.kind == 'code32' and (r.old & 0x7C000000) == 0x14000000:
        d = r.old & 0x3FFFFFF
        if d & 0x2000000:
            d -= 0x4000000
        t0 = _C200_MAP.get(r.address + 4 * d, r.address + 4 * d)
        old0 = (0x94000000 if r.link else 0x14000000) | (((t0 - a0) >> 2) & 0x3FFFFFF)
        return dataclasses.replace(r, address=a0, old=old0)
    if r.kind == 'data64':
        return dataclasses.replace(r, address=a0, old=_C200_MAP.get(r.old, r.old))
    return dataclasses.replace(r, address=a0)


if _TARGET == 'c200':
    _G = {
        **_G,
        'records': tuple(_remap_rec(r) for r in _G['records']),
        'twin': tuple(_remap_rec(r) for r in _G['twin']),
        'shared': _G['shared'] + (Shared(site='h265_copy'),),
        'stock_calls': {k: _C200_MAP.get(v, v) for k, v in _G['stock_calls'].items()},
        'sanitise': tuple(dataclasses.replace(s, address=_C200_MAP.get(s.address, s.address)) for s in _G['sanitise']),
    }

GROUP = Group(
    id=10, name='open_gate', title='Open gate (full-height FX N-RAW 6K/4K)',
    source='native/arm_time/groups/open_gate.c',
    slot=(0x401DC000, 0x401EC000),
    records=_G['records'],
    shared=_G['shared'],
    requires=(2,),                 # the choice is saved through G2's save block (z63s_commit) and shown by G2/ENT
    stock_calls={**_G['stock_calls'], **_SAVE},
    save_calls=_SAVE,
    state=(0x8D0, 64),
    install_needs_q=True,          # Q-BL value sites (installed in photo live view)
    terms=(SAVE_TERM,) if _SAVE else (),
    entries=_G['entries'],
    assets=_G['assets'],
    derived=_G['derived'],
    sanitise=_G['sanitise'],
    text_slots=_G['text_slots'],
    hook_stores=True,              # budget hook: request +0xB8 and own state; copy hook: the 24-byte row
    restore=True,                  # z63r_g10: the global N-RAW rate row from an open-gate row back to stock
    publish=True,                  # z63p_g10: the photo-view pre-set of the plan latch (settled photo view only; always pending)
    restore_now=True,              # z63n_g10 (R-G10-1): at a break, tables and global row to stock at once (or at record stop)
    pass_cap='og_budget_cap' if PASS_BUDGET_CAP else '',   # the budget cap in every phase
    replay_tests=('tests/test_arm_time_s7_opengate_a.py',),
    movie_publish=False)           # README 6: geometry is read at live-view re-plan

# Option C as its own variant (same id, slot, source and bytes; one record more), for the emulator.
VARIANTS = (dataclasses.replace(GROUP, name='open_gate_twin', title='Open gate with the twin compare post-fix (option C)',
                                records=GROUP.records + _G['twin']),) if _G['twin'] else ()

# Part ENT's row label (open_gate_entries.ROW_LABEL; R-ICONS-2): GROUP uses ROW_LABEL ('slot'),
# the other value is its own variant and stage, for the camera emulator. Same id, slot, source and
# code bytes; only the six show records' adapter and ENT's derived asset differ. The 'mark' variant's
# marked icons need G3's 31-id readers, so its stage names G3's variant indicators_mark.
def _ent_variant():
    from . import open_gate_entries as ENT
    if not any(r.set == 'ent' for r in GROUP.records):
        return ()
    v_recs = tuple(_remap_rec(r) for r in ENT.VARIANT_RECORDS) if _TARGET == 'c200' else ENT.VARIANT_RECORDS
    swap = {r.address: r for r in v_recs}
    records = tuple(swap[r.address] if r.set == 'ent' and r.address in swap else r for r in GROUP.records)
    derived = tuple(d for d in GROUP.derived if d not in ENT.DERIVED) + ENT.VARIANT_DERIVED
    return (dataclasses.replace(GROUP, name=f'open_gate_{ENT.VARIANT_LABEL}', title=f'Open gate, ENT row label {ENT.VARIANT_LABEL!r}',
                                records=records, derived=derived),)


_ENT_VARIANT = _ent_variant()
VARIANTS += _ENT_VARIANT
for _v in _ENT_VARIANT:
    STAGES[f"s7-opengate-{_v.name[len('open_gate_'):]}"] = ('marker', 'menu', 'indicators_mark' if _v.name == 'open_gate_mark' else 'indicators', _v.name)

from . import all2_variant as _all2_variant, ALL2_STAGE as _ALL2_STAGE   # noqa: E402
VARIANTS += (_all2_variant(GROUP),)
STAGES[_ALL2_STAGE] = ('marker', 'menu_all2', 'indicators_all2', 'prores_all2', 'h265_all2', 'nraw_all2',
                       'desqueeze_all2', 'log_all2', 'viewassist_all2', 'open_gate_all2',
                       'precapture_raw', 'nlognr', 'blacklevel_seq_optin_all2') + (('zhfont', 'probe') if _TARGET == 'c200' else ())
