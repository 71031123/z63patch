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
/* G11, RAW pre-capture (design A2, table-free). Declared by z63patch/gate_groups/precapture.py;
 * one translation unit linked alone at the group's fixed range.
 *
 * In the pre-release burst modes (release mode word 6 or 3, C15/C30) stock saves JPEG only. For a
 * frame admitted here, stock itself adds a RAW member, reserves its file ID and writes the RAW
 * file from the frame's own HE strip E, which is kept alive until the job ends. The patch does no
 * card I/O, allocates nothing, never waits or locks, and calls only the stock functions whose
 * call words it replaces. It keeps no per-frame table: every record reads the frame's own stock
 * records to decide what to do.
 *
 * Frame objects (stock): R (= F, the frame/job record), M = [R+0x710], Q = M+0x26C, frame mode
 * M+0x294 (= Q+0x28; 3 in these modes: JPEG only, 0 and 1 add a RAW member), sequence M+0x120 (1..n per
 * burst), E = [R+0x6C0] (pool 63 HE strip: E+0x30 the block format 3, E+0x34 5, E+0x38 6064 x
 * 4040, E+0x40 the 512-aligned payload), Y = [R+0x620] (pool 0x3E, zeroed at allocation; Y+0x58
 * is the RAW member's 32-byte strip descriptor: +0x10 address, +0x18 u32 length; stock fills it
 * only for frame modes 0 and 1), the reserved file IDs at R+0x14 (group count; group i at
 * R+0x18+12i = {u32 n <= 2, u32 id[2]}; an ID whose low nibble is 2 is a RAW member: the entry
 * builder's kind 2, writer mode 1). For a primary-card stills frame both reservation paths of the
 * member call write the list into R (0x408B57B8 clears the count first; 0x408B4BC0 stores the
 * count through 0x408BD7B8 before the IDs). Y also holds the frame's JPEG streams. That stock encodes
 * them in these modes whatever the members is an emulator observation (quality RAW still gave
 * complete streams), not established on the camera; the fill checks each one. Descriptors {+0 u32 type 1, +4 u16 w, +6 u16 h, +8 address,
 * +0x10 u32 length} with the u32 capacity at -8: Y+0x38 main, Y+0xA0 1620 x 1080, Y+0xC0 640 x 424,
 * Y+0xE0 160 x 120. A RAW entry's previews are Y+0x100 (full size, entry[4]), Y+0x120 (entry[1])
 * and Y+0x140 (entry[2]), built by the same descriptor helpers as Y+0x38/0xA0/0xC0 and empty for a
 * mode-3 frame; entry[3] is Y+0xE0 for both members. Stock itself points Y+0x100 at the main JPEG
 * stream for RAW+JPEG Basic large (0x41051948).
 *
 * The mark: a frame is "marked" exactly when its frame mode is 3, it is a primary-card stills
 * frame (M+0 = 3, M+0x2498 = 0) and its ID list holds a RAW
 * member. Stock's member table adds a RAW member only for frame modes 0 and 1 (0 with a JPEG
 * member, 1 without), so for a mode-3 frame that list is produced only by the mark below (frame
 * mode 0 or 1 around the member call).
 *
 * Wrappers (every one takes the page first; with no page it is the stock call):
 *  mark      0x40F7F3E4 (A): tx_enter(PC_TX) in LIVE, admission, the frame mode 3 -> 0 (ordinary
 *            type RAW+JPEG) or 1 (RAW: no JPEG member, so no JPEG file) around the stock call (member
 *            table and file IDs), back to 3 after. The TX count stays held when the frame is now
 *            marked, else it is left at once. Any refusal: the stock call alone.
 *  keep      0x40E89878 (C): the TDEC free of E. For a marked frame whose R+0x6C0 still holds E,
 *            the free is skipped and E is handed to the re-store in the TDEC action's own stack
 *            word [sp+0] (stock zeroes it at 0x40E8971C and stores the time there at 0x40E89884).
 *  re-store  0x40E89884 (C): x0 = that stack word. Non-zero only after a skipped free: E goes back
 *            into R+0x6C0 (stock cleared it at 0x40E8987C), so the job teardown frees it; then the
 *            stock time read, which overwrites the word. R+0x6C0 already set: E is left (a
 *            strand, never a double free) and counted.
 *  fill      0x40E91DE0 (C, stage 4): the stock entry builder, then for the RAW entry of a marked
 *            frame (writer mode 1, entry[0] = Y+0x58, Y+0x58 still empty) Y+0x58 takes E's block,
 *            payload and length, so stock's prepare and writer read the strip from E. Then each
 *            empty preview takes the frame's own JPEG stream of the same size (Y+0x38 -> Y+0x100,
 *            Y+0xA0 -> Y+0x120, Y+0xC0 -> Y+0x140; type, size, address, length, capacity), when the
 *            entry points at those previews and the stream is complete (length 1..capacity). A
 *            second call for the same entry finds Y+0x58 filled and does nothing. The streams stay
 *            in Y until Y is freed, after the frame's files are written.
 *  release   0x40E84C1C (C, stages 3 and 4): the job teardown's free of R+0x6C0 (0x40E84B2C, x19 =
 *            R; once per job end, stock clears R+0x6C0 right after). For a marked frame the TX count
 *            is left; then the stock free. Y is not read here: for these frames stock may have
 *            freed it already (0x40E92D30 when M+0x131 is 0).
 * In-flight accounting: one TX count per marked frame, entered at the mark and left exactly once,
 * at the teardown (once per job: R+0x6C0 is cleared after it). A marked frame always reaches the
 * teardown free with R+0x6C0 non-zero (the keep skips the TDEC free for every marked frame and the
 * re-store puts E back).
 * The completion steps act whatever the phase while the page exists: abandoning a started frame
 * is the unsafe choice, finishing it touches only that frame. With nothing marked (latch off,
 * wrong mode, group not selected, not LIVE) every wrapper is the stock call and nothing else. */
