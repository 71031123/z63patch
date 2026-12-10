// SPDX-License-Identifier: AGPL-3.0-only
// SPDX-FileCopyrightText: 2026 RdWing / AnyZcam S43-S44
/**
 * Z6III C2.00 Minimal Flash Card-Loader (S44: Shutdown + Early-Wake Clean Restore)
 *
 * Linked at 0x40194180 (strictly <= 3,424 B, ending before 0x40194EE0,
 * 100% inside NOR Unit 12 copied window W3).
 *
 * S44 Fix (Real-Camera Soft Power-Off / Standby-Wake Crash):
 *   On soft power-off or standby wake, Z6III preserves DRAM text (so HOOK and all
 *   installed K_CODE hooks still point to 0x401Axxxx) while resetting the RTOS heap
 *   and MMU page tables (0x401A0000..0x40200000 -> all-zero XIP NOR).
 *   This loader arms TWO runtime-only hooks (NOR units remain strictly [12, 25]):
 *     - Option A (0x40D70A44, WaitShutdownPhase CPU0 -> sub_4019502C in SRAM):
 *       Runs with IRQs disabled & DAIF masked on BOTH power-switch OFF and auto-standby.
 *     - Option B (0x40D71300, FUN_40d710dc post-DRAM-text-remap barrier):
 *       Belt-and-suspenders catch if a forced standby/reset bypassed Option A.
 *   Both call z63_cleanup_all() in W3 (never unmapped), which synchronously restores
 *   ALL K_CODE hooks (including the 2 RF_PIN deny hooks), restores HOOK -> BL LOADER_BASE,
 *   restores Option A/B hooks -> stock, zeros STATUS/GUARD/ANCHOR, and remaps the 96 L3
 *   PTEs back to stock XIP NOR.
 */
#include <stdint.h>

typedef uint8_t  u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef uint64_t u64;

#define R8(a)    (*(volatile const u8  *)(uintptr_t)(a))
#define R32(a)   (*(volatile const u32 *)(uintptr_t)(a))
#define R64(a)   (*(volatile const u64 *)(uintptr_t)(a))
#define W32(a,v) (*(volatile u32 *)(uintptr_t)(a) = (u32)(v))

/* ---- C2.00 Fixed Addresses ---- */
#define LOADER_BASE       0x40194180ull
#define STATUS_VA         0x40194EE0ull
#define GUARD_VA          0x40194F00ull
#define GUARD_BYTES       112u
#define PATCH_VA          0x401A0000ull
#define PATCH_BYTES       0x60000u       /* 393,216 B = 96 x 4 KiB pages */
#define PATCH_ALLOC_BYTES 0x61000u       /* 388 KiB for guaranteed 4 KiB align */
#define PATCH_L3_IDX      0x1A0u         /* (0x401A0000 >> 12) & 511 */
#define PATCH_PAGES       96u
#define HOOK_VA           0x4032768Cull
#define POLL_VA           0x403277C0ull
#define SHUTDOWN_HOOK_VA  0x40D70A44ull  /* WaitShutdownPhase CPU0: bl 0x416684F0 */
#define SHUTDOWN_STOCK_VA 0x416684F0ull
#define WAKE_HOOK_VA      0x40D71300ull  /* FUN_40d710dc post-DRAM-text-remap barrier: bl 0x41186A54 */
#define WAKE_STOCK_VA     0x41186A54ull
#define GATE_HEADER_OFF   0x5FF00u       /* 0x401FFF00 - 0x401A0000 */
#define GATE_MAGIC        0x314554414733365Aull /* "Z63GATE1" */
#define TEXT_LO           0x40200000ull
#define TEXT_HI           0x41800000ull

