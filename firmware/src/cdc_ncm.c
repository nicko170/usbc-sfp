/* OpenSFP-USB — USB CDC-NCM (NTB-16) High-Throughput Packet Coalescer & Parser
 * Implements USB-IF CDC-NCM Rev 1.0 NTH16 + NDP16 framing so Linux (cdc_ncm),
 * macOS (AppleUSBCDC), and Windows 10/11 (UsbNcm) achieve wire-speed 10GbE
 * with zero custom kernel drivers!
 * MIT License
 */

#include "opensfp_fw.h"
#include <string.h>

static inline uint16_t rd_le16(const uint8_t *p) {
    return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}
static inline uint32_t rd_le32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static inline void wr_le16(uint8_t *p, uint16_t v) {
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)((v >> 8) & 0xFFu);
}
static inline void wr_le32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)((v >> 8) & 0xFFu);
    p[2] = (uint8_t)((v >> 16) & 0xFFu);
    p[3] = (uint8_t)((v >> 24) & 0xFFu);
}

static inline size_t align4(size_t v) {
    return (v + 3u) & ~3u;
}

void ncm_builder_init(ncm_builder_t *b, uint8_t *buf, size_t cap, uint16_t seq) {
    b->buf = buf;
    b->cap = cap;
    /* Reserve 12 bytes for NTH16, aligned to 4 bytes */
    b->data_offset = align4(sizeof(ncm_nth16_t));
    b->seq = seq;
    b->count = 0;
}

int ncm_builder_add_frame(ncm_builder_t *b, const uint8_t *frame, uint16_t len) {
    if (!b || !frame || len == 0 || b->count >= NCM_MAX_DATAGRAMS) {
        return -1;
    }
    size_t idx = align4(b->data_offset);
    /* Calculate NDP16 space required if we finalize after adding this datagram */
    size_t ndp_start = align4(idx + len);
    size_t ndp_size  = 8u + (size_t)(b->count + 2u) * 4u; /* header + entries + null terminator */
    if (ndp_start + ndp_size > b->cap || ndp_start + ndp_size > 0xFFFFu) {
        return -2; /* NTB full — caller should flush and start new NTB */
    }
    memcpy(b->buf + idx, frame, len);
    b->dpes[b->count].wDatagramIndex  = (uint16_t)idx;
    b->dpes[b->count].wDatagramLength = len;
    b->count++;
    b->data_offset = idx + len;
    return 0;
}

size_t ncm_builder_finish(ncm_builder_t *b) {
    if (!b || b->count == 0) {
        return 0;
    }
    size_t ndp_off  = align4(b->data_offset);
    size_t ndp_len  = 8u + (size_t)(b->count + 1u) * 4u;
    size_t total_len = ndp_off + ndp_len;

    /* Emit NTH16 at offset 0 */
    wr_le32(b->buf + 0,  NCM_NTH16_SIG);
    wr_le16(b->buf + 4,  12u);
    wr_le16(b->buf + 6,  b->seq);
    wr_le16(b->buf + 8,  (uint16_t)total_len);
    wr_le16(b->buf + 10, (uint16_t)ndp_off);

    /* Emit NDP16 at ndp_off */
    uint8_t *ndp = b->buf + ndp_off;
    wr_le32(ndp + 0, NCM_NDP16_SIG_NO_CRC);
    wr_le16(ndp + 4, (uint16_t)ndp_len);
    wr_le16(ndp + 6, 0u); /* wNextNdpIndex = 0 */

    for (uint16_t i = 0; i < b->count; i++) {
        wr_le16(ndp + 8u + i * 4u,      b->dpes[i].wDatagramIndex);
        wr_le16(ndp + 8u + i * 4u + 2u, b->dpes[i].wDatagramLength);
    }
    /* Null terminator entry */
    wr_le16(ndp + 8u + b->count * 4u,      0u);
    wr_le16(ndp + 8u + b->count * 4u + 2u, 0u);

    return total_len;
}

int ncm_parse_ntb16(const uint8_t *ntb, size_t ntb_len, ncm_frame_cb_t cb, void *ctx) {
    if (!ntb || ntb_len < 12u || !cb) {
        return -1;
    }
    if (rd_le32(ntb + 0) != NCM_NTH16_SIG) {
        return -2;
    }
    uint16_t hdr_len = rd_le16(ntb + 4);
    uint16_t blk_len = rd_le16(ntb + 8);
    uint16_t ndp_idx = rd_le16(ntb + 10);
    if (hdr_len != 12u || blk_len > ntb_len || blk_len < 24u) {
        return -3;
    }

    int frames_parsed = 0;
    uint16_t hops = 0;
    while (ndp_idx != 0u && hops < 16u) {
        hops++;
        if ((size_t)ndp_idx + 12u > blk_len) {
            return -4;
        }
        const uint8_t *ndp = ntb + ndp_idx;
        uint32_t sig = rd_le32(ndp + 0);
        if (sig != NCM_NDP16_SIG_NO_CRC) {
            return -5;
        }
        uint16_t ndp_len  = rd_le16(ndp + 4);
        uint16_t next_ndp = rd_le16(ndp + 6);
        if (ndp_len < 12u || (size_t)ndp_idx + ndp_len > blk_len) {
            return -6;
        }
        for (uint16_t off = 8u; off + 4u <= ndp_len; off += 4u) {
            uint16_t dg_idx = rd_le16(ndp + off);
            uint16_t dg_len = rd_le16(ndp + off + 2u);
            if (dg_idx == 0u || dg_len == 0u) {
                break;
            }
            if ((size_t)dg_idx + (size_t)dg_len > blk_len) {
                return -7;
            }
            cb(ntb + dg_idx, dg_len, ctx);
            frames_parsed++;
        }
        ndp_idx = next_ndp;
    }
    return frames_parsed;
}