#include <stdint.h>
#include "../gate_api.h"
#include "../setting_slots.h"
typedef uint32_t u32;typedef uint64_t u64;

#define G11 11u
#ifndef Z63_PC_STAGE
#error "Z63_PC_STAGE (2, 3 or 4) is set by the group declaration"
#endif
#ifndef Z63_PC_TX
#define Z63_PC_TX 2u
#endif
_Static_assert(Z63_PC_STAGE>=2&&Z63_PC_STAGE<=4,"stage");
_Static_assert(Z63_STATE_BYTES_G11>=0x20u,"state size");

/* Named parameters (not established on a camera; see z63patch/gate_groups/precapture.py) */
#define PC_RELEASE_MODE 0xa03d84fd4ull   /* u32: 6 = C15, 3 = C30 (the modes admitted; 5 is C60) */
#define PC_E_FORMAT     3u               /* E+0x30 */
#define PC_E_FORMAT2    5u               /* E+0x34 */
#define PC_E_DIMS       (4040u<<16|6064u)/* E+0x38 */
#define PC_HE_BYTES     9186816u         /* descriptor length (E's allocation is 9,308,160 B) */
#define PC_M_KIND       3u               /* M+0: the stills frame kind */
#define PC_MODE_JPEG    3u               /* M+0x294 in C15/C30 */
#define PC_MODE_RAWJPEG 0u               /* the mode the member call sees: RAW + JPEG members */
#define PC_MODE_RAWONLY 1u               /* the mode the member call sees: a RAW member only */
#define PC_TYPE_RAWJPEG 0u               /* ordinary image-quality type (key 0x06000502) */
#define PC_TYPE_RAW     1u
#define PC_ID_RAW       2u               /* low nibble of a RAW member's file ID (entry kind 2) */

#define F_IDS 0x14u
#define F_E 0x6c0u
#define F_Y 0x620u
#define F_M 0x710u
#define M_SEQ  0x120u
#define M_MODE 0x294u
#define M_Q    0x26cu
#define M_WRITE 0x2498u
#define E_BLK 0x30u
#define E_PAY 0x40u
#define Y_DESC 0x58u
#define Y_JPEG 0x38u         /* main JPEG stream descriptor */
#define Y_JFHD 0xa0u         /* 1620 x 1080 */
#define Y_JVGA 0xc0u         /* 640 x 424 */
#define Y_PFULL 0x100u       /* RAW entry previews: entry[4], entry[1], entry[2] */
#define Y_PFHD 0x120u
#define Y_PVGA 0x140u
#define PV_TYPE 1u           /* descriptor +0: JPEG stream */
#define ENTRY_WMODE 0x2b8u

