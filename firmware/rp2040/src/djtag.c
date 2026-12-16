/* OpenSFP-USB rev2 — DirtyJTAG protocol engine. Clean-room implementation of the protocol as
 * consumed by openFPGALoader src/dirtyJtag.cpp (versions 2 and 3); command set and semantics
 * follow DirtyJTAG (Jean THOMAS, MIT) and pico-dirtyJtag (Patrick Dussud, MIT).
 * MIT License
 */
#include "djtag.h"
#include <string.h>

void djtag_init(djtag_t *d, jtag_core_t *jtag, uint8_t version, djtag_out_fn out, void *out_ctx) {
    memset(d, 0, sizeof(*d));
    d->jtag = jtag;
    d->version = (version == 2) ? 2 : 3;
    d->out = out;
    d->out_ctx = out_ctx;
}

static void flush(djtag_t *d) {
    if (d->resp_n && d->out) d->out(d->out_ctx, d->resp, d->resp_n);
    d->resp_n = 0;
}

static uint8_t *resp_reserve(djtag_t *d, size_t k) {
    if (d->resp_n + k > sizeof(d->resp)) flush(d);
    uint8_t *p = &d->resp[d->resp_n];
    d->resp_n += k;
    return p;
}

/* Length in bytes of the command at buf[0..avail), or 0 if more bytes are needed to tell,
 * or -1 if the command is invalid. */
static long cmd_len(const djtag_t *d, const uint8_t *b, size_t avail) {
    switch (b[0] & 0x0Fu) {
    case DJ_CMD_STOP:
    case DJ_CMD_INFO:
    case DJ_CMD_GETSIG:
    case DJ_CMD_GOTOBOOTLOADER:
        return 1;
    case DJ_CMD_SETVOLTAGE:
        return 2;
    case DJ_CMD_FREQ:
    case DJ_CMD_SETSIG:
    case DJ_CMD_CLK:
        return 3;
    case DJ_CMD_XFER:
        if (d->version >= 3) {
            if (avail < 3) return 0;
            uint32_t bits = ((uint32_t)b[1] << 8) | b[2];
            if (bits > DJTAG_MAX_BITS) return -1;
            return 3 + (long)((bits + 7u) / 8u);
        } else {
            if (avail < 2) return 0;
            uint32_t bits = b[1] + ((b[0] & DJ_MOD_EXTEND_LENGTH) ? 256u : 0u);
            return 2 + (long)((bits + 7u) / 8u);
        }
    default:
        return -1;
    }
}

static void execute(djtag_t *d, const uint8_t *b) {
    jtag_core_t *j = d->jtag;
    uint8_t cmd = b[0] & 0x0Fu;
    if (cmd != DJ_CMD_STOP && cmd != DJ_CMD_INFO && !j->enabled) jtag_core_enable(j, true);
    d->commands++;
    switch (cmd) {
    case DJ_CMD_STOP:
        break;
    case DJ_CMD_INFO: {
        uint8_t *p = resp_reserve(d, 10);
        memset(p, 0, 10);
        memcpy(p, d->version >= 3 ? "DJTAG3\n" : "DJTAG2\n", 7);
        break;
    }
    case DJ_CMD_FREQ:
        jtag_core_set_khz(j, ((uint32_t)b[1] << 8) | b[2]);
        break;
    case DJ_CMD_XFER: {
        uint32_t bits;
        const uint8_t *data;
        if (d->version >= 3) {
            bits = ((uint32_t)b[1] << 8) | b[2];
            data = b + 3;
        } else {
            bits = b[1] + ((b[0] & DJ_MOD_EXTEND_LENGTH) ? 256u : 0u);
            data = b + 2;
        }
        bool no_read = (b[0] & DJ_MOD_NO_READ) != 0;
        uint8_t *rx = no_read ? NULL : resp_reserve(d, (bits + 7u) / 8u);
        jtag_core_xfer(j, data, rx, bits);
        break;
    }
    case DJ_CMD_SETSIG:
        jtag_core_setsig(j, b[1], b[2]);
        break;
    case DJ_CMD_GETSIG:
        *resp_reserve(d, 1) = jtag_core_getsig(j);
        break;
    case DJ_CMD_CLK: {
        bool tdo = jtag_core_clk(j, (b[1] & DJ_SIG_TMS) != 0, (b[1] & DJ_SIG_TDI) != 0, b[2]);
        if (b[0] & DJ_MOD_READOUT) *resp_reserve(d, 1) = tdo ? 0xFFu : 0x00u;
        break;
    }
    case DJ_CMD_SETVOLTAGE:
        break;
    case DJ_CMD_GOTOBOOTLOADER:
        flush(d);
        if (d->bootloader) d->bootloader(d->out_ctx);
        break;
    }
}

void djtag_feed(djtag_t *d, const uint8_t *data, size_t len, uint32_t now_ms) {
    if (len) {
        djtag_tick(d, now_ms);
        d->last_rx_ms = now_ms;
    }
    while (len) {
        size_t room = sizeof(d->buf) - d->n;
        size_t k = len < room ? len : room;
        memcpy(d->buf + d->n, data, k);
        d->n += k;
        data += k;
        len -= k;

        size_t pos = 0;
        while (pos < d->n) {
            long cl = cmd_len(d, d->buf + pos, d->n - pos);
            if (cl < 0) {                 /* unknown/invalid: drop everything buffered */
                d->errors++;
                pos = d->n;
                break;
            }
            if (cl == 0 || (size_t)cl > d->n - pos) break;   /* incomplete */
            execute(d, d->buf + pos);
            pos += (size_t)cl;
        }
        memmove(d->buf, d->buf + pos, d->n - pos);
        d->n -= pos;
    }
    flush(d);
}

void djtag_tick(djtag_t *d, uint32_t now_ms) {
    if (d->n && (uint32_t)(now_ms - d->last_rx_ms) >= DJTAG_IDLE_RESET_MS) {
        d->n = 0;
        d->idle_resets++;
    }
}