/* C2.00 DRAM addresses */
#define RAM_LO            0xA00000000ull
#define RAM_HI            0xA40000000ull
#define RAM(off)          (RAM_LO + (u64)(off))
#define DETECT            RAM(0x03059AA0u)
#define DETECT_SD_PRES    RAM(0x03059AB1u)
#define DETECT_SD_EVENT   RAM(0x03059AB8u)
#define CARD_PRESENT      1u
#define UPDATE_CLIENT     RAM(0x0406FC60u)
#define PINS_CLOSED       RAM(0x02FB07F8u)
#define UPDATER_BUSY      RAM(0x0305121Cu)
#define STILLS_WRITER     RAM(0x03D43AC8u)
#define HEAP_LOCK         RAM(0x04EE2A40u)
#define ROOT              RAM(0x04F08000u)
#define TABLES_END        RAM(0x04FC8000u)
#define ALIAS_DELTA       0x400000000ull
#define RAM_L1            40u            /* (0xA00000000 >> 30) & 511 */
#define ALIAS_L1          56u            /* (0xE00000000 >> 30) & 511 */
#define OA_MASK           0x0000FFFFFFFFF000ull

/* Protocol & retry tuning (S43 15s cold-boot retry window preserved) */
#define FW_VERSION_C200   0x00020000u
#define SETTLE_POLLS      16u
#define MAX_OPEN_TRIES    30u

/* Diagnostic status block at 0x40194EE0 (32 B, little-endian) */
#define STATUS_MAGIC      0x5A36434Cu    /* "Z6CL" */
enum {
    ST_IDLE            = 0u,
    ST_LOADED          = 1u,
    ST_ERR_NO_ARM      = 2u,
    ST_ERR_ARM_BAD     = 3u,
    ST_ERR_NO_PATCH    = 4u,
    ST_ERR_HDR_BAD     = 5u,
    ST_ERR_READ        = 6u,
    ST_ERR_PAYLOAD_CRC = 7u,
    ST_ERR_MAP         = 8u,
    ST_ERR_HOOK        = 9u,
};

u32 z63_loader_step(void);
void z63_cleanup_all(void);
void z63_shutdown_entry(void);
void z63_wake_entry(void);
int stock_fs_open(const char *path, u32 mode, u32 flags);
int stock_fs_read(int fd, void *buffer, u32 bytes, u32 *count);
int stock_fs_close(int fd);
int stock_heap_alloc(u32 bytes, void **out);
int stock_heap_trylock(u64 lock);
int stock_heap_unlock(u64 lock);

/* ---- Entry point at 0x40194180 (.text.entry placed first by linker.py) ---- */
__asm__(
".section .text.entry, \"ax\", %progbits\n"
".p2align 2\n"
".global z63_loader_entry\n"
".type z63_loader_entry, %function\n"
"z63_loader_entry:\n"
"  stp x29, x30, [sp, #-16]!\n"
"  bl z63_loader_step\n"
"  ldp x29, x30, [sp], #16\n"
"  cbnz w0, 1f\n"
"  movz x16, #0x77c0\n"
"  movk x16, #0x4032, lsl #16\n"
"  br x16\n"
"1:\n"
"  movz x16, #0x4f00\n"
"  movk x16, #0x4019, lsl #16\n"
"  br x16\n"
".size z63_loader_entry, .-z63_loader_entry\n"

".text\n"
".p2align 2\n"
".global z63_shutdown_entry\n"
".type z63_shutdown_entry, %function\n"
"z63_shutdown_entry:\n"
"  stp x29, x30, [sp, #-16]!\n"
"  bl z63_cleanup_all\n"
"  ldp x29, x30, [sp], #16\n"
"  movz x16, #0x84f0\n"
"  movk x16, #0x4166, lsl #16\n"
"  br x16\n"
".size z63_shutdown_entry, .-z63_shutdown_entry\n"

".p2align 2\n"
".global z63_wake_entry\n"
".type z63_wake_entry, %function\n"
"z63_wake_entry:\n"
"  stp x29, x30, [sp, #-16]!\n"
"  bl z63_cleanup_all\n"
"  ldp x29, x30, [sp], #16\n"
"  mov w0, #4\n"
"  movz x16, #0x6a54\n"
"  movk x16, #0x4118, lsl #16\n"
"  br x16\n"
".size z63_wake_entry, .-z63_wake_entry\n"

".macro Z63_JMP name, lo, hi\n"
".p2align 2\n"
".global \\name\n"
".type \\name, %function\n"
"\\name:\n"
"  movz x16, #\\lo\n"
"  movk x16, #\\hi, lsl #16\n"
"  br x16\n"
".size \\name, .-\\name\n"
".endm\n"
"Z63_JMP stock_fs_open,      0x3674, 0x402e\n"
"Z63_JMP stock_fs_read,      0x3774, 0x402e\n"
"Z63_JMP stock_fs_close,     0x36d4, 0x402e\n"
"Z63_JMP stock_heap_alloc,   0x0d08, 0x4017\n"
"Z63_JMP stock_heap_trylock, 0x2f0c, 0x4017\n"
"Z63_JMP stock_heap_unlock,  0x2f10, 0x4017\n"
);