/* State at page + Z63_STATE_G11 (single words; no per-frame storage) */
#define S_LATCH 0x0u        /* bit 31 valid, bit 0 RAW (ordinary type 0 when latched) */
#define S_LAST  0x4u        /* sequence of the last admitted-or-checked frame */
#define S_FAULT 0x8u        /* PCF_* bits */
#define S_MARKS 0xcu        /* frames marked */
#define S_FILLS 0x10u       /* RAW descriptors filled */
#define S_ENDS  0x14u       /* marked frames that reached the teardown */
#define S_PVS   0x18u       /* preview descriptors filled */
#define LATCH_VALID 0x80000000u
#define LATCH_RAW   1u      /* mark this burst */
#define LATCH_ONLY  2u      /* ... with a RAW member only */
#define PCF_MODE     1u     /* the frame mode was not 0 after the member call (left as found) */
#define PCF_OCCUPIED 2u     /* re-store found R+0x6C0 set: the kept E is left (strand) */
#define PCF_NOPV     4u     /* stage 4: a filled RAW entry did not point at Y's previews */
#define PCF_REFUSED  8u     /* a marked frame's RAW entry failed a fill check */
#define PCF_NORAW    16u    /* the member call ran in mode 0 but the frame got no RAW member */

u64 stock_free_e(u64,u64,u64,u64,u64,u64,u64,u64);    /* 0x41045C14 pool free (b 0x4103EB20) */
u64 stock_now(u64,u64,u64,u64,u64,u64,u64,u64);       /* 0x40C7A5F0 counter read into [x0] */
#if Z63_PC_STAGE>=3
u64 stock_id_step(u64,u64,u64,u64,u64,u64,u64,u64);   /* 0x40F703D4 member table and file IDs */
#endif
#if Z63_PC_STAGE>=4
u64 stock_entry(u64,u64,u64,u64,u64,u64,u64,u64);     /* 0x40E91E44 primary entry builder */
#endif

__attribute__((unused)) static inline void w32(u64 a,u32 v){*(volatile u32 *)(uintptr_t)a=v;}
__attribute__((unused)) static inline void w64(u64 a,u64 v){*(volatile u64 *)(uintptr_t)a=v;}
__attribute__((unused)) static inline u64 base(u64 p){return p+Z63_STATE_G11;}
__attribute__((unused)) static inline void pc_fault(u64 p,u32 bits){z63g_or64((volatile u32 *)(uintptr_t)(base(p)+S_FAULT),bits);}
__attribute__((unused)) static inline void pc_count(u64 p,u32 off){w32(base(p)+off,z63g_ld32(base(p)+off)+1u);}
__attribute__((unused)) static inline u32 ram(u64 a){return a>=Z63_RAM_LO&&a<0xa40000000ull&&!(a&7u);}
/* Stages 3 and 4 also accept the two windows stock's own tables give for the frame data:
 *  - BUFFER_EXT [0x840000000, 0x900000000): row 23 of the stored region table (0xA02BD7010, 29 x 40 B:
 *    start 0x840000000, length 0xC0000000, flags 0), where the HE payload E+0x40 lives;
 *  - its alias [0xC40000000, 0xD00000000): BUFFER_EXT moved by 0x400000000, the offset of the stock
 *    address converters 0x41188954 (to the alias) and 0x411889C8 (back), and the segment
 *    [0xC40000000, 0xE00000000) of the boundary table 0xA04CF3098 that 0x41188630 builds; the frame's
 *    metadata block M lives there.
 * An object is accepted only when it lies wholly inside one window. The writer's entry and Y are
 * held to the M windows. */
#define PC_EXT_LO   0x840000000ull
#define PC_EXT_HI   0x900000000ull
#define PC_ALIAS    0x400000000ull
__attribute__((unused)) static inline u32 pc_in(u64 a,u64 n,u64 lo,u64 hi){return a>=lo&&a<hi&&n<=hi-a;}
__attribute__((unused)) static inline u32 pc_win(u64 a,u64 n) {
    if(a&7u)return 0;
    return pc_in(a,n,Z63_RAM_LO,0xa40000000ull)||pc_in(a,n,PC_EXT_LO+PC_ALIAS,PC_EXT_HI+PC_ALIAS);
}
__attribute__((unused)) static inline u32 pc_m_ok(u64 m){return pc_win(m,0x2500u);}
__attribute__((unused)) static inline u32 pc_ent_ok(u64 a){return pc_win(a,0x2c0u);}
__attribute__((unused)) static inline u32 pc_y_ok(u64 a){return pc_win(a,Y_DESC+0x20u);}
__attribute__((unused)) static inline u32 pc_pay_ok(u64 a) {
    if(a&0x1ffu)return 0;
    return pc_in(a,PC_HE_BYTES,Z63_RAM_LO,0xa40000000ull)||pc_in(a,PC_HE_BYTES,PC_EXT_LO,PC_EXT_HI);
}

