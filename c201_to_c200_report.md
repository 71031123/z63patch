# z63patch C2.01 → C2.00 Porting & Symbol Mapping Report (Phase 0)

## 1. Repository & Firmware Verification

- **Repository**: forked/ported from `https://github.com/RdWing/z63patch`
  - **Upstream HEAD**: `a9a5c1eae5505d683328362c68f82bf718238efa` (tag `v0.1.0-c201`)
  - **Port branch**: `release/v0.2.1-c200` (AGPL-3.0 `LICENSE` & headers intact)
  - **`.gitignore`**: `tmp_fw/` added and ignored
- **Stock EG Firmware Bodies** (88,830,367 B `.bi` minus trailing 2-byte big-endian CRC-16 = **88,830,365 B**):
  - **C2.01** (`tmp_fw/eg2010_0201i0.bi`): SHA-256 `236bbd874e0942fd91fb54a99af456f4ebcc0fd966af930753c43efd1839fe87` (**MATCH**)
  - **C2.00** (`eg2010_0200i1.bi`): SHA-256 `17839bc16165b28e2043cee5ddd50cfd64020688118530b78fd146ddaa68059e` (**MATCH**)
- **Reproducible Mapper**: `tools/map_c201_to_c200.py` → `c201_to_c200_map.json` (runtime ~5.1 s in WSL Python 3).

---

## 2. Memory Layout & NOR Slack Verification

### 2.1 NOR Slack Region `[0x40194F00, 0x40200000)` (EG offsets `0x34F00..0xA0000`)

| Sub-region | VA Range | EG Offset Range | Size | C2.01 non-zero | C2.00 non-zero | Byte-Identical | Safe? |
| --- | --- | --- | ---: | ---: | ---: | :---: | :---: |
| W3 Free | `0x40194180..0x40194F00` | `0x34180..0x34F00` | `0x0D80` | 0 | 0 | **YES** | **YES** |
| Guard (`GUARD`) | `0x40194F00..0x40195000` | `0x34F00..0x35000` | `0x0100` | 0 | 0 | **YES** | **YES** |
| Between W3 & Patch | `0x40195000..0x401A0000` | `0x35000..0x40000` | `0xB000` | 913 | 913 | **YES** | Unchanged (unused by z63patch) |
| Patch Range (`PATCH_LO..HI`) | `0x401A0000..0x40200000` | `0x40000..0xA0000` | `0x60000` | 0 | 0 | **YES** | **YES** |

**Verdict**: All 40 patch-range addresses (`GUARD=0x40194F00`, `CORE_LO=0x401A0000`, `CARD=0x401A5000`, `PLAN_SLOTS`, `PLAN_ASSETS`, `TABLE=0x401F6000`, `HEADER=0x401FFF00`) can remain **100% unchanged** in C2.00.

### 2.2 Startup Segment Descriptor (`VA 0x401680B0..0x40168158`)

| Parameter | C2.01 | C2.00 | Delta |
| --- | --- | --- | --- |
| `BASE` (XIP text start) | `0x40160000` | `0x40160000` | `0x0` |
| `TEXT_END` / `RODATA_VA` | `0x41847000` | `0x41847000` | `0x0` |
| `RODATA_BYTES` (`0x401680B8`) | `0x39ADC87` | `0x39B1A4F` | `+0x3DC8` |
| `DATA_OFFSET` (`0x40168148`) | `0x5095000` | `0x5099000` | **`+0x4000`** |
| `DATA_VA` (`0x401680D8`) | `0xA02808000` | `0xA02808000` | `0x0` |
| `DATA_BYTES` (`0x401680D0`) | `0x3D9028` | `0x3D5021` | **`-0x4007`** |
| `BSS_VA` (`0x401680F0`) | `0xA02C2C000` | `0xA02C28000` | **`-0x4000`** |
| `BSS_BYTES` (`0x401680E8`) | `0x22E0000` | `0x22DF000` | `-0x1000` |
| Post-BSS region (`0x40168108`) | `0xA04F10000` | `0xA04F08000` | `-0x8000` |

