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
/* The patch settings record as every arm-time gate unit reads and writes it: the
 * shared v2/v3 reader of native/feature_settings.c (Z63_SETTINGS_SHARED_V3; same
 * markers, field layout and CRC-8) plus size/rate binding of the open-gate bit (settings_bind.h),
 * optional ProRes RAW Normal (-DZ63_PRRAW), and optional stills black level opt-in (-DZ63_BL_OPTIN). */
#include <stdint.h>
#include "../feature_settings.h"
#include "../nv_quality.h"
#include "settings_bind.h"
#ifndef Z63_SETTINGS_SHARED_V3
#define Z63_SETTINGS_SHARED_V3
#endif
#ifndef Z63_OG_CUR_SIZE
#ifdef Z63_TARGET_C200
#define Z63_OG_CUR_FT()         z63g_ld32(0xa03f0aee0ull)
#define Z63_OG_CUR_SIZE()       z63g_ld32(0xa03f0b110ull)   /* key 0x05000F4E, N-RAW frame size */
#define Z63_OG_CUR_RATE()       z63g_ld32(0xa03f0b118ull)   /* key 0x05000F50, N-RAW frame rate */
#define Z63_OG_HEVC_SIZE_OF(ten) z63g_ld32((ten)?0xa03f0afccull:0xa03f0afc4ull)
#define Z63_OG_HEVC_RATE_OF(ten) z63g_ld32((ten)?0xa03f0afd0ull:0xa03f0afc8ull)
#else
#define Z63_OG_CUR_SIZE() z63g_ld32(0xa03f0f110ull)   /* key 0x05000F4E, N-RAW frame size (slot proven by replay) */
#define Z63_OG_CUR_RATE() z63g_ld32(0xa03f0f118ull)   /* key 0x05000F50, N-RAW frame rate */
#endif
#endif

int z63_settings_encode_bound(uint32_t original, const struct z63_feature_settings *s,
                              uint32_t size, uint32_t rate, uint32_t *out);

static uint32_t settings_crc(uint32_t payload) {
    uint32_t crc=0;
    for(uint32_t i=0;i<2;i++) {
        crc^=(payload>>(i*8))&255u;
        for(uint32_t b=0;b<8;b++) crc=((crc<<1)^((crc&128u)?7u:0u))&255u;
    }
    return crc;
}
/* The check term of a record: check ^ crc8(payload); 0 for a plain record. */
static inline uint32_t settings_term(uint32_t word) {
    return ((word>>24)^settings_crc((word>>8)&65535u))&255u;
}

#ifdef Z63_PRRAW
/* ProRes RAW Normal (-DZ63_PRRAW): carried in the unused (H, L) code points (H 5..7 or L 3).
 * (payload) -> h265 | log << 4 | RAW Normal << 6; 0x100 for a code no reader accepts. */
static inline uint32_t prraw_unpack(uint32_t payload) {
    uint32_t h=(payload>>2)&7u,l=(payload>>8)&3u;
    if(h<5u) return l<3u?h|l<<4:h|1u<<6;
    uint32_t k=(h-5u)*4u+l;
    return k<10u?k%5u|(1u+k/5u)<<4|1u<<6:0x100u;
}
static inline uint32_t prraw_of(uint32_t word) {
    uint32_t m=(word>>8)&0xe000u;
    return Z63_MARK_OK(m)?(prraw_unpack((word>>8)&65535u)>>6)&1u:0u;
}
#define PRRAW_KEEP 0xffu
static inline uint32_t prraw_pack(uint32_t h265,uint32_t log,uint32_t raw) {
    if(!raw) return h265<<2|log<<8;
    if(!log) return h265<<2|3u<<8;
    uint32_t k=5u*(log-1u)+h265;
    return (5u+k/4u)<<2|(k%4u)<<8;
}
#endif

int z63_settings_valid(const struct z63_feature_settings *s) {
    return s && s->prores<4 && s->h265<5 && s->desqueeze<8 &&
        s->log_colour<3 && s->nraw<4 && s->open_gate<2;
}

