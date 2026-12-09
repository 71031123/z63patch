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
/* G14, full Simplified Chinese vector font (HIF) external loader.
 *
 * Declared by z63patch/gate_groups/zhfont.py. Single BL->BL record at 0x4033788C
 * (FUN_40337570's only call to font_ptr_lookup 0x40339DBC).
 *
 * Bare-metal & concurrency guarantees:
 *   - First memory access is z63g_page() (acquire load of Z63_P).
 *   - Zero .data/.bss/.got, zero unbounded loops (every loop is fully unrolled or
 *     bounded-depth helper calls), stack bound <= 256 B.
 *   - Concurrency / reentrancy guard: G14's 8-byte state at Z63_STATE_G14 holds
 *     state (u32: 0=idle, 1=loading, 2=done) + diag (u32). Only one task can win
 *     z63g_cas32(state, 0, 1); concurrent callers immediately pass through to
 *     stock_font_lookup() with zero double-alloc and zero spin.
 *   - Corrupt / missing file degrades safely to stock 801-hanzi font with zero
 *     heap leak and zero repeated card I/O.
 *   - z63r_g14 restores RAM_SIZE_TABLE_SLOT / RAM_PTR_TABLE_SLOT to stock ROM
 *     tables under Q on disarm.
 */
#include <stdint.h>
#include "../gate_api.h"

typedef uint8_t  u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef int32_t  i32;
typedef uint64_t u64;

#define G14 14u

#ifdef Z63_TARGET_C200
#define STOCK_PTR_TABLE_VA  0x42E99B70ULL
#define STOCK_SIZE_TABLE_VA 0x42E99C30ULL
#define RAM_PTR_TABLE_SLOT  0xA0305B958ULL
#define RAM_SIZE_TABLE_SLOT 0xA0305B960ULL
#define FONT_CACHE_CNT_ADDR 0xA02FBCD80ULL /* OpenVG 24-slot font cache count (C2.00; 0x402F6B60) */
#else
#define STOCK_PTR_TABLE_VA  0x42E99B70ULL
#define STOCK_SIZE_TABLE_VA 0x42E99C30ULL
#define RAM_PTR_TABLE_SLOT  0xA0305F958ULL
#define RAM_SIZE_TABLE_SLOT 0xA0305F960ULL
#define FONT_CACHE_CNT_ADDR 0xA02FC0D80ULL /* OpenVG 24-slot font cache count (C2.01; 0x402F6B60) */
#endif

#define FONT_TABLE_COUNT    24u
#define FONT_CACHE_SAFE_MAX 23u            /* refuse table swap if >=23/24 cache slots occupied */
#define FONT_ID_ZH_CN       2u

#define HIF_MIN_SIZE        64u
#define HIF_MAX_SIZE        (6u * 1024u * 1024u)
#define READ_CHUNK_MAX      (1024u * 1024u)

/* Retry card open until ~6.0s after boot (24 MHz cntpct_el0) before locking fallback. */
#define BOOT_RETRY_END_TICKS 144000000ULL

#define G14_ST_IDLE    0u
#define G14_ST_LOADING 1u
#define G14_ST_DONE    2u

u64   stock_font_lookup(u64 font_id);
i32   stock_fs_open(const char *path, u32 flags, u32 attr);
i32   stock_fs_read(i32 fd, void *buf, u32 len, u32 *out_done);
i32   stock_fs_seek(i32 fd, u32 off, u32 whence, u32 *out_pos);
i32   stock_fs_close(i32 fd);
void *stock_alloc(u32 size, u64 pool_idx);
void  stock_free(void *ptr);
void *stock_memcpy(void *dst, const void *src, u64 n);

static inline u64 read_cntpct(void)
{
    u64 v;
    __asm__ volatile("mrs %0, cntpct_el0" : "=r"(v));
    return v;
}

static inline void dsb_sy(void)
{
    __asm__ volatile("dsb sy" ::: "memory");
}

static inline void g14_set_state(u64 p, u32 st, u32 diag)
{
    *(volatile u32 *)(uintptr_t)(p + Z63_STATE_G14 + 4u) = diag;
    __atomic_store_n((u32 *)(uintptr_t)(p + Z63_STATE_G14), st, __ATOMIC_RELEASE);
}

static __attribute__((noinline)) i32 g14_open_any(void)
{
    static const char p0[] = "A:\\FONTS\\ZH_FULL.HIF";
    static const char p1[] = "B:\\FONTS\\ZH_FULL.HIF";
    static const char p2[] = "A:\\NLOADER\\FONTS\\ZH_FULL.HIF";
    static const char p3[] = "B:\\NLOADER\\FONTS\\ZH_FULL.HIF";
    i32 fd = stock_fs_open(p0, 0u, 0u);
    if (fd >= 0) return fd;
    fd = stock_fs_open(p1, 0u, 0u);
    if (fd >= 0) return fd;
    fd = stock_fs_open(p2, 0u, 0u);
    if (fd >= 0) return fd;
    return stock_fs_open(p3, 0u, 0u);
}