#define NOINLINE __attribute__((noinline))
#pragma clang attribute push(__attribute__((minsize)), apply_to=function)

NOINLINE static u32 x_cas32(u64 a, u32 old_v, u32 new_v) {
    u32 v, s, t, r;
    __asm__ volatile(
        "mov %w[t], #64\n"
        "1: ldaxr %w[v], [%[a]]\n"
        "cmp %w[v], %w[o]\n"
        "b.ne 3f\n"
        "stlxr %w[s], %w[n], [%[a]]\n"
        "cbz %w[s], 2f\n"
        "subs %w[t], %w[t], #1\n"
        "b.ne 1b\n"
        "3: clrex\n"
        "mov %w[r], #0\n"
        "b 4f\n"
        "2: mov %w[r], #1\n"
        "4:\n"
        : [v]"=&r"(v), [s]"=&r"(s), [t]"=&r"(t), [r]"=&r"(r)
        : [a]"r"(a), [o]"r"(old_v), [n]"r"(new_v)
        : "memory", "cc");
    return r;
}

/* Leaf attribute mask: PXN(53) | AF(10) | SH(9:8) | AP[1](7) | ATTR(4:2) */
#define LEAF_MASK ((1ull << 53) | 0x79Cull)
#define CODE_LEAF 0x78Cull
#define DATA_LEAF ((1ull << 53) | 0x70Cull)

/* Walk VA in TTBR0_EL1 (ROOT) expecting a code_leaf. Returns PA (0 on fault); sets *out_l3 if L3. */
NOINLINE static u64 walk_code(u64 va, u64 *out_l3) {
    u64 t = ROOT;
    if (va >> 39) return 0;
    for (u32 shift = 30u; ; shift -= 9u) {
        u64 d = R64(t + ((va >> shift) & 511u) * 8u);
        u32 ty = (u32)d & 3u;
        if (!(ty & 1u)) return 0;
        if ((shift == 12u) ? (ty == 3u) : (ty == 1u)) {
            if ((d & LEAF_MASK) != CODE_LEAF) return 0;
            if (out_l3) *out_l3 = (shift == 12u) ? t : 0ull;
            u64 mask = (1ull << shift) - 1ull;
            return (d & OA_MASK & ~mask) | (va & mask);
        }
        if (shift == 12u || (d & (15ull << 59))) return 0;
        t = d & OA_MASK;
        if ((t - ROOT) >= (TABLES_END - ROOT)) return 0;
    }
}

NOINLINE static int alias_l1_ok(void) {
    u64 el, tcr, ttbr, mair, sctlr;
    __asm__ volatile(
        "mrs %0, CurrentEL\n"
        "mrs %1, tcr_el1\n"
        "mrs %2, ttbr0_el1\n"
        "mrs %3, mair_el1\n"
        "mrs %4, sctlr_el1\n"
        : "=r"(el), "=r"(tcr), "=r"(ttbr), "=r"(mair), "=r"(sctlr));
    if (el != 4u || (tcr & 0xC03Fu) != 25u || ((mair >> 24) & 255u) != 255u ||
        (sctlr & 0x1005u) != 0x1005u || (ttbr & OA_MASK) != ROOT)
        return 0;
    u64 a = R64(ROOT + ALIAS_L1 * 8u);
    return (a & (OA_MASK | LEAF_MASK | (3ull << 6) | 3ull)) ==
           (RAM_LO | DATA_LEAF | (1ull << 6) | 1ull);
}

