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
#ifndef Z63_SETTINGS_BIND_H
#define Z63_SETTINGS_BIND_H
#include <stdint.h>
/* Size/rate binding of the open-gate choice. Pure functions,
 * registers only, no table: used by the gate units' record reader (settings_record.c) and by the
 * hand-written field readers of groups/prores.c and groups/log.c.
 *
 * Record: bits 8-23 payload (payload bit 12 = word bit 20 = open gate), bits 24-31 check.
 * The check term d = check ^ crc8(payload):
 *   d == 0                 plain record;
 *   d == term(i), bit 20   open gate chosen for N-RAW pair i, one of ten (size 6 or 4, 6K / 4K,
 *                          x rate 4..8, 59.94/50/30/25/24p):
 *                            i 0..5  rate 6..8, i = 3 * (size == 4) + rate - 6,
 *                                    terms 0x0F 0x33 0x3C 0x55 0x5A 0x66;
 *                            i 6..9  rate 4 or 5, i = 6 + 2 * (size == 4) + rate - 4,
 *                                    terms 0x69 0x96 0x99 0xA5;
 *   (C2.00) d == hevc(j)   H.265 3840x2560 3:2 (size 2, rate 6..8, j = rate - 6),
 *                          terms 0xAA 0xC3 0xCC (bit 20 = 1 for 8-bit ft==2, bit 20 = 0 for 10-bit ft==3);
 *   anything else          foreign.
 * All 13 terms have weight 4, are distinct, nonzero, at Hamming distance >= 4 from each other and
 * from 0, and no XOR of two of {0, terms} is a single bit or the CRC syndrome of a single payload
 * bit: so any one-bit error in bits 8-31 of any valid record is foreign. */
#define Z63_OG_BIND_TERMS_LO 0x9669665a553c330full   /* term(i) = byte i, i 0..7 */
#define Z63_OG_BIND_TERMS_HI 0xa599ull               /* term(8 + i) = byte i */
#define Z63_OG_BIND_NONE 10u

/* The pair index of (size, rate), 0..9, or Z63_OG_BIND_NONE when the pair is not in the format. */
static inline uint32_t z63_og_bind_index(uint32_t size,uint32_t rate) {
    if(size!=6u&&size!=4u)return Z63_OG_BIND_NONE;
    if(rate>=6u&&rate<=8u)return (size==4u?3u:0u)+rate-6u;
    return rate>=4u&&rate<=5u?6u+(size==4u?2u:0u)+rate-4u:Z63_OG_BIND_NONE;
}
/* The check term of pair i (0 for i >= 10). */
static inline uint32_t z63_og_bind_term(uint32_t i) {
    if(i<8u)return (uint32_t)(Z63_OG_BIND_TERMS_LO>>(8u*i))&255u;
    return i<10u?(uint32_t)(Z63_OG_BIND_TERMS_HI>>(8u*(i-8u)))&255u:0u;
}
/* The pair a nonzero term names, Z63_OG_BIND_NONE for none (branch-free zero-byte search over
 * both words; the lowest flagged byte is exact). */
static inline uint32_t z63_og_bind_find(uint32_t d) {
    d&=255u;
    if(!d)return Z63_OG_BIND_NONE;
    uint64_t x=Z63_OG_BIND_TERMS_LO^((uint64_t)d*0x0101010101010101ull);
    uint64_t t=(x-0x0101010101010101ull)&~x&0x8080808080808080ull;
    if(t)return (uint32_t)(__builtin_ctzll(t)>>3);
    uint64_t y=Z63_OG_BIND_TERMS_HI^((uint64_t)d*0x0101ull);
    uint64_t u=(y-0x0101ull)&~y&0x8080ull;
    return u?8u+(uint32_t)(__builtin_ctzll(u)>>3):Z63_OG_BIND_NONE;
}
#if defined(Z63_TARGET_C200) || defined(Z63_OG_HEVC)
/* Five orthogonal [8,4,4] Hamming-distance>=4 terms for H.265 3840x2560 3:2 (size 2, rate 4..8):
 * 60p=0xF0, 50p=0xFF, 30p=0xAA, 25p=0xC3, 24p=0xCC (j = rate - 4).
 * Bit 20 set = H.265 8-bit (ft==2); bit 20 clear = H.265 10-bit (ft==3). */
#define Z63_OG_HEVC_TERMS 0xccc3aafff0ull   /* term(j) = byte j, j 0..4 */
#define Z63_OG_HEVC_NONE 5u
#define Z63_OG_HEVC_TEN_TERM 0x100u   /* encoder argument only: term | this = write the 10-bit form */
static inline uint32_t z63_og_hevc_index(uint32_t size,uint32_t rate) {
    if(size==2u&&rate>=4u&&rate<=8u)return rate-4u;
    if(size==7u&&rate>=6u&&rate<=8u)return rate-4u;
    return Z63_OG_HEVC_NONE;
}
static inline uint32_t z63_og_hevc_term(uint32_t j) {
    return j<5u?(uint32_t)(Z63_OG_HEVC_TERMS>>(8u*j))&255u:0u;
}
static inline uint32_t z63_og_hevc_find(uint32_t d) {
    d&=255u;
    return d==0xf0u?0u:d==0xffu?1u:d==0xaau?2u:d==0xc3u?3u:d==0xccu?4u:Z63_OG_HEVC_NONE;
}
#endif
/* A check term the record format accepts for this payload. */
static inline uint32_t z63_og_term_ok(uint32_t payload,uint32_t d) {
    d&=255u;
#ifdef Z63_TARGET_C200
    if(d&&z63_og_hevc_find(d)<Z63_OG_HEVC_NONE)return 1u;   /* H.265 8-bit (bit20=1) or 10-bit (bit20=0) */
#elif defined(Z63_OG_HEVC)
    if(d&&((payload>>12)&1u)&&z63_og_hevc_find(d)<Z63_OG_HEVC_NONE)return 1u;
#endif
    return !d||(((payload>>12)&1u)&&z63_og_bind_find(d)<Z63_OG_BIND_NONE);
}
/* The payload marker (bits 13-15, m = payload & 0xe000). Without the stills opt-in switch: v2
 * 0xa000, v3 0xc000. With it (-DZ63_BL_OPTIN) two more: v2 with the stills black level opt-in
 * 0x8000 and v3 with it 0xe000, so every marker with bit 15 set is a record marker, bit 14 is the
 * version and the opt-in is bit 13 == bit 14. */
#ifdef Z63_BL_OPTIN
#define Z63_MARK_OK(m)    (((m)&0x8000u)!=0u)
#define Z63_MARK_V3(m)    (((m)&0x4000u)!=0u)
#define Z63_MARK_OPTIN(m) (((((m)>>13)^((m)>>14))&1u)==0u)
#else
#define Z63_MARK_OK(m)    ((m)==0xa000u||(m)==0xc000u)
#define Z63_MARK_V3(m)    ((m)==0xc000u)
#endif
#endif