/* Validate 52-byte HIF header magic in its own leaf frame so hdr[64] does not stack with read_16. */
static __attribute__((noinline)) u32 g14_check_hdr(i32 fd)
{
    u8 hdr[52];
    u32 got = 0;
    i32 rc = stock_fs_read(fd, hdr, 52u, &got);
    if (rc != 0 || got != 52u) return 0u;
    if (hdr[0] != 'h' || hdr[1] != 'i' || hdr[2] != 'f' || hdr[3] != 1u) return 0u;
    return 1u;
}

static inline u16 rd_u16le(const u8 *b)
{
    return (u16)((u32)b[0] | ((u32)b[1] << 8));
}

static inline u32 rd_u32le(const u8 *b)
{
    return (u32)b[0] | ((u32)b[1] << 8) | ((u32)b[2] << 16) | ((u32)b[3] << 24);
}

/* Structural validation of full HIF image in RAM (magic, flags, section offsets, cmap bounds). */
static __attribute__((noinline)) u32 g14_valid_hif(const u8 *dst, u32 fsize)
{
    if (fsize < HIF_MIN_SIZE || fsize > HIF_MAX_SIZE) return 0u;
    if (dst[0] != 'h' || dst[1] != 'i' || dst[2] != 'f' || dst[3] != 1u) return 0u;
    if (rd_u16le(dst + 6u) != 0u) return 0u;
    u32 off_cmap = rd_u32le(dst + 0x28u);
    u32 off_loca = rd_u32le(dst + 0x2Cu);
    u32 off_glyf = rd_u32le(dst + 0x30u);
    if (off_cmap < 52u || off_cmap >= off_loca || off_loca >= off_glyf || off_glyf >= fsize) return 0u;
    if (off_loca - off_cmap < 2u) return 0u;
    u32 cmap_cnt = (u32)rd_u16le(dst + off_cmap);
    if (cmap_cnt == 0u || (u64)off_cmap + 2ULL + (u64)cmap_cnt * 6ULL > (u64)off_loca) return 0u;
    return 1u;
}

/* Loop-free bounded chunked read: 1 -> 4 -> 16 -> 64 calls (up to 64 * 1 MiB or 64 * 64 KiB = 4 MiB). */
static __attribute__((noinline)) u32 g14_read_1(i32 fd, u8 *dst, u32 total, u32 fsize)
{
    if (total >= fsize) return total;
    u32 rem = fsize - total;
    u32 chunk = rem > READ_CHUNK_MAX ? READ_CHUNK_MAX : rem;
    u32 rd = 0;
    i32 rc = stock_fs_read(fd, dst + total, chunk, &rd);
    if (rc != 0 || rd == 0u || rd > chunk) return 0xffffffffu;
    return total + rd;
}

static __attribute__((noinline)) u32 g14_read_4(i32 fd, u8 *dst, u32 total, u32 fsize)
{
    total = g14_read_1(fd, dst, total, fsize);
    total = g14_read_1(fd, dst, total, fsize);
    total = g14_read_1(fd, dst, total, fsize);
    return g14_read_1(fd, dst, total, fsize);
}

static __attribute__((noinline)) u32 g14_read_16(i32 fd, u8 *dst, u32 total, u32 fsize)
{
    total = g14_read_4(fd, dst, total, fsize);
    total = g14_read_4(fd, dst, total, fsize);
    total = g14_read_4(fd, dst, total, fsize);
    return g14_read_4(fd, dst, total, fsize);
}

static __attribute__((noinline)) u32 g14_cache_ok(void)
{
    return z63g_ld32(FONT_CACHE_CNT_ADDR) < FONT_CACHE_SAFE_MAX;
}