NOINLINE static u64 code_alias(u64 va) {
    u64 pa = walk_code(va, 0);
    return (pa - RAM_LO) < (RAM_HI - RAM_LO) ? (pa + ALIAS_DELTA) : 0ull;
}

NOINLINE static void flush_dcache(u64 addr, u32 len) {
    for (u32 off = 0; off < len; off += 32u)
        __asm__ volatile("dc civac, %0" :: "r"(addr + off) : "memory");
    __asm__ volatile("dsb sy" ::: "memory");
}

NOINLINE static void flush_tlb_icache(void) {
    __asm__ volatile(
        "dsb ish\n"
        "tlbi vmalle1is\n"
        "dsb ish\n"
        "ic ialluis\n"
        "dsb ish\n"
        "isb\n"
        ::: "memory");
}

NOINLINE static void zero_flush(u64 addr, u32 len) {
    for (u32 i = 0; i < len; i += 4u) W32(addr + i, 0u);
    flush_dcache(addr, len);
}

/* ARMv8-A Break-Before-Make (BBM) remap of the 96 L3 PTEs for [0x401A0000, 0x40200000). */
NOINLINE static void remap_patch_ptes(u64 l3, u64 target_pa_base) {
    u64 attr = R64(l3 + (u64)PATCH_L3_IDX * 8u) & ~OA_MASK & ~(1ull << 52);
    for (u32 pass = 0; pass < 2u; pass++) {
        for (u32 i = 0; i < PATCH_PAGES; i++) {
            u64 pte_addr = l3 + (u64)(PATCH_L3_IDX + i) * 8u;
            u64 v = pass ? (attr | ((target_pa_base + ((u64)i << 12)) & OA_MASK)) : 0ull;
            __atomic_store_n((u64 *)(uintptr_t)pte_addr, v, __ATOMIC_RELEASE);
            __asm__ volatile("dc civac, %0" :: "r"(pte_addr) : "memory");
        }
        flush_tlb_icache();
    }
}

static u32 bl_insn(u64 at, u64 to) {
    return 0x94000000u | (u32)(((to - at) >> 2) & 0x3FFFFFFu);
}

NOINLINE static int updating(void) {
    return (R64(UPDATE_CLIENT) | R8(PINS_CLOSED)) != 0ull;
}

NOINLINE static void write_code_word(u64 va, u32 val) {
    u64 a = code_alias(va);
    if (!a) return;
    W32(a, val);
    __asm__ volatile("dc civac, %0\n dsb sy" :: "r"(a) : "memory");
}

NOINLINE static int arm_bl_hook(u64 va, u32 old_w, u64 new_to) {
    u64 alias = code_alias(va);
    u32 new_w = bl_insn(va, new_to);
    if (!alias || updating() || !x_cas32(alias, old_w, new_w)) return 0;
    __asm__ volatile("dc civac, %0\n dsb sy" :: "r"(alias) : "memory");
    flush_tlb_icache();
    return R32(va) == new_w;
}

/* Synchronously restore ALL K_CODE hooks (including RF_PIN deny hooks), HOOK_VA -> BL LOADER_BASE,
 * SHUTDOWN_HOOK_VA & WAKE_HOOK_VA -> stock, zero STATUS/GUARD/ANCHOR, and restore the 96 L3 PTEs
 * back to stock XIP NOR. Safe from BOTH Option A (WaitShutdownPhase) and Option B (early wake). */
