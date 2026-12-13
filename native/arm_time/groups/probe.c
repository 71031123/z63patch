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
/* G15 v2: native diagnostic probe & black-box flight recorder (C2.00).
 *
 * Primary state at Z63_STATE_G15 (0x918, 8 bytes):
 *   +0 (u32):
 *     bits  0..1 : req_mode (0=OFF, 1=SNAP, 2=TRACE, 3=DIFF) written via CAS by G2 Setup Menu
 *     bits  2..3 : snap_req_seq (incremented on each SNAP pick so re-selection retriggers)
 *     bits  8..9 : cur_mode (owned by G15)
 *     bits 16..23: snap_cnt (incremented per snapshot)
 *     bits 24..30: hb_ticks (recording heartbeat divider)
 *     bit  31    : IO_BUSY_BIT non-blocking CAS trylock (serializes all FILESRV I/O)
 *   +4 (u32):
 *     bits  0..11: trace_lines (hard-capped at TRACE_MAX_LINES)
 *     bits 12..31: last_sig (20-bit core state signature)
 *
 * Dedicated 4,096 B extension page pointer at p + Z63_P15_OFF (0xC50),
 * allocated & zeroed by gate.c::page_prepare() when G15 is selected.
 *
 * Stack frames <= 160 B (I/O & raw scratch buffers live in p15 under IO_BUSY_BIT);
 * zero .data/.bss/.got; zero spin; byte-safe overflow-proof RAM reads.
 */
#include <stdint.h>
#include "../gate_api.h"
/* h265_copy omitted in Stage B2: upstream h265.py owns 0x402FBFCC directly */
#include "../sites/nraw_copy.h"
#include "../sites/prores_copy.h"
#include "../sites/lv_display.h"

#define ASSET __attribute__((section(".z63asset.401f0100"), used, aligned(16)))
#define PROBE_RODATA ASSET
#include "probe_targets.h"

typedef uint8_t  u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef int32_t  i32;
typedef uint64_t u64;

#define G15             15u
#define TRACE_MAX_LINES 200u
/* The diff file holds every change of every target. It used to stop at 2000 lines,
 * which a real session exhausted at sample 1012: 95% of the budget went to counters
 * (lens.z_buf_idx 50.6%, sens.copy1 19.6%, ch.lane_mod4_cnt 15.5%) and the H.265
 * attempt that mattered was never recorded. Two changes fix that:
 *   - the noisy targets carry PROBE_FLAG_TIER1/TIER2 and are only sampled every
 *     64 / 512 ticks (see diff_poll_tick), and
 *   - the cap is raised to 2,000,000 lines (~130 MB at ~65 B/line), which the SD
 *     card has room for. diff_lines is u32 and the counter never wraps: the poll
 *     returns as soon as it reaches the cap. */
#define DIFF_MAX_LINES  2000000u
#define DIFF_TIER1_EVERY 64u          /* NORMAL: ~64x slower than the base poll */
#define DIFF_TIER2_EVERY 512u         /* SLOW:   ~512x slower */
#define CFG_MAX_ENTRIES 16u
#define TOTAL_SLOTS     160u
#define IO_BUSY_BIT     0x80000000u

/* Group ids for the per-group output files (0 = the built-in table order split). */
enum { GRP_GEO = 0u, GRP_ENC, GRP_PIPE, GRP_AF, GRP_SYS, GRP_N };

#define PROBE_RAM_LO    0xA02800000ULL
#define PROBE_RAM_HI    0xA05000000ULL
#define A_MOVIE_WORK    0xA03324CE0ULL /* C2.01 VERIFIED */
#define A_MOVIE_OUT     0xA03324DC8ULL /* C2.01 VERIFIED */
#define A_LV_MODE       0xA03D804ACULL /* C2.01 VERIFIED */
#define A_LV_PHASE      0xA03D804CCULL /* C2.01 VERIFIED */
#define A_HEADER_BUILD  0x401FFF08ULL

i32 stock_fs_open(const char *path, u32 mode, u32 flags);
i32 stock_fs_read(i32 fd, void *buf, u32 len, u32 *out_done);
i32 stock_fs_write(i32 fd, const void *buf, u32 len, u32 *out_done);
i32 stock_fs_seek(i32 fd, u32 off, u32 whence, u32 *out_pos);
i32 stock_fs_close(i32 fd);
i32 stock_debug_writefile(const void *buf, u32 len, const char *path);

struct cfg_entry {
    u64 va;
    u32 size;
    u32 pad;
    char name[16];
};

struct g15_ext {
    u32 fnv1a[TOTAL_SLOTS];                /* 0x000..0x27F (640 B) */
    struct cfg_entry cfg[CFG_MAX_ENTRIES]; /* 0x280..0x47F (512 B) */
    u32 cfg_loaded;                        /* 0x480 */
    u32 cfg_count;                         /* 0x484 */
    u32 diff_tick;                         /* 0x488 */
    u32 diff_lines;                        /* 0x48C */
    u32 snap_seen_seq;                     /* 0x490 */
    u32 pad0[3];                           /* 0x494..0x49F */
    u32 lv_seq;                            /* 0x4A0: seqlock counter (odd=writing, even=stable) */
    u32 lv_flushed_seq;                    /* 0x4A4 */
    u64 lv_self;                           /* 0x4A8 */
    u32 lv_flag;                           /* 0x4B0 */
    u32 lv_res_lo;                         /* 0x4B4 */
    u32 lv_mode;                           /* 0x4B8 */
    u32 lv_phase;                          /* 0x4BC */
    char io_buf[208];                      /* 0x4C0..0x58F: I/O scratch guarded by IO_BUSY_BIT */
    u8   raw_buf[64];                      /* 0x590..0x5CF: target read scratch guarded by IO_BUSY_BIT */
    char name_buf[16];                     /* 0x5D0..0x5DF: cfg name copy scratch guarded by IO_BUSY_BIT */
};
_Static_assert(sizeof(struct g15_ext) <= 4096u, "g15_ext must fit in 4 KiB page");