---

## 3. Mapping Coverage Summary (1,010 Unique Addresses)

| Domain | Total | Mapped | Needs Review | Unmapped | Other / Unchanged |
| --- | ---: | ---: | ---: | ---: | ---: |
| `patch_range` (`0x40194F00..0x40200000`) | 40 | — | 0 | 0 | 40 (unchanged) |
| `text` (`0x40160000..0x41847000`) | 679 | **672** | 7 | **0** | 0 |
| `rodata` (`0x41847000..0x451F5000`) | 141 | **134** | 4 | 3 | 0 |
| `data` (`0xA02808000..0xA02BE1028`) | 70 | **68** | 2 | **0** | 0 |
| `bss` (`0xA02BE1028+`) | 75 | **68** | 1 | 6 *(incl. 2 bounds)* | 0 |
| `other` | 5 | — | 0 | 0 | 5 |
| **Total** | **1,010** | **942** | **14** | **9** | **45** |

- **Hook / Install-Table Record Sites (all 10 groups + 7 shared sites + core)**: **242 / 245** mapped, **3** `needs_review` (all 3 have C2.00 candidates), **0** unmapped.
- **Stock Calls / Callees**: **112 / 113** mapped, **1** `needs_review` (`0x4033A170`, independently confirmed as `FUN_4033a170` via `fw_index.py`), **0** unmapped.
- **Independent `fw_index.py` Cross-Check**: 8/8 key C2.00 function entries (`0x403277c0`, `0x40595fdc`, `0x4040a1ac`, `0x404066c8`, `0x40c00204`, `0x4033a170`, `0x4111c788`, `0x4111d040`) match real C2.00 function starts and exact sizes in the 93,275-function C2.00 index.

---

## 4. Core Infrastructure Anchors (C2.01 → C2.00)

