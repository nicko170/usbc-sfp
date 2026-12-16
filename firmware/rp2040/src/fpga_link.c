/* OpenSFP-USB rev2 — LiteX UARTBone client. See fpga_link.h.
 * MIT License
 */
#include "fpga_link.h"
#include <string.h>

static void be32(uint8_t *p, uint32_t v) {
    p[0] = (uint8_t)(v >> 24); p[1] = (uint8_t)(v >> 16); p[2] = (uint8_t)(v >> 8); p[3] = (uint8_t)v;
}

size_t uartbone_encode_read(uint8_t *out, size_t cap, uint32_t byte_addr, uint8_t count, bool incr) {
    if (count == 0 || cap < 6) return 0;
    out[0] = incr ? UARTBONE_CMD_READ_INCR : UARTBONE_CMD_READ_FIXED;
    out[1] = count;
    be32(&out[2], byte_addr >> 2);
    return 6;
}

size_t uartbone_encode_write(uint8_t *out, size_t cap, uint32_t byte_addr, const uint32_t *words,
                             uint8_t count, bool incr) {
    size_t total = 6u + 4u * count;
    if (count == 0 || cap < total) return 0;
    out[0] = incr ? UARTBONE_CMD_WRITE_INCR : UARTBONE_CMD_WRITE_FIXED;
    out[1] = count;
    be32(&out[2], byte_addr >> 2);
    for (uint8_t i = 0; i < count; i++) be32(&out[6 + 4 * i], words[i]);
    return total;
}

void uartbone_decode_words(const uint8_t *in, uint32_t *words, uint8_t count) {
    for (uint8_t i = 0; i < count; i++, in += 4)
        words[i] = ((uint32_t)in[0] << 24) | ((uint32_t)in[1] << 16) | ((uint32_t)in[2] << 8) | in[3];
}

void fpga_link_init(fpga_link_t *l, const fpga_link_ops_t *ops) {
    memset(l, 0, sizeof(*l));
    l->ops = *ops;
}

static void drain(fpga_link_t *l) {
    uint8_t junk[16];
    l->outstanding = 0;
    while (l->ops.read(l->ops.ctx, junk, sizeof(junk))) {}
}

int fpga_link_read(fpga_link_t *l, uint32_t byte_addr, uint32_t *words, uint8_t count) {
    uint8_t req[6], rx[4u * 32u];
    if (count == 0 || count > 32) return -2;
    drain(l);
    size_t n = uartbone_encode_read(req, sizeof(req), byte_addr, count, true);
    l->ops.write(l->ops.ctx, req, n);
    size_t want = 4u * count, got = 0;
    uint32_t t0 = l->ops.millis(l->ops.ctx);
    while (got < want) {
        got += l->ops.read(l->ops.ctx, rx + got, want - got);
        if (got >= want) break;
        uint32_t now = l->ops.millis(l->ops.ctx);
        if ((uint32_t)(now - t0) > FPGA_LINK_TIMEOUT_MS) {
            l->timeouts++;
            l->outstanding = (uint8_t)(want - got);       /* the rest may still be on its way */
            l->outstanding_deadline = now + FPGA_LINK_TIMEOUT_MS;
            return -1;   /* caller should not retry for FPGA_LINK_RESYNC_MS (gateware resync) */
        }
        if (l->ops.yield) l->ops.yield(l->ops.ctx);
    }
    uartbone_decode_words(rx, words, count);
    l->ok++;
    return 0;
}

bool fpga_link_quiesce(fpga_link_t *l) {
    if (!l->outstanding) return true;
    uint8_t junk[16];
    while (l->outstanding) {
        size_t want = l->outstanding < sizeof(junk) ? l->outstanding : sizeof(junk);
        size_t n = l->ops.read(l->ops.ctx, junk, want);   /* never more than the stale remainder */
        if (!n) break;
        l->outstanding = (uint8_t)(l->outstanding - n);
    }
    if (!l->outstanding) return true;
    if ((int32_t)(l->ops.millis(l->ops.ctx) - l->outstanding_deadline) >= 0) {
        l->outstanding = 0;                                /* the gateware resyncs on its own */
        return true;
    }
    return false;
}

int fpga_link_write(fpga_link_t *l, uint32_t byte_addr, const uint32_t *words, uint8_t count) {
    uint8_t req[6 + 4 * 32];
    if (count == 0 || count > 32) return -2;
    size_t n = uartbone_encode_write(req, sizeof(req), byte_addr, words, count, true);
    l->ops.write(l->ops.ctx, req, n);
    l->ok++;
    return 0;
}