/* ---- ASSET strings (kept out of code slot) ---- */
#ifndef Z63_CARD_SLOT
#define Z63_CARD_SLOT 0
#endif
#if Z63_CARD_SLOT == 1
ASSET static const char s_path_snap[]  = "B:\\Z63SNAP.TXT";
ASSET static const char s_path_trace[] = "B:\\Z63TRACE.TXT";
ASSET static const char s_path_diff[]  = "B:\\Z63DIFF.TXT";
ASSET static const char s_path_cfg[]   = "B:\\Z63PROBE.CFG";
#else
ASSET static const char s_path_snap[]  = "A:\\Z63SNAP.TXT";
ASSET static const char s_path_trace[] = "A:\\Z63TRACE.TXT";
ASSET static const char s_path_diff[]  = "A:\\Z63DIFF.TXT";
ASSET static const char s_path_cfg[]   = "A:\\Z63PROBE.CFG";
#endif
/* Diff output is split per subsystem so one file answers one question. The group of
 * a target is derived from its name prefix, which keeps the generated target table
 * free of extra columns. Names are 8.3-safe. */
#if Z63_CARD_SLOT == 1
ASSET static const char s_pd_geo[]  = "B:\\Z63D_GEO.TXT";
ASSET static const char s_pd_enc[]  = "B:\\Z63D_ENC.TXT";
ASSET static const char s_pd_pipe[] = "B:\\Z63D_PIPE.TXT";
ASSET static const char s_pd_af[]   = "B:\\Z63D_AF.TXT";
ASSET static const char s_pd_sys[]  = "B:\\Z63D_SYS.TXT";
ASSET static const char s_pd_cfg[]  = "B:\\Z63D_CFG.TXT";
#else
ASSET static const char s_pd_geo[]  = "A:\\Z63D_GEO.TXT";
ASSET static const char s_pd_enc[]  = "A:\\Z63D_ENC.TXT";
ASSET static const char s_pd_pipe[] = "A:\\Z63D_PIPE.TXT";
ASSET static const char s_pd_af[]   = "A:\\Z63D_AF.TXT";
ASSET static const char s_pd_sys[]  = "A:\\Z63D_SYS.TXT";
ASSET static const char s_pd_cfg[]  = "A:\\Z63D_CFG.TXT";
#endif
ASSET static const char s_trc_hdr[]    = "=== Z63TRACE v2 START ===\n";
ASSET static const char s_snap_pfx[]   = "Z63SNAP #";
ASSET static const char s_diff_hdr[]   = "=== Z63DIFF v2 BASELINE ";
ASSET static const char s_diff_end[]   = "===\n";
ASSET static const char s_diff_tag[]   = "DIFF ";
ASSET static const char s_start[]      = "START";
ASSET static const char s_stop[]       = "STOP";
ASSET static const char s_state[]      = "STATE";
ASSET static const char s_hb[]         = "HB";
ASSET static const char s_hex[16]      = "0123456789abcdef";
ASSET static const char s_lv[]         = "] LV ";
ASSET static const char s_ms[]         = "ms";
ASSET static const char s_bid[]        = "bid";
ASSET static const char s_gate[]       = "gate";
ASSET static const char s_sel[]        = "sel";
ASSET static const char s_cfg[]        = "cfg";
ASSET static const char s_og[]         = "og";
ASSET static const char s_tgt[]        = "targets";
ASSET static const char s_self[]       = "self";
ASSET static const char s_flg[]        = "flg";
ASSET static const char s_res[]        = "res";
ASSET static const char s_lvm[]        = "lvm";
ASSET static const char s_lvp[]        = "lvp";

static inline u32 r32(u64 a) { return z63g_ld32(a); }
static inline u64 r64(u64 a) { return z63g_ld64(a); }

static inline volatile struct g15_ext *g15_ext_ptr(u64 p)
{
    u64 p15 = z63g_ld64(p + Z63_P15_OFF);
    if (p15 < Z63_RAM_LO || p15 >= Z63_PAGE_HI || (p15 & 0xfffu)) return 0;
    return (volatile struct g15_ext *)(uintptr_t)p15;
}

static inline u32 uptime_ms(void)
{
    u64 cnt, frq;
    __asm__ volatile("mrs %0, cntpct_el0" : "=r"(cnt));
    __asm__ volatile("mrs %0, cntfrq_el0" : "=r"(frq));
    return frq ? (u32)((cnt * 1000ULL) / frq) : 0u;
}

static inline u32 g15_trylock(u64 p)
{
    u64 a = p + Z63_STATE_G15;
    u32 v = z63g_acq32(a);
    if (v & IO_BUSY_BIT) return 0u;
    return z63g_cas32(a, v, v | IO_BUSY_BIT);
}

/* 64-attempt bounded exclusive unlock (matches verify_arm_time._bounded_loop shape). */
static __attribute__((noinline)) void g15_unlock_hi(u64 p, u32 cur_mode, u32 snap_cnt, u32 hb)
{
    volatile u32 *a = (volatile u32 *)(uintptr_t)(p + Z63_STATE_G15);
    u32 hi = ((cur_mode & 3u) << 8) | ((snap_cnt & 0xffu) << 16) | ((hb & 0x7fu) << 24);
    u32 v, n, s, t;
    __asm__ volatile(
        "mov %w[t],#64\n"
        "1: ldaxr %w[v],[%[a]]\n"
        "and %w[n],%w[v],#0xf\n"
        "orr %w[n],%w[n],%w[hi]\n"
        "stlxr %w[s],%w[n],[%[a]]\n"
        "cbz %w[s],2f\n"
        "subs %w[t],%w[t],#1\n"
        "b.ne 1b\n"
        "2:\n"
        : [v]"=&r"(v), [n]"=&r"(n), [s]"=&r"(s), [t]"=&r"(t)
        : [a]"r"(a), [hi]"r"(hi)
        : "memory", "cc");
}