/* asm entries: the TDEC sites hold R in x23 (the action's frame pointer, callee-saved); the keep
 * also passes the caller's sp (the TDEC action's frame) in x2. The free and the time read use only
 * x0, so their other argument registers are dead at both sites. */
__asm__(
".text\n"
".p2align 2\n"
".global z63_g11_keep\n"
".type z63_g11_keep,%function\n"
"z63_g11_keep:\n"
"  mov x1,x23\n"
#if Z63_PC_STAGE>=3
"  mov x2,sp\n"
#endif
"  b z63_g11_keep_c\n"
".size z63_g11_keep,.-z63_g11_keep\n"
".p2align 2\n"
".global z63_g11_restore\n"
".type z63_g11_restore,%function\n"
"z63_g11_restore:\n"
"  mov x1,x23\n"
"  b z63_g11_restore_c\n"
".size z63_g11_restore,.-z63_g11_restore\n"
#if Z63_PC_STAGE>=3
/* teardown 0x40E84B2C holds R in x19 */
".p2align 2\n"
".global z63_g11_release\n"
".type z63_g11_release,%function\n"
"z63_g11_release:\n"
"  mov x1,x19\n"
"  b z63_g11_release_c\n"
".size z63_g11_release,.-z63_g11_release\n"
#endif
);

#if Z63_PC_STAGE>=3
/* The frame's reserved file IDs hold a RAW member. */
__attribute__((noinline)) static u32 pc_has_raw(u64 r) {
    u32 n=z63g_ld32(r+F_IDS);
    if(n==0u||n>4u)return 0;
    for(u32 i=0;i<n;i++) {
        u64 g=r+F_IDS+4u+12u*i;
        u32 c=z63g_ld32(g);
        if(c>2u)return 0;
        for(u32 k=0;k<c;k++)if((z63g_ld32(g+4u+4u*k)&0xfu)==PC_ID_RAW)return 1;
    }
    return 0;
}
/* The mark identity, from the frame's own stock records only: M when R is marked, else 0. */
__attribute__((noinline)) static u64 pc_marked(u64 r) {
    if(!ram(r))return 0;
    u64 m=z63g_ld64(r+F_M);
    if(!pc_m_ok(m))return 0;
    if(z63g_ld32(m)!=PC_M_KIND||z63g_ld32(m+M_MODE)!=PC_MODE_JPEG||z63g_ld32(m+M_WRITE)!=0u)return 0;
    return pc_has_raw(r)?m:0;
}
#endif

u64 z63_g11_keep_c(u64 e,u64 r,u64 x2,u64 x3,u64 x4,u64 x5,u64 x6,u64 x7) {
    u64 p=z63g_page();
#if Z63_PC_STAGE>=3
    if(p&&e&&pc_marked(r)&&z63g_ld64(r+F_E)==e) {
        w64(x2,e);              /* the TDEC action's [sp+0], read back by the re-store */
        z63g_dmb();
        return 0;
    }
#else
    (void)p;
#endif
    return stock_free_e(e,r,x2,x3,x4,x5,x6,x7);
}

u64 z63_g11_restore_c(u64 out,u64 r,u64 x2,u64 x3,u64 x4,u64 x5,u64 x6,u64 x7) {
    u64 p=z63g_page();
#if Z63_PC_STAGE>=3
    u64 e=z63g_ld64(out);      /* 0 in stock (zeroed at 0x40E8971C); E after a skipped free */
    if(e) {
        if(z63g_ld64(r+F_E)==0) {w64(r+F_E,e);z63g_dmb();}
        else if(p)pc_fault(p,PCF_OCCUPIED);
    }
#else
    (void)p;
#endif
    return stock_now(out,r,x2,x3,x4,x5,x6,x7);
}