void z63_cleanup_all(void) {
    if (!alias_l1_ok()) return;

    u64 l3 = 0, patch_base = 0;
    walk_code(PATCH_VA, &l3);
    if (l3) {
        if ((R64(l3 + (u64)PATCH_L3_IDX * 8u) & OA_MASK) != PATCH_VA) {
            patch_base = PATCH_VA;
        } else {
            volatile const u32 *sv = (volatile const u32 *)(uintptr_t)STATUS_VA;
            u32 pfn = sv[7];
            if (sv[0] == STATUS_MAGIC && (pfn - 1u) < ((RAM_HI - RAM_LO - PATCH_BYTES) >> 12))
                patch_base = RAM_LO + ALIAS_DELTA + ((u64)pfn << 12);
            l3 = 0;
        }
    }

    if (patch_base) {
        u64 hdr = patch_base + GATE_HEADER_OFF;
        if (R64(hdr) == GATE_MAGIC && R32(hdr + 16u) == 1u) {
            u64 tbl_off = (u64)R32(hdr + 32u) - PATCH_VA;
            u32 cnt = R32(hdr + 36u);
            if (tbl_off < GATE_HEADER_OFF && cnt <= 800u) {
                for (u64 e = patch_base + tbl_off; cnt-- && e + 40u <= hdr; e += 40u) {
                    if (R8(e) != 2u) continue; /* K_CODE == 2 */
                    u64 addr = R64(e + 16u);
                    if ((addr - TEXT_LO) < (TEXT_HI - TEXT_LO) && !(addr & 3u) && R32(addr) == R32(e + 32u))
                        write_code_word(addr, R32(e + 24u));
                }
            }
        }
    }

    static const u32 restore_hooks[6] = {
        (u32)HOOK_VA,          0x97F9B2BDu, /* bl LOADER_BASE (0x40194180) */
        (u32)SHUTDOWN_HOOK_VA, 0x9423DEABu, /* bl 0x416684F0 */
        (u32)WAKE_HOOK_VA,     0x941055D5u, /* bl 0x41186A54 */
    };
    for (u32 i = 0; i < 6u; i += 2u)
        write_code_word(restore_hooks[i], restore_hooks[i + 1u]);

    u64 sa = code_alias(STATUS_VA);
    if (sa) zero_flush(sa, 288u);

    if (l3) remap_patch_ptes(l3, PATCH_VA);
    else flush_tlb_icache();
}

NOINLINE static u32 crc32_update(u32 c, u64 at, u32 n) {
    while (n--) {
        c ^= R8(at++);
        for (u32 k = 0; k < 8u; k++)
            c = (c >> 1) ^ (0xEDB88320u & (0u - (c & 1u)));
    }
    return c;
}

static u32 crc32_hdr(const u8 *p) {
    return ~crc32_update(~0u, (u64)(uintptr_t)p, 60u);
}

static int is_zero(const u8 *p, u32 n) {
    while (n--) if (*p++) return 0;
    return 1;
}

NOINLINE static void status_set(u64 sa, u32 state, u32 detail, u32 exp_crc) {
    volatile u32 *p = (volatile u32 *)(uintptr_t)sa;
    p[0] = STATUS_MAGIC;
    p[1] = state;
    p[4] = detail;
    p[5] = exp_crc;
    flush_dcache(sa, 32u);
}

static u32 working(void) {
    static const u32 offs[6] = {
        0x048B6C04u, 0x03320CE0u, 0x03320DC8u, 0x03D7D09Cu, 0x03D43AC8u, 0x03D43ACCu
    };
    u32 w = 0u;
    for (u32 i = 0; i < 6u; i++) w |= R32(RAM(offs[i]));
    return w;
}

static int read_exact(int fd, u64 dst, u32 total) {
    while (total) {
        u32 want = total > 16384u ? 16384u : total, got = 0;
        if (stock_fs_read(fd, (void *)(uintptr_t)dst, want, &got) || !got || got > want)
            return 0;
        dst += got; total -= got;
    }
    return 1;
}