static __attribute__((noinline)) void g15_unlock_only(u64 p)
{
    volatile u32 *a = (volatile u32 *)(uintptr_t)(p + Z63_STATE_G15);
    u32 v, n, s, t;
    __asm__ volatile(
        "mov %w[t],#64\n"
        "1: ldaxr %w[v],[%[a]]\n"
        "bic %w[n],%w[v],#0x80000000\n"
        "stlxr %w[s],%w[n],[%[a]]\n"
        "cbz %w[s],2f\n"
        "subs %w[t],%w[t],#1\n"
        "b.ne 1b\n"
        "2:\n"
        : [v]"=&r"(v), [n]"=&r"(n), [s]"=&r"(s), [t]"=&r"(t)
        : [a]"r"(a)
        : "memory", "cc");
}

/* ---- byte-safe, overflow-proof RAM read & FNV-1a 32-bit hash ---- */
static __attribute__((noinline)) u32 read_safe(u64 va, u32 sz, u8 *out)
{
    if (sz < 1u || sz > 64u || va < PROBE_RAM_LO || va > PROBE_RAM_HI - (u64)sz) return 0u;
    const volatile u8 *src = (const volatile u8 *)(uintptr_t)va;
    for (u32 i = 0u; i < 64u && i < sz; i++) out[i] = src[i];
    return sz;
}

static __attribute__((noinline)) u32 fnv1a_32(const u8 *data, u32 len)
{
    u32 h = 2166136261u;
    for (u32 i = 0u; i < 64u && i < len; i++) {
        h ^= (u32)data[i];
        h *= 16777619u;
    }
    return h;
}

/* ---- compact formatter ---- */
struct fmt { char *b; u32 n; u32 cap; };
static inline void f_ch(struct fmt *f, char c) { if (f->n < f->cap) f->b[f->n++] = c; }
static __attribute__((noinline)) void f_str(struct fmt *f, const char *s)
{
    for (u32 i = 0u; i < 32u && s[i]; i++) f_ch(f, s[i]);
}
static __attribute__((noinline)) void f_hex(struct fmt *f, u64 v, u32 nibs)
{
    for (u32 i = 0u; i < 16u && i < nibs; i++) {
        u32 d = (u32)((v >> ((nibs - 1u - i) * 4u)) & 0xfu);
        f_ch(f, s_hex[d]);
    }
}
static __attribute__((noinline)) void f_bytes(struct fmt *f, const u8 *b, u32 n)
{
    for (u32 i = 0u; i < 64u && i < n; i++) f_hex(f, (u64)b[i], 2u);
}
static __attribute__((noinline)) void f_u32(struct fmt *f, u32 v)
{
    char tmp[12]; u32 k = 0u;
    for (u32 t = 0u; t < 10u; t++) {
        tmp[k++] = (char)('0' + (v % 10u));
        v /= 10u;
        if (!v) break;
    }
    for (u32 j = 0u; j < 10u && k > 0u; j++) f_ch(f, tmp[--k]);
}
static __attribute__((noinline)) void f_kv(struct fmt *f, const char *k, u64 v, u32 nibs)
{
    f_str(f, k); f_ch(f, '=');
    if (!nibs) f_u32(f, (u32)v);
    else f_hex(f, v, nibs);
    f_ch(f, ' ');
}

/* ---- FILESRV helpers (check all rc) ---- */
static __attribute__((noinline)) i32 open_append(const char *path)
{
    i32 fd = stock_fs_open(path, 1u, 0x20u);
    if (fd < 0) fd = stock_fs_open(path, 0x101u, 0x20u);
    if (fd < 0) return -1;
    u32 pos = 0u;
    if (stock_fs_seek(fd, 0u, 2u, &pos) != 1) {
        (void)stock_fs_close(fd);
        return -1;
    }
    return fd;
}

static __attribute__((noinline)) u32 write_all(i32 fd, const char *buf, u32 len)
{
    if (fd < 0 || !len) return 0u;
    u32 wr = 0u;
    return (stock_fs_write(fd, buf, len, &wr) == 0 && wr == len) ? 1u : 0u;
}

static __attribute__((noinline)) u32 file_append(const char *path, const char *buf, u32 len)
{
    if (!len) return 0u;
    i32 fd = stock_fs_open(path, 1u, 0x20u);
    if (fd < 0) fd = stock_fs_open(path, 0x101u, 0x20u);
    if (fd < 0) return 0u;
    u32 pos = 0u, wr = 0u, ok = 0u;
    if (stock_fs_seek(fd, 0u, 2u, &pos) == 1) {
        if (stock_fs_write(fd, buf, len, &wr) == 0 && wr == len) ok = 1u;
    }
    if (stock_fs_close(fd) != 0) ok = 0u;
    return ok;
}

/* ---- A:\Z63PROBE.CFG parser (loaded once on first active mode, under IO_BUSY_BIT) ---- */
static inline u32 is_ws(char c) { return c == ' ' || c == '\t' || c == '\r' || c == '\n'; }

static __attribute__((noinline)) void cfg_parse_line(volatile struct g15_ext *ext, const char *ln, u32 len)
{
    if (!ext || ext->cfg_count >= CFG_MAX_ENTRIES) return;
    u32 i = 0u;
    for (; i < 64u && i < len && is_ws(ln[i]); i++) {}
    if (i >= len || ln[i] == '#') return;

    char *name = (char *)(uintptr_t)ext->name_buf;
    u32 nlen = 0u;
    for (; i < 64u && i < len && !is_ws(ln[i]); i++) {
        if (nlen < 15u) name[nlen++] = ln[i];
    }
    if (!nlen) return;
    name[nlen] = '\0';

    for (; i < 64u && i < len && is_ws(ln[i]); i++) {}
    if (i + 1u < len && ln[i] == '0' && (ln[i + 1u] == 'x' || ln[i + 1u] == 'X')) i += 2u;

    u64 va = 0u;
    u32 hdigs = 0u;
    for (; i < 64u && i < len && !is_ws(ln[i]); i++) {
        char c = ln[i];
        u32 d;
        if (c >= '0' && c <= '9') d = (u32)(c - '0');
        else if (c >= 'a' && c <= 'f') d = (u32)(c - 'a' + 10);
        else if (c >= 'A' && c <= 'F') d = (u32)(c - 'A' + 10);
        else return;
        va = (va << 4) | (u64)d;
        hdigs++;
    }
    if (!hdigs || hdigs > 16u) return;

    for (; i < 64u && i < len && is_ws(ln[i]); i++) {}
    u32 sz = 0u, ddigs = 0u;
    for (; i < 64u && i < len && !is_ws(ln[i]); i++) {
        char c = ln[i];
        if (c < '0' || c > '9') return;
        sz = sz * 10u + (u32)(c - '0');
        ddigs++;
        if (sz > 64u) return;
    }
    if (!ddigs || sz < 1u || sz > 64u) return;
    if (va < PROBE_RAM_LO || va > PROBE_RAM_HI - (u64)sz) return;

    u32 idx = ext->cfg_count;
    ext->cfg[idx].va = va;
    ext->cfg[idx].size = sz;
    ext->cfg[idx].pad = 0u;
    for (u32 k = 0u; k < 16u; k++) ext->cfg[idx].name[k] = (k <= nlen) ? name[k] : '\0';
    ext->cfg_count = idx + 1u;
}