#if Z63_PC_STAGE>=3
/* The frame checks at the member call (x0 = the caller's request: +0x18 M,
 * +0x20 Q, +0x30 the sequence; x1 = F+0x14, x2 = F+0x38). F when admitted, else 0. */
__attribute__((noinline)) static u64 pc_frame(u64 req,u64 x1,u64 x2) {
    u32 mode=z63g_ld32(PC_RELEASE_MODE);
    if(mode!=3u&&mode!=6u)return 0;
    u64 m=z63g_ld64(req+0x18),f=x1-F_IDS;
    if(!pc_m_ok(m)||!ram(f)||z63g_ld64(req+0x20)!=m+M_Q||x2!=f+0x38u||z63g_ld64(f+F_M)!=m)return 0;
    if(z63g_ld32(m)!=PC_M_KIND||z63g_ld32(m+M_MODE)!=PC_MODE_JPEG||z63g_ld32(m+M_WRITE)!=0)return 0;
    u64 e=z63g_ld64(f+F_E);
    if(!ram(e)||z63g_ld32(e+E_BLK)!=PC_E_FORMAT||z63g_ld32(e+E_BLK+4)!=PC_E_FORMAT2||z63g_ld32(e+E_BLK+8)!=PC_E_DIMS)return 0;
    if(!pc_pay_ok(z63g_ld64(e+E_PAY)))return 0;
    return f;
}
/* The burst latch: the ordinary image-quality type, read once per burst (a sequence not above
 * the last one starts a burst). RAW+JPEG marks; RAW marks in stage 4 only (a RAW-only frame has no
 * JPEG file, so it needs the fill); anything else stays stock. */
__attribute__((noinline)) static u32 pc_latch(u64 p,u32 seq) {
    u64 b=base(p);
    u32 l=z63g_ld32(b+S_LATCH);
    if(!(l&LATCH_VALID)||seq<=z63g_ld32(b+S_LAST)) {
        u32 t=z63g_ld32(Z63_SLOT_KEY_0502);
        l=LATCH_VALID|(t==PC_TYPE_RAWJPEG?LATCH_RAW:0u);
#if Z63_PC_STAGE>=4
        if(t==PC_TYPE_RAW)l|=LATCH_RAW|LATCH_ONLY;     /* only where the NEF gets its strip and previews */
#endif
        w32(b+S_LATCH,l);
    }
    w32(b+S_LAST,seq);
    return l;
}
__attribute__((noinline)) static u64 pc_admit(u64 p,u64 req,u64 x1,u64 x2,u32 *mode) {
    u64 f=pc_frame(req,x1,x2);
    if(!f)return 0;
    u32 seq=z63g_ld32(req+0x30);
    if(seq!=z63g_ld32(z63g_ld64(req+0x18)+M_SEQ))return 0;
    u32 l=pc_latch(p,seq);
    if(!(l&LATCH_RAW))return 0;
    *mode=(l&LATCH_ONLY)?PC_MODE_RAWONLY:PC_MODE_RAWJPEG;
    return f;
}

u64 z63_g11_mark(u64 req,u64 x1,u64 x2,u64 x3,u64 x4,u64 x5,u64 x6,u64 x7) {
    u64 p=z63g_page();
    if(p&&z63g_tx_enter(p,Z63_PC_TX,G11)) {
        u32 mode=PC_MODE_RAWJPEG;
        u64 f=pc_admit(p,req,x1,x2,&mode);
        if(f) {
            u64 q=z63g_ld64(req+0x20);
            w32(q+0x28,mode);
            u64 r=stock_id_step(req,x1,x2,x3,x4,x5,x6,x7);
            if(!z63g_cas32(q+0x28,mode,PC_MODE_JPEG))pc_fault(p,PCF_MODE);
            if(pc_marked(f)) {pc_count(p,S_MARKS);return r;}     /* the TX count now belongs to the frame */
            pc_fault(p,PCF_NORAW);
            z63g_tx_leave(p,Z63_PC_TX);
            return r;
        }
        z63g_tx_leave(p,Z63_PC_TX);
    }
    return stock_id_step(req,x1,x2,x3,x4,x5,x6,x7);
}

