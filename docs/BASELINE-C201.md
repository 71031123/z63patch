# C2.01 baseline (v0.2.2-c201)

This is the **only authoritative baseline** for this fork's Nikon Z6III C2.01 line. If any
other document, log, branch or card image disagrees with this page, this page wins. Older
material is history, not a baseline.

- Frozen: 2026-12-13
- Frozen locally: tag `v0.2.2-c201`, commit `6137435`, branch `release/v0.2.1-c201-cardloader`
- Published here: branch `release/v0.2.1-c201-plugins`, one squashed commit on `main`.
  The tag and this branch are not the same commit: the tag is the local freeze anchor,
  the branch is the public copy of the same sources, without the card-loader base (§2).
- Stage / target: `s7-all2` / `c201`
- `build_id`: `748609972a0ac000`
- Artefact hashes: [`BASELINE-C201.txt`](../BASELINE-C201.txt) at the repository root

> `RELEASE-HASHES.txt` and `RELEASE-HASHES.txt.sig` belong to the **upstream** v0.2.1-c201
> release and are signed with the upstream author's key. They are not this baseline and must
> not be edited. This fork's build is a different set of bytes and carries no signature claim.

## 1. Identity and how to recompute it

| Item | Value | Recompute |
|---|---|---|
| `Z63PATCH.BIN` | 393,456 B, `6AC8D4D7A09EDC137DB1218A2FC84C6EEC509087C0C7E2B03859D38ABED81F7C` | `sha256sum out/sd_card_package/Z63PATCH.BIN` |
| `Z63ARM.BIN` | 64 B, `00F0B6055C460F524781200EEEC260A8B370EB8767C61DDDEE5951E66F8393FE` | `sha256sum out/sd_card_package/Z63ARM.BIN` |
| Packer self-verification | accepted (`independent_verifier_accepted: true`), 12 self-checks green, 8 negative mutations rejected | `Z63_TARGET=c201 python3 tools/pack_card_patch.py` |
| Unit tests | `Ran 39 tests ... OK (skipped=14)` | `python3 -m unittest discover -s tests` |

`build_id` is derived from the source and the build parameters, so re-running the same build
on the same sources must reproduce `748609972a0ac000`. If it does not, the sources or the
toolchain changed: find out which, and do not "fix" the manifest to match.

## 2. What this baseline changes

Against `29ae1fa`, 20 files (3 added, 17 modified), +1738 / −220:

| File | Change |
|---|---|
| `native/arm_time/groups/open_gate.h` | H.265 binding guard narrowed to N-RAW only in `og_rule_chosen`; `og_rule_slots` H.265 branches restored under `Z63_OG_HEVC` (4.8K arm additionally under `Z63_OG_HEVCL`, so it stays off in `s7-all2`) |
| `native/arm_time/groups/open_gate.c` | `og_plan_kind_i` accepts kinds 2/7; `og_latch` sizes 2/7 as 6060×4040 / 4040; `og_sync_tables` treats kind 2/7 as an H.265 session and syncs the three shared active-crop rows for every open-gate kind |
| `native/arm_time/groups/open_gate_geom.c` | narrow fixes so the H.265 preview path reaches the geometry hooks |
| `native/arm_time/groups/open_gate_hevc.c/.h` | `hv_preview` accepts a latched kind 2/7; `g10_hv_resv` decides from the plan kind instead of `og_post_kind` |
| `native/arm_time/groups/open_gate_play.c` | **the four playback hooks**: `og_pb_file` classifies a 3840×2560 H.265 file as an open-gate clip; `g10_pb_setup` rewrites the playback object's `+0x10` word `0x0b → 0x02`; `g10_pb_film_c` hands the film classifier the 16:9 twin height 2160; the playback surface/resource-case hooks moved to group 11 |
| `native/arm_time/groups/precapture.c` (+ `z63patch/gate_groups/precapture.py`) | hosts `z63_g11_pb_dims` / `z63_g11_pb_rescase` because group 10's 64 KiB slot is full; adds the full latch test (valid bit + kind + media id + loaded byte) |
| `native/arm_time/groups/open_gate_entries.c` | entry wiring for the above |
| `z63patch/gate_groups/open_gate_play.py` | playback records re-sited as described |
| `native/arm_time/groups/probe.c`, `probe_targets.h` | probe split into six per-domain files (`Z63D_{GEO,ENC,PIPE,AF,SYS,CFG}.TXT`), tiered sampling, 2M-line cap, 79 declared targets |
| `tests/test_gate_import_graph.py` | import-graph expectation updated |

The card-loader base -- `native/card_loader/loader.c`, `tools/build_card_loader.py`,
`tools/verify_card_loader.py` and `tools/check_cardloader_font.py` -- is not part of this
repository. Its changes, the Flashable main image and the `.zplugin` are built and pinned
in the card-loader repository. What this repository builds and pins is the SD slot 2
payload only: `Z63PATCH.BIN` and `Z63ARM.BIN`.

## 3. Verification matrix

Simulator and hardware are listed separately on purpose: a green simulator run is not
hardware evidence, and here they genuinely do not cover the same ground.

The QEMU rows below were produced with the harness in the card-loader repository
(`tools/verify_card_loader.py`), which also builds and drives the Flash loader. That file
is not part of this repository, so these rows cannot be re-run from a checkout of it.