static __attribute__((noinline)) void cfg_load_once(volatile struct g15_ext *ext)
{
    if (!ext || ext->cfg_loaded) return;
    ext->cfg_loaded = 1u;
    ext->cfg_count = 0u;

    i32 fd = stock_fs_open(s_path_cfg, 0u, 0x20u);
    if (fd < 0) return;

    /* Use ext->io_buf[0..127] as chunk and ext->io_buf[128..191] as line (0 large stack buffers). */
    char *chunk = (char *)(uintptr_t)ext->io_buf;
    char *line = chunk + 128u;
    u32 llen = 0u, overlong = 0u;
    for (u32 blk = 0u; blk < 24u; blk++) {
        u32 got = 0u;
        if (stock_fs_read(fd, chunk, 128u, &got) != 0 || got == 0u) break;
        if (got > 128u) got = 128u;
        for (u32 j = 0u; j < 128u && j < got; j++) {
            char c = chunk[j];
            if (c == '\n') {
                if (!overlong && llen > 0u) cfg_parse_line(ext, line, llen);
                llen = 0u;
                overlong = 0u;
            } else if (!overlong) {
                if (llen < 63u) line[llen++] = c;
                else overlong = 1u;
            }
        }
        if (got < 128u) break;
    }
    if (!overlong && llen > 0u) cfg_parse_line(ext, line, llen);
    (void)stock_fs_close(fd);
}

/* ---- helper: copy cfg entry name into ext->name_buf ---- */
static __attribute__((noinline)) const char *cfg_name_copy(volatile struct g15_ext *ext, u32 c)
{
    char *dst = (char *)(uintptr_t)ext->name_buf;
    for (u32 k = 0u; k < 16u; k++) dst[k] = ext->cfg[c].name[k];
    dst[15] = '\0';
    return dst;
}

/* ---- target line formatter (uses ext->io_buf, 0 stack array) ---- */
static __attribute__((noinline)) void write_target_line(volatile struct g15_ext *ext, i32 fd,
                                                        const char *name, u64 va, const u8 *raw, u32 sz)
{
    char *buf = (char *)(uintptr_t)ext->io_buf;
    struct fmt f = { buf, 0u, sizeof(ext->io_buf) - 1u };
    f_str(&f, name); f_ch(&f, ' ');
    f_hex(&f, va, 10u); f_ch(&f, ' ');
    f_u32(&f, sz); f_ch(&f, ' ');
    f_bytes(&f, raw, sz); f_ch(&f, '\n');
    (void)write_all(fd, buf, f.n);
}

/* ---- Mode 1: full 144 + CFG snapshot -> A:\Z63SNAP.TXT ---- */
static __attribute__((noinline)) void write_snapshot(u64 p, volatile struct g15_ext *ext, u32 snap_id)
{
    if (!ext) return;
    char *buf = (char *)(uintptr_t)ext->io_buf;
    u8 *raw = (u8 *)(uintptr_t)ext->raw_buf;
    struct fmt f = { buf, 0u, sizeof(ext->io_buf) - 1u };
    u32 cfg_n = ext->cfg_count;
    if (cfg_n > CFG_MAX_ENTRIES) cfg_n = CFG_MAX_ENTRIES;

    f_str(&f, s_snap_pfx); f_u32(&f, snap_id); f_ch(&f, ' ');
    f_kv(&f, s_ms, uptime_ms(), 0u);
    f_kv(&f, s_bid, r64(A_HEADER_BUILD), 16u);
    f_kv(&f, s_gate, r32(p + Z63_GATE_OFF + Z63_G_WORD), 8u);
    f_kv(&f, s_sel, r32(p + Z63_SELECTED), 4u);
    f_kv(&f, s_og, r32(p + Z63_STATE_G10), 8u);
    f_kv(&f, s_cfg, cfg_n, 0u);
    f_ch(&f, '\n');
    (void)stock_debug_writefile(buf, f.n, s_path_snap);

    i32 fd = open_append(s_path_snap);
    if (fd < 0) return;

    for (u32 i = 0u; i < PROBE_TARGET_COUNT; i++) {
        u64 va = PROBE_BASE + (u64)g_probe_targets[i].off;
        u32 sz = (u32)g_probe_targets[i].size;
        if (read_safe(va, sz, raw)) write_target_line(ext, fd, probe_target_name(i), va, raw, sz);
    }
    for (u32 c = 0u; c < CFG_MAX_ENTRIES && c < cfg_n; c++) {
        u64 va = ext->cfg[c].va;
        u32 sz = ext->cfg[c].size;
        if (read_safe(va, sz, raw)) write_target_line(ext, fd, cfg_name_copy(ext, c), va, raw, sz);
    }
    (void)stock_fs_close(fd);
}