/* release: the teardown's free of R+0x6C0 = e. */
u64 z63_g11_release_c(u64 e,u64 r,u64 x2,u64 x3,u64 x4,u64 x5,u64 x6,u64 x7) {
    u64 p=z63g_page();
    if(p&&e&&pc_marked(r)) {
        pc_count(p,S_ENDS);
        z63g_tx_leave(p,Z63_PC_TX);
        z63g_dmb();
    }
    return stock_free_e(e,r,x2,x3,x4,x5,x6,x7);
}
#endif

#if Z63_PC_STAGE>=4
/* A JPEG stream's buffer: 512-aligned, wholly inside RAM, BUFFER_EXT or its alias. */
__attribute__((unused)) static inline u32 pc_buf_ok(u64 a,u64 n) {
    if(a&0x1ffu)return 0;
    return pc_in(a,n,Z63_RAM_LO,0xa40000000ull)||pc_in(a,n,PC_EXT_LO,PC_EXT_HI)||
           pc_in(a,n,PC_EXT_LO+PC_ALIAS,PC_EXT_HI+PC_ALIAS);
}
/* One preview: the empty descriptor at y+d (and its capacity word) takes the complete JPEG stream
 * at y+s. 1 when filled. */
__attribute__((noinline)) static u32 pc_pv(u64 y,u32 s,u32 d) {
    u64 ys=y+s,yd=y+d;
    if(z63g_ld64(yd-8)|z63g_ld64(yd)|z63g_ld64(yd+8)|z63g_ld64(yd+0x10))return 0;
    u32 wh=z63g_ld32(ys+4),len=z63g_ld32(ys+0x10),cap=z63g_ld32(ys-8);
    u64 a=z63g_ld64(ys+8);
    if(z63g_ld32(ys)!=PV_TYPE||!(wh&0xffffu)||!(wh>>16)||!len||len>cap||!pc_buf_ok(a,cap))return 0;
    w64(yd,z63g_ld64(ys));
    w32(yd-8,cap);
    w32(yd+0x10,len);
    z63g_dmb();
    w64(yd+8,a);
    return 1;
}
/* The RAW entry of a marked frame: Y+0x58 = E's descriptor, then the previews. */
__attribute__((noinline)) static void pc_fill(u64 p,u64 r,u64 y,u64 entry) {
    if(z63g_ld32(entry+ENTRY_WMODE)!=1u||z63g_ld64(entry)!=y+Y_DESC)return;   /* not the RAW entry */
    if(!pc_y_ok(y)||z63g_ld64(r+F_Y)!=y||!pc_marked(r))return;
    u64 d=y+Y_DESC;
    if(z63g_ld64(d)|z63g_ld64(d+8)|z63g_ld64(d+0x10)|z63g_ld64(d+0x18))return;  /* filled already, or not stock's empty one */
    u64 e=z63g_ld64(r+F_E);
    if(!ram(e)||z63g_ld32(e+E_BLK)!=PC_E_FORMAT||z63g_ld32(e+E_BLK+4)!=PC_E_FORMAT2||z63g_ld32(e+E_BLK+8)!=PC_E_DIMS||
       !pc_pay_ok(z63g_ld64(e+E_PAY))) {pc_fault(p,PCF_REFUSED);return;}
    w64(d,z63g_ld64(e+E_BLK));
    w64(d+8,z63g_ld64(e+E_BLK+8));
    w64(d+0x18,PC_HE_BYTES);
    z63g_dmb();
    w64(d+0x10,z63g_ld64(e+E_PAY));
    z63g_dmb();
    pc_count(p,S_FILLS);
    if(!pc_win(y,Y_PVGA+0x18u)||z63g_ld64(entry+0x20)!=y+Y_PFULL||z63g_ld64(entry+8)!=y+Y_PFHD||
       z63g_ld64(entry+0x10)!=y+Y_PVGA) {pc_fault(p,PCF_NOPV);return;}
    u32 n=pc_pv(y,Y_JPEG,Y_PFULL)+pc_pv(y,Y_JFHD,Y_PFHD)+pc_pv(y,Y_JVGA,Y_PVGA);
    z63g_dmb();
    w32(base(p)+S_PVS,z63g_ld32(base(p)+S_PVS)+n);
}

u64 z63_g11_redirect(u64 kind,u64 r,u64 y,u64 x3,u64 x4,u64 entry,u64 x6,u64 x7) {
    u64 p=z63g_page();
    u64 ret=stock_entry(kind,r,y,x3,x4,entry,x6,x7);
    if(p&&ram(r)&&pc_ent_ok(entry))pc_fill(p,r,y,entry);
    return ret;
}
#endif