| Check | Where | Result |
|---|---|---|
| Packer verification, 12 self-checks, 8 negative mutations | host | PASS |
| `unittest` 39 cases | host | PASS (14 skipped) |
| `state4_valid_full`: loader arms, gate `P_LIVE`, 52 setup rows, G14 font from SD, G15 probe writes to SD, H.265 3840×2560 standby is true 3:2 with all 43 og_sync/ISP words open, PTP recording yields `hevc 3840x2560 yuv420p10le`, N-RAW open gate records without freezing | QEMU | 26/26 PASS |
| `state_pb_h265_og`: PLAY → preview frame → OK → LCD playback → EVF playback → back to Live View | QEMU | **cannot adjudicate** — see §6 |
| H.265 10-bit 4K 3:2 standby, recording, and **in-camera playback** | hardware | PASS (2026-12-13, operator-reported; no probe log captured) |
| N-RAW 6K/4K open gate no longer stretched | hardware | PASS (earlier round, probe-logged) |
| H.265 25p / 24p | hardware | **not verified** — see §5 |

## 4. Capability boundaries

- H.265 4.8K (kind 7, 4800×3200) is **not available** in this build: it needs `Z63_OG_HEVCL`,
  which `s7-all2` does not define. The kind-7 arms exist but are compiled out.
- The 4.8K playback arms in the C2.00 sources are likewise omitted for the same reason.
- H.265 bitrate is not scaled with the height increase (C2.00 scaled it by 2560/2160). This
  affects quality only, not geometry or playback.

## 5. Open items

1. **H.265 25p / 24p** was reported as a black-screen freeze before this baseline. This
   baseline verified **playback**, not 25p/24p recording. Treat 25p/24p as unverified.
2. `og_running_movie()` still lacks the C2.00 `ps == 4 && (CAPTURE || MOVIE_WORK)` term. It
   is a shared predicate that N-RAW also walks, so it was deliberately left alone. Known
   divergence, not a known defect.
3. `geom.6k_4k_active` (`0xA02BC80F2`) falls back to 3402 while an H.265 open-gate session is
   active. The sources do not say whether it should follow the H.265 kind. Undecided.

## 6. Engineering pitfalls found on the way

These cost real time; they are recorded so the next person does not repeat them.

1. **A rename is not a missing hook.** Six C2.00 hooks appear "absent" in C2.01 under their
   old names (`g10_sz_idx` ≡ `g10_hv_pair`, `g10_poster` ≡ `g10_hv_stop`, `g10_enc_tbl` ≡
   `g10_hv_rate`, `g10_yuvcmp` ≡ `g10_hv_bld`/`g10_hv_reg`, `g10_e614`/`g10_e658` ≡
   `g10_hv_ead0`/`g10_hv_eb14`). Compare behaviour, not symbols.
2. **An early-return guard can make a whole build a no-op.** Two builds were shipped that
   changed nothing for H.265 because `og_rule_chosen` rejected H.265 bindings before
   `og_rule_slots` ever ran. After touching a shared predicate, verify the target branch is
   actually reached.
3. **Group code slots are page-aligned and finite.** Adding playback hooks overflowed group
   10's 64 KiB slot by 304 bytes; the slot boundary cannot move to a non-4-KiB address, so
   the hooks moved to group 11 instead of a feature being cut. Run the slack measurement
   before adding hooks.
4. **Wrapper prologues are contract-checked.** Every group wrapper's first memory access must
   be the acquire load of the publication word; `minsize` on a wrapper export rewrites that
   prologue and the verifier rejects it. Use `minsize` only on non-wrapper static helpers.
5. **The playback model cannot adjudicate.** `state_pb_h265_og` stops for both this build and
   the hardware-proven C2.00 build at the same instruction (`pc=0x040c3e764`) writing the
   Wave5 register window (`0x0160101xx`), which the model rejects while it considers the
   engine busy (`hw/arm/nikon-z9-wave5.h`). Because the good build stops there too, a red
   result there says nothing about the plugin. Decode itself is correct and identical on both
   builds (same picture CRCs).
6. **Serialise the menu-driven states.** Running `state4_valid_full` alongside another QEMU
   case drops key presses under CPU contention and reports a false failure
   (`file type not committed ... expected 6`). The same command alone passes.

## 7. Rebuilding this baseline

Two inputs are not in this repository, and both are needed to reproduce the payload:

- the stock C2.01 MAIN image (88,830,365 B), read from `tmp_fw/stock_c201_main.raw` or
  named with `--stock-main`. It is a Nikon firmware image and is deliberately not
  published here.
- the Flash-base ABI manifest `out/cardloader_manifest.json`, produced by
  `tools/build_card_loader.py` in the card-loader repository. The base owns the stock
  Setup table (51 rows) and this packer is what turns it into the plugin's 52-row table.
  `Z63_CARDLOADER_MANIFEST` names it when it lives elsewhere.

The packer fails closed when the manifest is missing: without it the gate silently emits
a different, 51-row image, which is not this baseline.

```bash
Z63_TARGET=c201 python3 tools/pack_card_patch.py        # SD slot 2 package
python3 -m unittest discover -s tests                   # does not need either input
```

Then compare the two hashes against [`BASELINE-C201.txt`](../BASELINE-C201.txt). A rebuild
that reproduces both is the same baseline; anything else is a new one and needs its own
tag and manifest.

## 8. Changing this baseline

Baselines are replaced, never edited in place. To move it:

1. build and verify the new state; 2. commit it as its own tagged release; 3. write a new
`BASELINE-C201.txt`; 4. move this page to a history section and point the top of the new one
at the previous tag. Never retro-edit hashes to match a build that changed.