/* ---- Mode 2: trace core 12-item state & LV flush ---- */
static __attribute__((noinline)) u32 trace_core_sig(u64 p, volatile struct g15_ext *ext)
{
    if (!ext) return 0u;
    u8 *raw = (u8 *)(uintptr_t)ext->raw_buf;
    u32 h = 2166136261u;
    for (u32 i = 0u; i < PROBE_TARGET_COUNT; i++) {
        if (!(g_probe_targets[i].flags & PROBE_FLAG_CORE)) continue;
        u64 va = PROBE_BASE + (u64)g_probe_targets[i].off;
        u32 sz = (u32)g_probe_targets[i].size;
        if (read_safe(va, sz, raw)) {
            u32 th = fnv1a_32(raw, sz);
            h ^= th;
            h *= 16777619u;
        }
    }
    h ^= r32(p + Z63_STATE_G10);
    h *= 16777619u;
    return (h ^ (h >> 12)) & 0xfffffu;
}

static __attribute__((noinline)) u32 trace_poll_line(u64 p, volatile struct g15_ext *ext, const char *tag)
{
    if (!ext) return 0u;
    char *buf = (char *)(uintptr_t)ext->io_buf;
    u8 *raw = (u8 *)(uintptr_t)ext->raw_buf;
    struct fmt f = { buf, 0u, sizeof(ext->io_buf) - 1u };
    f_ch(&f, '['); f_u32(&f, uptime_ms()); f_ch(&f, ']'); f_ch(&f, ' ');
    f_str(&f, tag); f_ch(&f, ' ');
    for (u32 i = 0u; i < PROBE_TARGET_COUNT; i++) {
        if (!(g_probe_targets[i].flags & PROBE_FLAG_CORE)) continue;
        u64 va = PROBE_BASE + (u64)g_probe_targets[i].off;
        u32 sz = (u32)g_probe_targets[i].size;
        if (read_safe(va, sz, raw)) {
            u32 v = 0u;
            for (u32 b = 0u; b < 4u && b < sz; b++) v |= ((u32)raw[b]) << (b * 8u);
            f_hex(&f, v, (sz == 1u) ? 2u : (sz == 2u) ? 4u : 8u);
            f_ch(&f, ' ');
        }
    }
    f_kv(&f, s_og, r32(p + Z63_STATE_G10), 8u);
    f_ch(&f, '\n');
    return file_append(s_path_trace, buf, f.n);
}

static __attribute__((noinline)) u32 trace_flush_lv(volatile struct g15_ext *ext)
{
    if (!ext) return 0u;
    u32 s1 = __atomic_load_n(&ext->lv_seq, __ATOMIC_ACQUIRE);
    if ((s1 & 1u) || s1 == ext->lv_flushed_seq) return 0u;
    u64 self = ext->lv_self;
    u32 flg = ext->lv_flag, res = ext->lv_res_lo;
    u32 lvm = ext->lv_mode, lvp = ext->lv_phase;
    __asm__ volatile("dmb ish" ::: "memory");
    u32 s2 = __atomic_load_n(&ext->lv_seq, __ATOMIC_ACQUIRE);
    if (s1 != s2) return 0u;

    ext->lv_flushed_seq = s1;
    char *buf = (char *)(uintptr_t)ext->io_buf;
    struct fmt f = { buf, 0u, sizeof(ext->io_buf) - 1u };
    f_ch(&f, '['); f_u32(&f, uptime_ms()); f_str(&f, s_lv);
    f_kv(&f, s_self, self, 10u);
    f_kv(&f, s_flg, flg, 8u);
    f_kv(&f, s_res, res, 8u);
    f_kv(&f, s_lvm, lvm, 8u);
    f_kv(&f, s_lvp, lvp, 8u);
    f_ch(&f, '\n');
    return file_append(s_path_trace, buf, f.n);
}

/* ---- Mode 3: full 144 + CFG diff baseline & incremental poll -> A:\Z63DIFF.TXT ---- */
/* ---- Mode 3: diff baseline & incremental poll -> per-group Z63D_*.TXT ---- */
static __attribute__((noinline)) u32 write_diff_grouped(volatile struct g15_ext *ext,
                                                        const char *name, u64 va,
                                                        const u8 *raw, u32 sz, u32 tick,
                                                        u32 cfg_extra);

static __attribute__((noinline)) void diff_init_baseline(volatile struct g15_ext *ext)
{
    if (!ext) return;
    u32 cfg_n = ext->cfg_count;
    if (cfg_n > CFG_MAX_ENTRIES) cfg_n = CFG_MAX_ENTRIES;

    char *buf = (char *)(uintptr_t)ext->io_buf;
    u8 *raw = (u8 *)(uintptr_t)ext->raw_buf;

    /* One baseline header per group file, so each file is self-describing. */
    static const char *const grp_paths[GRP_N] = {
        s_pd_geo, s_pd_enc, s_pd_pipe, s_pd_af, s_pd_sys
    };
    for (u32 g = 0u; g < GRP_N; g++) {
        struct fmt f = { buf, 0u, sizeof(ext->io_buf) - 1u };
        f_str(&f, s_diff_hdr);
        f_kv(&f, s_ms, uptime_ms(), 0u);
        f_kv(&f, s_bid, r64(A_HEADER_BUILD), 16u);
        f_kv(&f, s_tgt, PROBE_TARGET_COUNT + cfg_n, 0u);
        f_str(&f, s_diff_end);
        (void)stock_debug_writefile(buf, f.n, grp_paths[g]);
    }

    /* Baseline values go to their own group file; the FNV state is what the poll
     * compares against, so it is filled for every target here regardless of group. */
    for (u32 i = 0u; i < PROBE_TARGET_COUNT; i++) {
        u64 va = PROBE_BASE + (u64)g_probe_targets[i].off;
        u32 sz = (u32)g_probe_targets[i].size;
        if (read_safe(va, sz, raw)) {
            ext->fnv1a[i] = fnv1a_32(raw, sz);
            (void)write_diff_grouped(ext, probe_target_name(i), va, raw, sz, 0u, 0u);
        }
    }
    for (u32 c = 0u; c < CFG_MAX_ENTRIES && c < cfg_n; c++) {
        u64 va = ext->cfg[c].va;
        u32 sz = ext->cfg[c].size;
        if (read_safe(va, sz, raw)) {
            ext->fnv1a[PROBE_TARGET_COUNT + c] = fnv1a_32(raw, sz);
            (void)write_diff_grouped(ext, cfg_name_copy(ext, c), va, raw, sz, 0u, 1u);
        }
    }
    ext->diff_tick = 0u;
    ext->diff_lines = 0u;
}