/* ---- H.265 3:2 playback: the surface size and the resource case (C2.00's g10_pb_dims and
 * g10_pb_rescase) ----
 * Logically G10's, installed from here because G10's 64 KiB code slot cannot hold them. They use
 * the gate API only: z63g_page() first on every path (the wrapper rule), z63g_phase(p, 10) for
 * G10's phase, z63g_peer_state(p, Z63_STATE_G10) for the latch byte G10 writes. Nothing moved.
 *
 * A 3840 x 2560 clip this patch recorded is played back against a stock 3840 x 2160 preparation:
 *   0x40CF942C (C2.00's 0x40CF941C) prepares the playback surface -- its height word is rewritten
 *      from 2160 to 2560 at 0xA032E847E (pair 0xA032E847C/E). The whole structure sits 0x4000 above
 *      C2.00's 0xA032E4444, which C2.01's own dims writer proves address for address.
 *   0x40D04D88 (C2.00's 0x40D04D78) maps (w, h) to a resource case; its stock body answers only 8K
 *      (7680 x 4320 -> 1) and hands the width back otherwise, so a 3:2 surface fell through to the
 *      1080p default. Answer case 2.
 * The four BL words that reach them are byte-identical to C2.00's (0x94000435 / 0x94000018 /
 * 0x94002877 / 0x940023EC): sites and targets both moved 0x10, which is how they were identified. */
#define G11_OG_LATCH    0x38u          /* G10 state +0x38: the 64-bit play latch (kind << 40) */
#define G11_OG_CURRENT  0xa04881950ull /* current record: media id at +0, loaded byte at +0x14 */
#define G11_OG_DIMS_W   0xa032e847cull /* the pair: width, then height at +2 */
#define G11_OG_DIMS_H   0xa032e847eull
#define G11_OG_PAIR_4K  0x08700f00u    /* 3840 | 2160 << 16, what stock prepares */
#define G11_OG_TEN      10u            /* the group whose phase and latch these follow */

u64 stock_g11_pb_dims(u64,u64,u64,u64,u64,u64,u64,u64);    /* 0x40CF942C playback dims writer */
u64 stock_g11_pb_rescase(u64,u64,u64,u64,u64,u64,u64,u64); /* 0x40D04D88 playback (w,h) -> res_case */

/* C2.00's og_pb_is_h265_og, the same test: the latch must be valid (bit 32), carry an H.265 3:2
 * kind, still name the record being played (its media id, G10 state +0x38 low half, equals the
 * media id of the current record) and that record must be loaded (+0x14). Without the id test a
 * stale latch from the file viewed before would rewrite the surface of whatever plays next. */
static u32 g11_og_playing(u64 p) {
    u64 l=*(volatile const uint64_t *)(uintptr_t)(z63g_peer_state(p,Z63_STATE_G10)+G11_OG_LATCH);
    u32 k=(u32)((l>>40)&0xffu);
    if(!((l>>32)&1u)||k!=2u)return 0;
    if((u32)l!=z63g_ld32(G11_OG_CURRENT))return 0;
    return *(volatile const uint8_t *)(uintptr_t)(G11_OG_CURRENT+0x14u)?k:0u;
}

u64 z63_g11_pb_dims(u64 a0,u64 a1,u64 a2,u64 a3,u64 a4,u64 a5,u64 a6,u64 a7) {
    u64 p=z63g_page();
    u64 r=stock_g11_pb_dims(a0,a1,a2,a3,a4,a5,a6,a7);
    if(p&&z63g_phase(p,G11_OG_TEN)&&g11_og_playing(p)&&z63g_ld32(G11_OG_DIMS_W)==G11_OG_PAIR_4K)
        *(volatile uint16_t *)(uintptr_t)G11_OG_DIMS_H=2560u;
    return r;
}
u64 z63_g11_pb_rescase(u64 a0,u64 a1,u64 a2,u64 a3,u64 a4,u64 a5,u64 a6,u64 a7) {
    u64 p=z63g_page();
    if(p&&z63g_phase(p,G11_OG_TEN)&&(u32)a0==3840u&&(u32)a1==2560u)return 2u;
    return stock_g11_pb_rescase(a0,a1,a2,a3,a4,a5,a6,a7);
}
