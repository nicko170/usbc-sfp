/* OpenSFP-USB rev2 — management-interface framing. See frame.h for the wire format.
 * MIT License
 */
#include "frame.h"
#include "crc32.h"
#include <string.h>

void frame_rx_init(frame_rx_t *rx) { memset(rx, 0, sizeof(*rx)); }

static void drop(frame_rx_t *rx, size_t k) {
    if (k > rx->n) k = rx->n;
    memmove(rx->buf, rx->buf + k, rx->n - k);
    rx->n -= k;
}

/* Try to extract frames from the buffer. Returns frames delivered. */
static size_t parse(frame_rx_t *rx, frame_handler_fn cb, void *ctx) {
    size_t delivered = 0;
    for (;;) {
        /* hunt for magic0 */
        size_t skip = 0;
        while (skip < rx->n && rx->buf[skip] != FRAME_MAGIC0) skip++;
        if (skip) { rx->bytes_dropped += (uint32_t)skip; drop(rx, skip); }
        if (rx->n < 2) break;
        if (rx->buf[1] != FRAME_MAGIC1) { rx->bytes_dropped++; drop(rx, 1); continue; }
        if (rx->n < FRAME_HDR_LEN) break;
        uint16_t len = rd_le16(&rx->buf[6]);
        if (len > FRAME_MAX_PAYLOAD) { rx->bytes_dropped++; drop(rx, 1); continue; }
        size_t total = FRAME_HDR_LEN + len + FRAME_CRC_LEN;
        if (rx->n < total) break;
        uint32_t want = rd_le32(&rx->buf[FRAME_HDR_LEN + len]);
        if (crc32_calc(rx->buf, FRAME_HDR_LEN + len) != want) {
            rx->crc_errors++;
            rx->bytes_dropped++;
            drop(rx, 1);
            continue;
        }
        frame_t f = {
            .cmd = rx->buf[2], .seq = rx->buf[3], .status = rx->buf[4], .flags = rx->buf[5],
            .len = len, .payload = &rx->buf[FRAME_HDR_LEN],
        };
        rx->frames_ok++;
        delivered++;
        if (cb) cb(&f, ctx);
        drop(rx, total);
    }
    return delivered;
}

size_t frame_rx_feed(frame_rx_t *rx, const uint8_t *data, size_t len, uint32_t now_ms,
                     frame_handler_fn cb, void *ctx) {
    size_t delivered = 0;
    if (len) {
        frame_rx_tick(rx, now_ms);
        rx->last_rx_ms = now_ms;
    }
    while (len) {
        size_t room = sizeof(rx->buf) - rx->n;
        size_t k = len < room ? len : room;
        memcpy(rx->buf + rx->n, data, k);
        rx->n += k;
        data += k;
        len -= k;
        delivered += parse(rx, cb, ctx);
        /* A full buffer always holds a decidable prefix (a max-size frame fits), so parse() has
         * made room unless the buffer holds exactly a pending max-size frame — impossible when full
         * because then it is complete. Guard anyway against a logic error: */
        if (rx->n == sizeof(rx->buf)) { rx->bytes_dropped++; drop(rx, 1); }
    }
    return delivered;
}

void frame_rx_tick(frame_rx_t *rx, uint32_t now_ms) {
    if (rx->n && (uint32_t)(now_ms - rx->last_rx_ms) >= FRAME_IDLE_RESET_MS) {
        rx->bytes_dropped += (uint32_t)rx->n;
        rx->idle_resets++;
        rx->n = 0;
    }
}

size_t frame_encode(uint8_t *out, size_t cap, uint8_t cmd, uint8_t seq, uint8_t status,
                    const uint8_t *payload, uint16_t len) {
    size_t total = FRAME_HDR_LEN + (size_t)len + FRAME_CRC_LEN;
    if (len > FRAME_MAX_PAYLOAD || total > cap) return 0;
    out[0] = FRAME_MAGIC0;
    out[1] = FRAME_MAGIC1;
    out[2] = cmd;
    out[3] = seq;
    out[4] = status;
    out[5] = 0;
    wr_le16(&out[6], len);
    if (len) memmove(&out[FRAME_HDR_LEN], payload, len); /* payload may alias out+8 */
    wr_le32(&out[FRAME_HDR_LEN + len], crc32_calc(out, FRAME_HDR_LEN + len));
    return total;
}