/* Map a target name to one of the GRP_* files by its first two characters.
 * Implemented as a byte->group lookup table plus a second lookup for the two
 * families that split on the second character. No switch and no if-chain over
 * characters: the compiler lowers both to an indexed jump table and an indirect
 * `br`, which the gate verifier forbids in group code. */
static __attribute__((noinline)) const char *diff_path_for(const char *name, u32 cfg_extra)
{
    /* 'a'..'v' -> GRP_*; 0 = "decide by the second character". */
    static const u8 first[26] = {
        /* a */ GRP_AF,
        /* b */ GRP_SYS,
        /* c */ GRP_SYS,
        /* d */ GRP_PIPE,
        /* e */ GRP_PIPE,
        /* f */ GRP_PIPE,
        /* g */ GRP_GEO,
        /* h */ GRP_ENC,
        /* i */ GRP_SYS,
        /* j */ GRP_PIPE,
        /* k */ GRP_PIPE,
        /* l */ 0xFEu,      /* lv.* -> PIPE, lens.* -> AF  */
        /* m */ GRP_PIPE,
        /* n */ GRP_ENC,
        /* o */ GRP_PIPE,
        /* p */ 0xFDu,      /* plan.* -> GEO, pool.* -> ENC */
        /* q */ GRP_PIPE,
        /* r */ GRP_PIPE,
        /* s */ 0xFCu,      /* sens.* -> ENC, slot.* -> PIPE */
        /* t */ GRP_ENC,
        /* u */ GRP_SYS,
        /* v */ 0xFBu,      /* vid.* -> ENC, v03.* -> SYS  */
        /* w */ GRP_PIPE,
        /* x */ GRP_PIPE,
        /* y */ GRP_PIPE,
        /* z */ GRP_PIPE
    };
    static const char *const paths[GRP_N] = { s_pd_geo, s_pd_enc, s_pd_pipe, s_pd_af, s_pd_sys };
    u32 c0, g;
    if (cfg_extra) return s_pd_cfg;
    c0 = (u32)(u8)name[0];
    g = GRP_PIPE;
    if (c0 >= 'a' && c0 <= 'z') g = first[c0 - 'a'];
    if (g >= GRP_N) {
        u32 c1 = (u32)(u8)name[1];
        if (g == 0xFEu) g = (c1 == 'v') ? GRP_PIPE : GRP_AF;      /* lv vs lens */
        else if (g == 0xFDu) g = (c1 == 'l') ? GRP_GEO : GRP_ENC; /* plan vs pool */
        else if (g == 0xFCu) g = (c1 == 'e') ? GRP_ENC : GRP_PIPE;/* sens vs slot */
        else g = (c1 == 'i') ? GRP_ENC : GRP_SYS;                 /* vid vs v03 */
    }
    return paths[g];
}

static __attribute__((noinline)) u32 write_diff_grouped(volatile struct g15_ext *ext,
                                                        const char *name, u64 va,
                                                        const u8 *raw, u32 sz, u32 tick,
                                                        u32 cfg_extra)
{
    char *buf = (char *)(uintptr_t)ext->io_buf;
    struct fmt f = { buf, 0u, sizeof(ext->io_buf) - 1u };
    f_str(&f, s_diff_tag); f_u32(&f, tick); f_ch(&f, ' ');
    f_str(&f, name); f_ch(&f, ' ');
    f_hex(&f, va, 10u); f_ch(&f, ' ');
    f_bytes(&f, raw, sz); f_ch(&f, '\n');
    return file_append(diff_path_for(name, cfg_extra), buf, f.n);
}

static __attribute__((noinline)) void diff_poll_tick(volatile struct g15_ext *ext)
{
    if (!ext || ext->diff_lines >= DIFF_MAX_LINES) return;
    u32 tick = ++ext->diff_tick;
    u32 cfg_n = ext->cfg_count;
    if (cfg_n > CFG_MAX_ENTRIES) cfg_n = CFG_MAX_ENTRIES;

    u8 *raw = (u8 *)(uintptr_t)ext->raw_buf;
    for (u32 i = 0u; i < PROBE_TARGET_COUNT; i++) {
        if (ext->diff_lines >= DIFF_MAX_LINES) break;
        /* Tier gate: the noisy counters are sampled every 64 / 512 ticks instead of
         * on every poll. Their FNV state is only updated when they are sampled, so a
         * change that happens between samples is reported at the next sample, not
         * lost: the hash still differs from the last stored one. */
        u32 tier = (u32)g_probe_targets[i].flags & PROBE_TIER_MASK;
        if (tier == PROBE_FLAG_TIER1 && (tick & (DIFF_TIER1_EVERY - 1u))) continue;
        if (tier == PROBE_FLAG_TIER2 && (tick & (DIFF_TIER2_EVERY - 1u))) continue;
        u64 va = PROBE_BASE + (u64)g_probe_targets[i].off;
        u32 sz = (u32)g_probe_targets[i].size;
        if (!read_safe(va, sz, raw)) continue;
        u32 h = fnv1a_32(raw, sz);
        if (h != ext->fnv1a[i]) {
            if (write_diff_grouped(ext, probe_target_name(i), va, raw, sz, tick, 0u)) {
                ext->fnv1a[i] = h;
                ext->diff_lines++;
            }
        }
    }
    for (u32 c = 0u; c < CFG_MAX_ENTRIES && c < cfg_n; c++) {
        if (ext->diff_lines >= DIFF_MAX_LINES) break;
        u64 va = ext->cfg[c].va;
        u32 sz = ext->cfg[c].size;
        if (!read_safe(va, sz, raw)) continue;
        u32 h = fnv1a_32(raw, sz);
        u32 slot = PROBE_TARGET_COUNT + c;
        if (h != ext->fnv1a[slot]) {
            if (write_diff_grouped(ext, cfg_name_copy(ext, c), va, raw, sz, tick, 1u)) {
                ext->fnv1a[slot] = h;
                ext->diff_lines++;
            }
        }
    }
    /* Computed targets are not built in this configuration: the probe group's 8 KiB code slot is
     * already full, and the H.265 playback fix (G10) takes precedence. The design is recorded in
     * probe_targets.h for when the slot is trimmed. */
}