| Symbol / Role | C2.01 | C2.00 | Delta | Confidence / Verification |
| --- | --- | --- | ---: | --- |
| `HOOK` (entry hook word) | `0x4032768C` | `0x4032768C` | `0x0` | 0.96 (`bl 0x403277C0`, exact) |
| `HOOK_RETURN` | `0x40327690` | `0x40327690` | `0x0` | 0.96 (exact) |
| `POLL` (card-detect poll) | `0x403277C0` | `0x403277C0` | `0x0` | 0.96 (`fw_index`: `FUN_403277c0`, 312 B) |
| `DETECT_SAMPLE` (CFexpress byte) | `0xA0305DAA5` | `0xA03059AA5` | `-0x4000` | 0.88 (8/8 MOVZ+MOVK XREF votes) |
| `UPDATE_CLIENT` (guard v2) | `0xA04073C70` | `0xA0406FC60` | `-0x4010` | 0.99 (6/6 exact MOVZ+MOVK votes) |
| `SAVE_BUSY` | `0xA03D9C278` | `0xA03D98278` | `-0x4000` | 0.99 (3/3 exact votes) |
| `SAVE_ENTRIES` | `0x41003BC0` | `0x41003AC8` | `-0xF8` | 0.99 (pc_mask_unique) |
| `TRIAL_POINTER` / `TRIAL_STOCK` | `0xA028F5600` / `0x40596140` | `0xA028F5600` / `0x40595FDC` | `0x0` / `-0x164` | 0.96 / 0.99 (`fw_index`: `FUN_40595fdc`) |
| `CODE_SITE` / `TEXT_BIND` / `TEXT_STORE` | `0x4059652C` / `0x4040A1AC` / `0x404066C8` | `0x405963C8` / `0x4040A1AC` / `0x404066C8` | `-0x164` / `0x0` / `0x0` | 0.96 / 0.99 / 0.96 |
| `ITEMS_POINTER` / `ITEMS_STOCK` | `0xA028CAE20` / `0x43CB3868` | `0xA028CAE20` / `0x43CB31E8` | `0x0` / `-0x680` | 0.93 / 0.98 (verified via `.data` slot) |
| `ITEMS_COUNT` | `0xA028CAE30` | `0xA028CAE30` | `0x0` | 0.97 (`0x02c4003a004c002d`, 45 rows) |
| `DISPATCH_REGISTER` | `0x40C00204` | `0x40C00204` | `0x0` | 0.99 (`fw_index`: `FUN_40c00204`) |
| `S5_CALLBACK` capture (reg/obj/cb) | `0x40755A44` / `0xA048BAF98` / `0x40755A54` | `0x40755774` / `0xA048B6B58` / `0x40755784` | `-0x2D0` / `-0x4440` / `-0x2D0` | 0.99 |
| `S5_CALLBACK` movie (reg/obj/cb) | `0x40D22680` / `0xA03324B68` / `0x40D22770` | `0x40D22670` / `0xA03320B68` / `0x40D22760` | `-0x10` / `-0x4000` / `-0x10` | 0.99 |
| `S5_CALL` drain / configure | `0x40E80C74` / `0x40E7FD08` | `0x40E80C5C` / `0x40E7FCF0` | `-0x18` / `-0x18` | 0.99 (all 8 call sites mapped) |
| `UPDATE_DENY[0]` (site → target) | `0x410143EC` → `0x41014ED4` | `0x410142C4` → `0x41014DAC` | `-0x128` / `-0x128` | Site 0.99; target prologue differs (see §6) |
| `UPDATE_DENY[1]` (site → target) | `0x4101442C` → `0x4101557C` | `0x41014304` → `0x41015364` | `-0x128` / `-0x218` | 0.99 / 0.99 |
| `GUI_VERIFIED` (obj/self/hold/app) | `0xA0282E8C8..0xA0282EF90` | `0xA0282E8C8..0xA0282EF90` | `0x0` | 0.97+ (all 4 unchanged) |

---

## 5. Feature Groups, Clones, and Icon Profiles

### 5.1 The 10 Feature Groups (`s7-all`)

| ID | Group | Source | Code Slot (unchanged) | Records | Stock Calls | Clones | Shared Sites | Assets / Derived |
| -: | --- | --- | --- | ---: | ---: | ---: | ---: | --- |
| 1 | `marker` | `native/arm_time/groups/marker.c` | `0x401B6000..0x401B7000` | 0 | 3 | 0 | 1 | 0 / 0 |
| 2 | `menu` | `native/arm_time/groups/menu.c` | `0x401B7000..0x401BC000` | 5 | 19 | 0 | 1 | 1 / 0 |
| 3 | `indicators` | `native/arm_time/groups/indicators.c` | `0x401BC000..0x401BF000` | 12 | 7 | 0 | 0 | 0 / 1 |
| 4 | `prores` | `native/arm_time/groups/prores.c` | `0x401BF000..0x401C1000` | 5 | 5 | 0 | 2 | 0 / 0 |
| 5 | `h265` | `native/arm_time/groups/h265.c` | `0x401C5000..0x401C7000` | 2 | 2 | 0 | 0 | 0 / 0 |
| 6 | `nraw` | `native/arm_time/groups/nraw.c` | `0x401C7000..0x401CB000` | 2 | 2 | 0 | 2 | 0 / 0 |
| 7 | `desqueeze` | `native/arm_time/groups/desqueeze.c` | `0x401CB000..0x401D0000` | 23 | 8 | 0 | 1 | 0 / 0 |
| 8 | `log` | `native/arm_time/groups/log.c` | `0x401D0000..0x401D8000` | 18 | 13 | 2 | 0 | 1 / 1 |
| 9 | `viewassist` | `native/arm_time/groups/viewassist.c` | `0x401D8000..0x401DB000` | 11 | 8 | 0 | 1 | 1 / 0 |
| 10 | `open_gate` | `native/arm_time/groups/open_gate.c` (+6 submodules) | `0x401DC000..0x401EC000` | 153 | 62 | 0 | 3 | 2 / 1 |