int z63_settings_decode(uint32_t word, struct z63_feature_settings *out) {
    if(!out) return Z63_RECORD_FOREIGN;
    *out=(struct z63_feature_settings){0,0,0,0,0,0};
    if(!(word>>8)) return Z63_RECORD_EMPTY;
    uint32_t q=0;
    if(z63_nv_decode(word,&q)) {out->prores=q;return Z63_RECORD_LEGACY;}
    uint32_t payload=(word>>8)&65535u,d=settings_term(word);
    if(!Z63_MARK_OK(payload&0xe000u) || !z63_og_term_ok(payload,d))
        return Z63_RECORD_FOREIGN;
#ifdef Z63_PRRAW
    uint32_t hl=prraw_unpack(payload);
    if(hl>>8) return Z63_RECORD_FOREIGN;
    struct z63_feature_settings s={payload&3u,hl&7u,
        (payload>>5)&7u,(hl>>4)&3u,(payload>>10)&3u,0u};
#else
    struct z63_feature_settings s={payload&3u,(payload>>2)&7u,
        (payload>>5)&7u,(payload>>8)&3u,(payload>>10)&3u,0u};
#endif
    if(!z63_settings_valid(&s)) return Z63_RECORD_FOREIGN;
    if(d) {
#ifdef Z63_TARGET_C200
        uint32_t ft=Z63_OG_CUR_FT();
        if(z63_og_hevc_find(d)<Z63_OG_HEVC_NONE) {
            uint32_t b20=(payload>>12)&1u;
            if(ft==3u) {
                uint32_t hs=Z63_OG_HEVC_SIZE_OF(1u),hr=Z63_OG_HEVC_RATE_OF(1u);
                if((!b20&&hs==2u)||(b20&&hs==7u&&hr>=6u&&hr<=8u))
                    s.open_gate=d==z63_og_hevc_term(z63_og_hevc_index(hs,hr));
            } else if(ft==2u&&b20) {
                uint32_t hs=Z63_OG_HEVC_SIZE_OF(0u),hr=Z63_OG_HEVC_RATE_OF(0u);
                if(hs==2u) s.open_gate=d==z63_og_hevc_term(z63_og_hevc_index(hs,hr));
            }
        } else if(ft==6u) {
            uint32_t size=Z63_OG_CUR_SIZE(),rate=Z63_OG_CUR_RATE();
            s.open_gate=d==z63_og_bind_term(z63_og_bind_index(size,rate));
        }
#else
        uint32_t size=Z63_OG_CUR_SIZE(),rate=Z63_OG_CUR_RATE();
        s.open_gate=d==z63_og_bind_term(z63_og_bind_index(size,rate));
#endif
    }
    *out=s;
    return Z63_MARK_V3(payload&0xe000u)?Z63_RECORD_V3:Z63_RECORD_V2;
}

#ifdef Z63_PRRAW
__attribute__((unused)) static uint32_t z63_settings_prraw(uint32_t word) {
    struct z63_feature_settings v;
    if(z63_settings_decode(word,&v)<Z63_RECORD_V2) return 0;
    return prraw_of(word);
}
#endif

#ifdef Z63_BL_OPTIN
__attribute__((unused)) static uint32_t z63_settings_optin(uint32_t word) {
    struct z63_feature_settings v;
    if(z63_settings_decode(word,&v)<Z63_RECORD_V2) return 0;
    return Z63_MARK_OPTIN((word>>8)&0xe000u);
}
#endif

#ifdef Z63_BL_OPTIN
#define SETTINGS_MARK(o) (Z63_MARK_OK(((o)>>8)&0xe000u)?((o)>>8)&0xe000u:0xa000u)
#else
#define SETTINGS_MARK(o) ((((o)>>8)&0xe000u)==0xc000u?0xc000u:0xa000u)
#endif

/* term: the check term written when s->open_gate is set; ignored otherwise.
 * On C2.00, term | Z63_OG_HEVC_TEN_TERM encodes H.265 10-bit 3:2 (bit 20 clear). */