/* ---- Card-detect poll entry (called by gate.c::z63_armed when G15 LIVE) ---- */
void z63_g15_poll(u64 p)
{
    u32 st0 = z63g_acq32(p + Z63_STATE_G15);
    if ((st0 & 3u) == 0u && ((st0 >> 8) & 3u) == 0u) return;
    if (!g15_trylock(p)) return;

    /* Reload state under IO_BUSY_BIT lock so req/req_seq/cur/snap_cnt/hb are consistent. */
    u32 st = z63g_acq32(p + Z63_STATE_G15);
    u32 req = st & 3u, req_seq = (st >> 2) & 3u, cur = (st >> 8) & 3u;
    u32 snap_cnt = (st >> 16) & 0xffu, hb = (st >> 24) & 0x7fu;

    volatile struct g15_ext *ext = g15_ext_ptr(p);
    if (!ext) {
        g15_unlock_only(p);
        return;
    }
    u64 tr_addr = p + Z63_STATE_G15 + 4u;

    /* Check mode transition or re-triggered SNAP */
    u32 snap_retrig = (req == 1u && cur == 1u && ext->snap_seen_seq != req_seq) ? 1u : 0u;
    if (req != cur || snap_retrig) {
        if (cur == 2u && req != 2u) (void)trace_poll_line(p, ext, s_stop);
        if (req == 0u) {
            g15_unlock_hi(p, 0u, snap_cnt, 0u);
            return;
        }
        cfg_load_once(ext);
        if (req == 1u) {
            snap_cnt = (snap_cnt + 1u) & 0xffu;
            write_snapshot(p, ext, snap_cnt);
            ext->snap_seen_seq = req_seq;
            g15_unlock_hi(p, 1u, snap_cnt, 0u);
            return;
        }
        if (req == 2u) {
            (void)stock_debug_writefile(s_trc_hdr, sizeof(s_trc_hdr) - 1u, s_path_trace);
            u32 sig = trace_core_sig(p, ext);
            __atomic_store_n((volatile u32 *)(uintptr_t)tr_addr, 1u | (sig << 12), __ATOMIC_RELEASE);
            (void)trace_poll_line(p, ext, s_start);
            g15_unlock_hi(p, 2u, snap_cnt, 0u);
            return;
        }
        /* req == 3u: DIFF mode */
        diff_init_baseline(ext);
        g15_unlock_hi(p, 3u, snap_cnt, 0u);
        return;
    }

    if (cur == 3u) {
        diff_poll_tick(ext);
        g15_unlock_only(p);
        return;
    }
    if (cur != 2u) {
        g15_unlock_only(p);
        return;
    }

    /* Mode 2 active poll */
    u32 tr = z63g_acq32(tr_addr), lines = tr & 0xfffu;
    if (lines < TRACE_MAX_LINES && trace_flush_lv(ext)) {
        lines++;
        __atomic_store_n((volatile u32 *)(uintptr_t)tr_addr, (tr & ~0xfffu) | (lines & 0xfffu), __ATOMIC_RELEASE);
    }
    if (lines >= TRACE_MAX_LINES) {
        g15_unlock_only(p);
        return;
    }

    u32 sig = trace_core_sig(p, ext);
    u32 prev_sig = (tr >> 12) & 0xfffffu;
    u32 rec = (r32(A_MOVIE_WORK) != 0u || r32(A_MOVIE_OUT) != 0u) ? 1u : 0u;
    hb = rec ? ((hb + 1u) & 0x7fu) : 0u;

    if (sig != prev_sig) {
        if (trace_poll_line(p, ext, s_state)) {
            __atomic_store_n((volatile u32 *)(uintptr_t)tr_addr, ((lines + 1u) & 0xfffu) | (sig << 12), __ATOMIC_RELEASE);
        }
    } else if (rec && (hb % 5u) == 0u) {
        if (trace_poll_line(p, ext, s_hb)) {
            __atomic_store_n((volatile u32 *)(uintptr_t)tr_addr, ((lines + 1u) & 0xfffu) | (sig << 12), __ATOMIC_RELEASE);
        }
    }
    g15_unlock_hi(p, 2u, snap_cnt, hb);
}

/* ---- Live codec & LV hooks (100% loop-free for independent verifier) ---- */
static inline __attribute__((unused)) char hex_nib(u32 d) { return s_hex[d & 0xfu]; }
static __attribute__((noinline)) void put_hex8(char *dst, u32 v)
{
    dst[0] = s_hex[(v >> 28) & 0xfu];
    dst[1] = s_hex[(v >> 24) & 0xfu];
    dst[2] = s_hex[(v >> 20) & 0xfu];
    dst[3] = s_hex[(v >> 16) & 0xfu];
    dst[4] = s_hex[(v >> 12) & 0xfu];
    dst[5] = s_hex[(v >> 8) & 0xfu];
    dst[6] = s_hex[(v >> 4) & 0xfu];
    dst[7] = s_hex[v & 0xfu];
}

#ifdef Z63_SITE_H265_COPY
void z63h_h265_copy_g15(u64 p, u32 ph, void *out, const void *input, u64 bytes, u64 index)
{
    (void)input;
    if (ph != Z63_LIVE || !out || bytes != 36u) return;
    u32 st = z63g_acq32(p + Z63_STATE_G15);
    if ((st & 3u) != 2u || ((st >> 8) & 3u) != 2u) return;
    volatile struct g15_ext *ext = g15_ext_ptr(p);
    if (!ext || !g15_trylock(p)) return;

    u64 tr_addr = p + Z63_STATE_G15 + 4u;
    u32 tr = z63g_acq32(tr_addr), lines = tr & 0xfffu;
    if (lines < TRACE_MAX_LINES) {
        const volatile u32 *row = (const volatile u32 *)out;
        char *buf = (char *)(uintptr_t)ext->io_buf;
        buf[0] = '['; put_hex8(buf + 1, uptime_ms());
        buf[9] = ']'; buf[10] = ' '; buf[11] = 'H'; buf[12] = '2'; buf[13] = '6'; buf[14] = '5';
        buf[15] = ' '; buf[16] = 'i'; buf[17] = '=';
        buf[18] = hex_nib(((u32)index >> 4) & 0xfu);
        buf[19] = hex_nib((u32)index & 0xfu);
        buf[20] = ' ';
        u32 pos = 21u;
#pragma clang loop unroll(full)
        for (u32 k = 0u; k < 9u; k++) {
            put_hex8(buf + pos, row[k]);
            buf[pos + 8u] = (k == 8u) ? '\n' : ' ';
            pos += 9u;
        }
        if (file_append(s_path_trace, buf, pos)) {
            __atomic_store_n((volatile u32 *)(uintptr_t)tr_addr, (tr & ~0xfffu) | ((lines + 1u) & 0xfffu), __ATOMIC_RELEASE);
        }
    }
    g15_unlock_only(p);
}