### 5.2 Clones (`G8:log` — `m1` and `m2`)

- **`m1`**: C2.01 `0x4111CD60..0x4111D480` → C2.00 **`0x4111C788..0x4111CEA8`** (delta `-0x5D8`, identical length `0x720` = 456 words; `pcmov_masked = 456/456`; all patch offsets match; C2.00 SHA-256 `abbe597d37a053a99f85fa2d64bd5f324b5ff5b8a4c0ae2e9502aec2dcd6a16a`).
- **`m2`**: C2.01 `0x4111D618..0x4111DF4C` → C2.00 **`0x4111D040..0x4111D974`** (delta `-0x5D8`, identical length `0x934` = 589 words; `pcmov_masked = 589/589`; all patch offsets match; C2.00 SHA-256 `b9af665932746ba6b9d58ba464e54c70a333ae55bb91307e64860bd232e98b4a`).

### 5.3 Icon / Asset Profiles

- **`resource_table`**: C2.01 `0x43315698` → C2.00 **`0x43314570`** (delta `-0x1128`, 24-byte `<IIIIQ` entries: `flags, bytes, pad0, pad1, va`).
- **`z6iii-c201-video-menu-icons.json`**: **36 / 36** records exact SHA-256 & flags match at the **exact same icon IDs** (uniform payload VA delta `-0x118`).
- **`z6iii-c201-video-lv-icons.json`**: **72 / 72** records exact SHA-256 & flags match at the **exact same icon IDs** (uniform payload VA delta `-0x118`); `file_type_byte` `0xA0343BED0` → **`0xA03437ED0`** (`-0x4000`).

---

## 6. Ambiguous / Changed / Unmapped Sites Requiring Manual Disassembly Check

### 6.1 Critical Structural Finding: `open_gate_af` Struct Offset Shift (`-8 B`)
- At `0x40F10D24` (`g10_cls_d24` → C2.00 `0x40F10CFC`, delta `-0x28`), instructions storing into the AF state struct `[x19, #imm]` shifted by **`-8 bytes`** in C2.00:
  - C2.01 `str w0, [x19, #0x3bc]` / `[x19, #0x3d8]` → C2.00 `str w0, [x19, #0x3b4]` / `[x19, #0x3d0]`.
- **Action for Phase 1**: Audit `native/arm_time/groups/open_gate_af.c` (and any other `groups/*.c` reading `[x19, #0x3xx]`) against C2.00 disassembly before building `s7-opengate` / `s7-all`.

### 6.2 `needs_review` Sites (14 total — all have C2.00 candidates)
- **Hook/Record sites (3)**:
  - `0x40519A8C` → `0x40519B40` (`G4:prores` `g4_shoot_label`, 7 repetitive matches — verify enclosing function)
  - `0x4104F4A4` → `0x4104F6B0` & `0x4104F4B8` → `0x4104F6C4` (`G10:open_gate` `g10_af_inv`, 3 repetitive switch arms — verify all 4 arms `0x4104F47C..0x4104F4B8` shift uniformly by `+0x20C`)
- **Stock call / target (2)**:
  - `0x4033A170` → `0x4033A170` (`stock_font_align`, confirmed as `FUN_4033a170` in `fw_index.py`)
  - `0x41014ED4` → `0x41014DAC` (`UPDATE_DENY[0]` target; branch site `0x410143EC` → `0x410142C4` is 0.99 exact, target prologue changed slightly)