static __attribute__((noinline)) void g14_try_load(u64 p)
{
    if (!g14_cache_ok()) {
        g14_set_state(p, G14_ST_DONE, 8u);
        return;
    }

    i32 fd = g14_open_any();
    if (fd < 0) {
        if (read_cntpct() < BOOT_RETRY_END_TICKS) {
            g14_set_state(p, G14_ST_IDLE, 10u);
        } else {
            g14_set_state(p, G14_ST_DONE, 1u);
        }
        return;
    }

    if (!g14_check_hdr(fd)) {
        (void)stock_fs_close(fd);
        g14_set_state(p, G14_ST_DONE, 2u);
        return;
    }

    u32 fsize = 0, pos0 = 0;
    if (stock_fs_seek(fd, 0u, 2u, &fsize) != 1 || fsize < HIF_MIN_SIZE || fsize > HIF_MAX_SIZE) {
        (void)stock_fs_close(fd);
        g14_set_state(p, G14_ST_DONE, 3u);
        return;
    }
    if (stock_fs_seek(fd, 0u, 0u, &pos0) != 1 || pos0 != 0u) {
        (void)stock_fs_close(fd);
        g14_set_state(p, G14_ST_DONE, 4u);
        return;
    }

    /* Single allocation: [0..255]=ptr table, [256..511]=size table, [512..]=HIF data */
    u8 *buf = (u8 *)stock_alloc(fsize + 512u, 0u);
    if (!buf) {
        (void)stock_fs_close(fd);
        g14_set_state(p, G14_ST_DONE, 5u);
        return;
    }

    u8 *dst = buf + 512u;
    u32 total = 0u;
    total = g14_read_16(fd, dst, total, fsize);
    total = g14_read_16(fd, dst, total, fsize);
    total = g14_read_16(fd, dst, total, fsize);
    total = g14_read_16(fd, dst, total, fsize);
    (void)stock_fs_close(fd);

    if (total != fsize) {
        stock_free(buf);
        g14_set_state(p, G14_ST_DONE, 6u);
        return;
    }
    if (!g14_valid_hif(dst, fsize)) {
        stock_free(buf);
        g14_set_state(p, G14_ST_DONE, 2u);
        return;
    }

    u64 *shadow_ptrs = (u64 *)buf;
    u32 *shadow_sizes = (u32 *)(buf + 256u);
    (void)stock_memcpy(shadow_ptrs, (const void *)STOCK_PTR_TABLE_VA, FONT_TABLE_COUNT * sizeof(u64));
    (void)stock_memcpy(shadow_sizes, (const void *)STOCK_SIZE_TABLE_VA, FONT_TABLE_COUNT * sizeof(u32));
    shadow_ptrs[FONT_ID_ZH_CN] = (u64)(uintptr_t)dst;
    shadow_sizes[FONT_ID_ZH_CN] = fsize;
    *(volatile u64 *)(buf + 0x1C0u) = 0x99ULL;
    *(volatile u64 *)(buf + 0x1C8u) = (u64)fsize;

    /* Guard against late publication if disarm started or font cache filled during card I/O. */
    if (z63g_phase(p, G14) != Z63_LIVE || !g14_cache_ok()) {
        stock_free(buf);
        g14_set_state(p, G14_ST_DONE, z63g_phase(p, G14) != Z63_LIVE ? 7u : 8u);
        return;
    }

    dsb_sy();
    *(volatile u64 *)(uintptr_t)RAM_SIZE_TABLE_SLOT = (u64)(uintptr_t)shadow_sizes;
    dsb_sy();
    *(volatile u64 *)(uintptr_t)RAM_PTR_TABLE_SLOT = (u64)(uintptr_t)shadow_ptrs;
    dsb_sy();

    g14_set_state(p, G14_ST_DONE, 0x99u);
}

u64 z63_g14_font_lookup(u64 font_id);
u64 z63_g14_font_lookup(u64 font_id)
{
    u64 p = z63g_page();
    if (p && (font_id & 0xFFULL) == FONT_ID_ZH_CN &&
        z63g_acq32(p + Z63_STATE_G14) == G14_ST_IDLE &&
        z63g_ld64(RAM_PTR_TABLE_SLOT) == STOCK_PTR_TABLE_VA) {
        u32 ph = z63g_act_enter(p, G14);
        if (ph) {
            if (ph == Z63_LIVE && z63g_cas32(p + Z63_STATE_G14, G14_ST_IDLE, G14_ST_LOADING)) {
                g14_try_load(p);
            }
            z63g_act_leave(p, G14);
        }
    }
    return stock_font_lookup(font_id);
}

/* Restore callback (disarm under Q): defer while loader is active; lock out late loads; restore ROM tables. */
u32 z63r_g14(u64 page);
u32 z63r_g14(u64 page)
{
    if (page != 0ULL) {
        if (z63g_acq32(page + Z63_STATE_G14) == G14_ST_LOADING) {
            return 1u;
        }
        (void)z63g_cas32(page + Z63_STATE_G14, G14_ST_IDLE, G14_ST_DONE);
    }
    if (z63g_ld64(RAM_PTR_TABLE_SLOT) != STOCK_PTR_TABLE_VA ||
        z63g_ld64(RAM_SIZE_TABLE_SLOT) != STOCK_SIZE_TABLE_VA) {
        dsb_sy();
        *(volatile u64 *)(uintptr_t)RAM_SIZE_TABLE_SLOT = STOCK_SIZE_TABLE_VA;
        dsb_sy();
        *(volatile u64 *)(uintptr_t)RAM_PTR_TABLE_SLOT = STOCK_PTR_TABLE_VA;
        dsb_sy();
    }
    return 0u;
}