#ifdef Z63_PRRAW
static int settings_encode_term(uint32_t original, const struct z63_feature_settings *s,
                                uint32_t term, uint32_t raw, uint32_t *out) {
#else
static int settings_encode_term(uint32_t original, const struct z63_feature_settings *s,
                                uint32_t term, uint32_t *out) {
#endif
    struct z63_feature_settings previous;
    if(!out || !z63_settings_valid(s) || (original&255u)>1 ||
       z63_settings_decode(original,&previous)==Z63_RECORD_FOREIGN) return 0;
#ifdef Z63_TARGET_C200
    uint32_t ten=term>>8;
    term&=255u;
    if(ten>1u||(s->open_gate&&ten&&z63_og_hevc_find(term)>=Z63_OG_HEVC_NONE)) return 0;
    if(s->open_gate && z63_og_bind_find(term)>=Z63_OG_BIND_NONE && z63_og_hevc_find(term)>=Z63_OG_HEVC_NONE) return 0;
#else
    if(s->open_gate && z63_og_bind_find(term)>=Z63_OG_BIND_NONE) return 0;
#endif
#ifdef Z63_PRRAW
    if(raw==PRRAW_KEEP) raw=prraw_of(original);
    if(raw>1u) return 0;
    uint32_t payload=SETTINGS_MARK(original)|s->prores|prraw_pack(s->h265,s->log_colour,raw)|
#ifdef Z63_TARGET_C200
        (s->desqueeze<<5)|(s->nraw<<10)|((s->open_gate&&!ten)<<12);
#else
        (s->desqueeze<<5)|(s->nraw<<10)|(s->open_gate<<12);
#endif
#else
    uint32_t payload=SETTINGS_MARK(original)|s->prores|(s->h265<<2)|(s->desqueeze<<5)|
#ifdef Z63_TARGET_C200
        (s->log_colour<<8)|(s->nraw<<10)|((s->open_gate&&!ten)<<12);
#else
        (s->log_colour<<8)|(s->nraw<<10)|(s->open_gate<<12);
#endif
#endif
    *out=(original&255u)|(payload<<8)|((settings_crc(payload)^(s->open_gate?term:0u))<<24);
    return 1;
}

int z63_settings_encode(uint32_t original, const struct z63_feature_settings *s,
                        uint32_t *out) {
    uint32_t m=(original>>8)&0xe000u;
    uint32_t t=Z63_MARK_OK(m)?settings_term(original):0u;
#ifdef Z63_TARGET_C200
    if(z63_og_hevc_find(t)<Z63_OG_HEVC_NONE&&!((original>>20)&1u))t|=Z63_OG_HEVC_TEN_TERM;
#endif
#ifdef Z63_PRRAW
    return settings_encode_term(original,s,t,PRRAW_KEEP,out);
#else
    return settings_encode_term(original,s,t,out);
#endif
}

#ifdef Z63_PRRAW
__attribute__((unused)) static int z63_settings_encode_prraw(uint32_t original, const struct z63_feature_settings *s,
                                                            uint32_t raw, uint32_t *out) {
    uint32_t m=(original>>8)&0xe000u;
    uint32_t t=Z63_MARK_OK(m)?settings_term(original):0u;
#ifdef Z63_TARGET_C200
    if(z63_og_hevc_find(t)<Z63_OG_HEVC_NONE&&!((original>>20)&1u))t|=Z63_OG_HEVC_TEN_TERM;
#endif
    return settings_encode_term(original,s,t,raw,out);
}
#endif

#ifdef Z63_BL_OPTIN
__attribute__((unused)) static int z63_settings_encode_optin(uint32_t original, const struct z63_feature_settings *s,
                                                            uint32_t optin, uint32_t *out) {
    uint32_t next=0;
    if(optin>1u||!z63_settings_encode(original,s,&next)) return 0;
    uint32_t v3=((next>>8)&0x4000u)!=0u,payload=((next>>8)&0x1fffu)|(v3?(optin?0xe000u:0xc000u):(optin?0x8000u:0xa000u));
    *out=(next&255u)|payload<<8|(settings_crc(payload)^settings_term(next))<<24;
    return 1;
}
#endif

/* G10's open-gate pick: with s->open_gate bind to (size, rate), which must be an eligible pair. */
int z63_settings_encode_bound(uint32_t original, const struct z63_feature_settings *s,
                              uint32_t size, uint32_t rate, uint32_t *out) {
    uint32_t t;
#ifdef Z63_TARGET_C200
    if(size==2u||size==7u) {
        t=z63_og_hevc_term(z63_og_hevc_index(size,rate));
        if(size==2u&&Z63_OG_CUR_FT()==3u)t|=Z63_OG_HEVC_TEN_TERM;
    } else {
        t=z63_og_bind_term(z63_og_bind_index(size,rate));
    }
#else
    t=z63_og_bind_term(z63_og_bind_index(size,rate));
#endif
#ifdef Z63_PRRAW
    return settings_encode_term(original,s,t,PRRAW_KEEP,out);
#else
    return settings_encode_term(original,s,t,out);
#endif
}