- **Range bounds / constants / multi-hit rodata/data (9)**:
  - `0x40168000` (W3 start, `0x0`), `0x4090EB70` (`FLASH_ROUTINES` bound → `0x4090E820`), `0xA02BE1028` (`.data` end → `0xA02BDD021`), `0x430FC6B7`/`0x430FCAF9`/`0x430FCF55`/`0x43CB7C58` (short rodata entries in `menu.py`/`open_gate`), `0xA028CA788`/`0xA028CAB48` (`.data` pointers at delta `0x0`).

### 6.3 `unmapped` References (9 total — 0 hook/record sites, 0 stock calls)
- **Architectural bounds (4)**: `0xA00000000`, `0xA05000000`, `0xA04F10008`, `0xA04F10010` (post-BSS region shifted `-0x8000` to `0xA04F08000` in startup table).
- **Menu / Open-Gate rodata & BSS constants (5)**: `0x43B330E0` (`open_gate_imenu.py`), `0x43CB7860` (`open_gate_entries.py`), `0x43CB7DC0` (`menu.py`), `0xA03F0EEE0` & `0xA03F0EEF4` (`menu.py`) — verify via enclosing C2.00 menu table / BSS neighbors in Phase 1.

---

## 7. Build System & Verification Architecture Summary (for Phase 1)

- **Entrypoint**: `tools/build_arm_time.py STOCK_MAIN --stage <stage> --output <dir> [--compiler clang] [--check] [--write-recipe] [--no-verify]`
  - Builds emulator-ready `MAIN.DO_NOT_FLASH.raw` + `manifest.json` (never writes an installable `.bin` container).
  - Runs the independent verifier (`verify_arm_time.py` for `s1..s6`, `verify_gate.py` for `s7-*`) before writing output.
- **Compiler & Linker**:
  - WSL has **Ubuntu `clang 18.1.3`** (`/usr/lib/ccache/clang`) ready for cross-compilation.
  - **Base flags (`arm_time.FLAGS`)**: `--target=aarch64-none-elf -O2 -ffreestanding -fno-builtin -fno-stack-protector -fno-unwind-tables -fno-asynchronous-unwind-tables -mgeneral-regs-only -mstrict-align -mno-outline-atomics -Wall -Wextra -Werror`
  - **Composed builds (`gate.py`)**: adds `-ffixed-x18`; core (`gate.c`) adds `-Os -mno-outline`; feature groups add `-fno-optimize-sibling-calls` (and `-DZ63_EFFECTIVE_ENTRY` unless `movie_publish=True`).
  - **Custom Python ELF linker**: `z63patch/linker.py` (S1–S6) and `z63patch/gate_linker.py` (S7+, supports `externals`, `.z63asset.<va>` sections, and `.text.z63card` slot at `0x401A5000..0x401A6000`). Only read-only `PROGBITS` sections allowed.
- **Gate Stages**:
  - **`s1..s6`** (`z63patch/arm_time.py`, `verify_arm_time.py`): incremental safety-gate bring-up (`s1` header only → `s2` guard + hook + passthrough entry → `s3` arm-file reader + 1 data install → `s4` + 1 code word → `s5` full infrastructure table/thunks/rollback → `s5m` + marker → `s6` install table v2 at `0x401F6000` + disarm lifecycle).
  - **`s7-*`** (`z63patch/gate.py`, `verify_gate.py`): 15 composed stages (`s7-menu`, `s7-h265`, `s7-prores`, `s7-nraw`, `s7-indicators`, `s7-desqueeze`, `s7-log`, `s7-viewassist`, `s7-opengate`, …, `s7-all`).
  - **`verify_gate.py` checks**: exact stock identity, header/CRC-32/guard v2/hook word, composition & slot layout, every install-table record vs stock preimage, static AArch64 code-safety rules (no sysreg/exception/cache/indirect branch, bounded exclusive loops, ≤256 B wrapper stack, acquire-load-first), static reachability check against `FLASH_ROUTINES`, `UPDATE_DENY` pinned records, and `.text.z63card` isolation (≤2048 B stack).