/* ---- Main loader step: returns 1 to tail-call GUARD, 0 to tail-call stock POLL ---- */
u32 z63_loader_step(void) {
    volatile const u32 *sv = (volatile const u32 *)(uintptr_t)STATUS_VA;
    u32 has_magic = (sv[0] == STATUS_MAGIC);
    if (has_magic && sv[1] == ST_LOADED) {
        if (R32(PATCH_VA)) return 0u;
        has_magic = 0u; /* stale ST_LOADED after wake/reset: clear & allow clean reload */
    }

    if (!alias_l1_ok()) return 0u;
    u64 sa = code_alias(STATUS_VA);
    if (!sa) return 0u;

    u64 det = DETECT;
    if (((R8(det) - 1u) | (R8(det + 17u) - CARD_PRESENT) | (R8(det + 24u) - 1u)) != 0u) {
        if (has_magic) zero_flush(sa, 32u);
        return 0u;
    }

    if ((has_magic && sv[1] != ST_IDLE) || updating() || working() || (R32(UPDATER_BUSY) & 0x400u))
        return 0u;
    if (!has_magic) zero_flush(sa, 32u);
    volatile u32 *sp = (volatile u32 *)(uintptr_t)sa;

    sp[0] = STATUS_MAGIC;
    sp[6] = sv[6] + 1u;
    u32 ns = sv[2] + 1u;
    sp[2] = (ns < SETTLE_POLLS) ? ns : 0u;
    flush_dcache(sa, 32u);
    if (ns < SETTLE_POLLS) return 0u;

    u32 err_st = 0u, err_d = 0u, err_c = 0u;
    int fd = stock_fs_open("B:\\Z63ARM.BIN", 0u, 0x20u);
    if (fd < 0) {
        u32 tries = sv[3] + 1u;
        sp[3] = tries;
        if (tries >= MAX_OPEN_TRIES) { err_st = ST_ERR_NO_ARM; err_d = tries; goto fail; }
        flush_dcache(sa, 32u);
        return 0u;
    }
    __attribute__((aligned(8))) u8 buf[72];
    u32 count = 0;
    int rc = stock_fs_read(fd, buf, 65u, &count);
    int cl = stock_fs_close(fd);
    if (((u32)rc | (u32)cl | (count ^ 64u)) ||
        *(const u64 *)buf != 0x01004D524133365Aull ||
        !(*(const u64 *)(buf + 16u) & 1ull) ||
        !is_zero(buf + 24u, 36u) ||
        crc32_hdr(buf) != *(const u32 *)(buf + 60u)) {
        err_st = ST_ERR_ARM_BAD; err_d = 1u; err_c = count; goto fail;
    }
    u64 arm_build_id = *(const u64 *)(buf + 8u);

    fd = stock_fs_open("B:\\Z63PATCH.BIN", 0u, 0x20u);
    if (fd < 0) { err_st = ST_ERR_NO_PATCH; goto fail; }
    count = 0;
    rc = stock_fs_read(fd, buf, 64u, &count);
    if (*(const u32 *)(buf + 0x08u) != FW_VERSION_C200) err_d = 2u;
    else if (*(const u64 *)(buf + 0x10u) != arm_build_id) err_d = 4u;
    if (((u32)rc | (count ^ 64u) |
         *(const u32 *)(buf + 0x0Cu) |
         (*(const u32 *)(buf + 0x18u) ^ GUARD_BYTES) |
         (*(const u32 *)(buf + 0x1Cu) ^ PATCH_BYTES)) != 0u ||
        *(const u64 *)buf != 0x010054415033365Aull ||
        !is_zero(buf + 0x24u, 24u) ||
        crc32_hdr(buf) != *(const u32 *)(buf + 0x3Cu)) {
        err_d = 1u;
    }
    if (err_d) { err_st = ST_ERR_HDR_BAD; err_c = count; goto fail_close; }
    u32 payload_crc32 = *(const u32 *)(buf + 0x20u);
    err_c = payload_crc32;

    /* Verify 96 stock XIP NOR L3 PTEs for [0x401A0000, 0x40200000) */
    u64 l3 = 0;
    walk_code(PATCH_VA, &l3);
    err_st = ST_ERR_MAP; err_d = 1u;
    if (!l3) goto fail_close;
    for (u32 i = 0; i < PATCH_PAGES; i++) {
        u64 d = R64(l3 + (u64)(PATCH_L3_IDX + i) * 8u);
        if ((d & (OA_MASK | LEAF_MASK | (1ull << 52) | 3ull)) !=
            ((PATCH_VA + ((u64)i << 12)) | CODE_LEAF | 3ull))
            goto fail_close;
    }

    /* Allocate 388 KiB from RTOS heap and align to 4 KiB */
    void *out = 0;
    u64 dram_buf = 0;
    if (!stock_heap_trylock(HEAP_LOCK)) {
        int arc = stock_heap_alloc(PATCH_ALLOC_BYTES, &out);
        int ast = stock_heap_unlock(HEAP_LOCK);
        if (!(arc | ast) && out) {
            u64 p = ((u64)(uintptr_t)out + 0xFFFull) & ~0xFFFull;
            if ((p - RAM_LO) <= (RAM_HI - RAM_LO - PATCH_BYTES)) dram_buf = p;
        }
    }
    if (!dram_buf) { err_d = 2u; goto fail_close; }

    /* Stream-read GUARD (112 B) to stack + PATCH (0x60000 B) to dram_buf before touching PTEs */
    u64 guard_alias = sa + (GUARD_VA - STATUS_VA);
    u32 gbuf[GUARD_BYTES / 4u];
    int ok = read_exact(fd, (u64)(uintptr_t)gbuf, GUARD_BYTES) &&
             read_exact(fd, dram_buf, PATCH_BYTES);
    cl = stock_fs_close(fd);
    if (!ok || cl) { err_st = ST_ERR_READ; err_d = 0u; goto fail_rollback; }
    for (u32 i = 0; i < GUARD_BYTES / 4u; i++) W32(guard_alias + i * 4u, gbuf[i]);

    /* Verify IEEE CRC-32 over GUARD + PATCH in RAM before touching any PTE */
    u32 got_crc = ~crc32_update(crc32_update(~0u, guard_alias, GUARD_BYTES), dram_buf, PATCH_BYTES);
    if (got_crc != payload_crc32) { err_st = ST_ERR_PAYLOAD_CRC; err_d = got_crc; goto fail_rollback; }

    /* Clean D-cache, record dram_buf PFN in sp[7], remap 96 L3 PTEs -> DRAM */
    flush_dcache(guard_alias, GUARD_BYTES);
    flush_dcache(dram_buf, PATCH_BYTES);
    sp[7] = (u32)((dram_buf - RAM_LO) >> 12);
    remap_patch_ptes(l3, dram_buf);

    /* Arm Option A (shutdown) + Option B (early-wake) BEFORE CAS-ing HOOK -> GUARD */
    if (!arm_bl_hook(SHUTDOWN_HOOK_VA, 0x9423DEABu, (u64)(uintptr_t)z63_shutdown_entry) ||
        !arm_bl_hook(WAKE_HOOK_VA,     0x941055D5u, (u64)(uintptr_t)z63_wake_entry) ||
        !arm_bl_hook(HOOK_VA,          0x97F9B2BDu, GUARD_VA)) {
        z63_cleanup_all();
        err_st = ST_ERR_HOOK; err_d = R32(HOOK_VA);
        goto fail_rollback;
    }

    status_set(sa, ST_LOADED, got_crc, payload_crc32);
    return 1u;

fail_rollback:
    zero_flush(guard_alias, GUARD_BYTES);
    zero_flush(dram_buf, PATCH_BYTES);
    flush_tlb_icache();
    goto fail;
fail_close:
    stock_fs_close(fd);
fail:
    status_set(sa, err_st, err_d, err_c);
    return 0u;
}

#pragma clang attribute pop
