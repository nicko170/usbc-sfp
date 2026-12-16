/* OpenSFP-USB rev2 — management-interface framing (vendor bulk interface "OpenSFP Mgmt").
 *
 * Frame (all multi-byte fields little-endian):
 *   off 0  u8  magic0 = 0x53 'S'
 *   off 1  u8  magic1 = 0x46 'F'
 *   off 2  u8  cmd       request: command id; response: cmd | 0x80
 *   off 3  u8  seq       echoed in the response
 *   off 4  u8  status    0 in requests; MGMT_ST_* in responses
 *   off 5  u8  flags     reserved, 0
 *   off 6  u16 len       payload length, <= FRAME_MAX_PAYLOAD
 *   off 8  u8  payload[len]
 *   off 8+len u32 crc    CRC-32/ISO-HDLC over bytes [0, 8+len)
 *
 * The receiver is a byte-stream deframer: frames may be split or concatenated arbitrarily across
 * USB packets; garbage, truncated and corrupted frames are dropped and the deframer resyncs on the
 * next magic. A partial frame idle for FRAME_IDLE_RESET_MS is discarded.
 * MIT License
 */
#ifndef OPENSFP_FRAME_H
#define OPENSFP_FRAME_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define FRAME_MAGIC0         0x53u
#define FRAME_MAGIC1         0x46u
#define FRAME_HDR_LEN        8u
#define FRAME_CRC_LEN        4u
#define FRAME_MAX_PAYLOAD    1024u
#define FRAME_MAX_LEN        (FRAME_HDR_LEN + FRAME_MAX_PAYLOAD + FRAME_CRC_LEN)
#define FRAME_RESP_FLAG      0x80u
#define FRAME_IDLE_RESET_MS  250u

typedef struct {
    uint8_t        cmd;
    uint8_t        seq;
    uint8_t        status;
    uint8_t        flags;
    uint16_t       len;
    const uint8_t *payload; /* points into the deframer buffer; valid only during the callback */
} frame_t;

typedef void (*frame_handler_fn)(const frame_t *f, void *ctx);

typedef struct {
    uint8_t  buf[FRAME_MAX_LEN];
    size_t   n;
    uint32_t last_rx_ms;
    /* statistics */
    uint32_t frames_ok;
    uint32_t crc_errors;
    uint32_t bytes_dropped;
    uint32_t idle_resets;
} frame_rx_t;

void   frame_rx_init(frame_rx_t *rx);
/* Feed received bytes; invokes cb once per valid frame (in order). Returns frames delivered. */
size_t frame_rx_feed(frame_rx_t *rx, const uint8_t *data, size_t len, uint32_t now_ms,
                     frame_handler_fn cb, void *ctx);
/* Drop a stale partial frame if nothing arrived for FRAME_IDLE_RESET_MS. */
void   frame_rx_tick(frame_rx_t *rx, uint32_t now_ms);

/* Encode a frame into out (cap bytes). Returns total length, or 0 if it does not fit / len too big. */
size_t frame_encode(uint8_t *out, size_t cap, uint8_t cmd, uint8_t seq, uint8_t status,
                    const uint8_t *payload, uint16_t len);

/* little-endian helpers shared by protocol code */
static inline uint16_t rd_le16(const uint8_t *p) { return (uint16_t)(p[0] | (p[1] << 8)); }
static inline uint32_t rd_le32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static inline void wr_le16(uint8_t *p, uint16_t v) { p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); }
static inline void wr_le32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24);
}

#endif