#endif /* Z63_SITE_H265_COPY */

static __attribute__((noinline)) u32 trace_rate_row(u64 p, u32 is_prores, void *request, void *row, u32 applied)
{
    volatile struct g15_ext *ext = g15_ext_ptr(p);
    if (!ext || !g15_trylock(p)) return applied;
    u64 tr_addr = p + Z63_STATE_G15 + 4u;
    u32 tr = z63g_acq32(tr_addr), lines = tr & 0xfffu;
    if (lines < TRACE_MAX_LINES) {
        char *buf = (char *)(uintptr_t)ext->io_buf;
        buf[0] = '['; put_hex8(buf + 1, uptime_ms());
        buf[9] = ']'; buf[10] = ' ';
        u32 pos = 11u;
        if (is_prores) {
            buf[pos++] = 'P'; buf[pos++] = 'R'; buf[pos++] = 'O'; buf[pos++] = 'R'; buf[pos++] = 'E'; buf[pos++] = 'S';
        } else {
            buf[pos++] = 'N'; buf[pos++] = 'R'; buf[pos++] = 'A'; buf[pos++] = 'W';
        }
        buf[pos++] = ' ';
        if (request) {
            const volatile u32 *rq = (const volatile u32 *)request;
            buf[pos++] = 'r'; buf[pos++] = '=';
#pragma clang loop unroll(full)
            for (u32 k = 0u; k < 4u; k++) {
                put_hex8(buf + pos, rq[k]);
                buf[pos + 8u] = ' ';
                pos += 9u;
            }
        }
        const volatile u32 *rw = (const volatile u32 *)row;
        buf[pos++] = 'd'; buf[pos++] = '=';
#pragma clang loop unroll(full)
        for (u32 k = 0u; k < 6u; k++) {
            put_hex8(buf + pos, rw[k]);
            buf[pos + 8u] = (k == 5u) ? '\n' : ' ';
            pos += 9u;
        }
        if (file_append(s_path_trace, buf, pos)) {
            __atomic_store_n((volatile u32 *)(uintptr_t)tr_addr, (tr & ~0xfffu) | ((lines + 1u) & 0xfffu), __ATOMIC_RELEASE);
        }
    }
    g15_unlock_only(p);
    return applied;
}

u32 z63h_nraw_copy_g15(u64 p, u32 ph, void *request, void *row, u32 applied)
{
    if (ph != Z63_LIVE || !row) return applied;
    u32 st = z63g_acq32(p + Z63_STATE_G15);
    if ((st & 3u) == 2u && ((st >> 8) & 3u) == 2u) return trace_rate_row(p, 0u, request, row, applied);
    return applied;
}

u32 z63h_prores_copy_g15(u64 p, u32 ph, void *request, void *row, u32 applied)
{
    if (ph != Z63_LIVE || !row) return applied;
    u32 st = z63g_acq32(p + Z63_STATE_G15);
    if ((st & 3u) == 2u && ((st >> 8) & 3u) == 2u) return trace_rate_row(p, 1u, request, row, applied);
    return applied;
}

/* CRITICAL: NO FILESRV I/O here (30-60 Hz LV display path). Lock-free seqlock latch into p15 only. */
void z63h_lv_display_g15(u64 p, u32 ph, void *self, u32 flag, u64 result)
{
    if (ph != Z63_LIVE) return;
    u32 st = z63g_acq32(p + Z63_STATE_G15);
    if ((st & 3u) != 2u || ((st >> 8) & 3u) != 2u) return;
    volatile struct g15_ext *ext = g15_ext_ptr(p);
    if (!ext) return;

    u32 seq = __atomic_load_n(&ext->lv_seq, __ATOMIC_RELAXED);
    if (seq & 1u) return;
    if (!z63g_cas32((u64)(uintptr_t)&ext->lv_seq, seq, seq + 1u)) return;
    ext->lv_self = (u64)(uintptr_t)self;
    ext->lv_flag = flag;
    ext->lv_res_lo = (u32)result;
    ext->lv_mode = r32(A_LV_MODE);
    ext->lv_phase = r32(A_LV_PHASE);
    __atomic_store_n(&ext->lv_seq, seq + 2u, __ATOMIC_RELEASE);
}

u32 z63r_g15(u64 p)
{
    if (p) {
        __atomic_store_n((volatile u32 *)(uintptr_t)(p + Z63_STATE_G15), 0u, __ATOMIC_RELEASE);
        __atomic_store_n((volatile u32 *)(uintptr_t)(p + Z63_STATE_G15 + 4u), 0u, __ATOMIC_RELEASE);
        volatile struct g15_ext *ext = g15_ext_ptr(p);
        if (ext) {
            ext->cfg_loaded = 0u;
            ext->cfg_count = 0u;
            ext->diff_tick = 0u;
            ext->diff_lines = 0u;
            ext->snap_seen_seq = 0u;
            ext->lv_seq = 0u;
            ext->lv_flushed_seq = 0u;
            ext->lv_self = 0ull;
            ext->lv_flag = 0u;
            ext->lv_res_lo = 0u;
            ext->lv_mode = 0u;
            ext->lv_phase = 0u;
        }
    }
    return 0u;
}
