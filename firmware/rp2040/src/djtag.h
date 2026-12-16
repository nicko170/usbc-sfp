/* OpenSFP-USB rev2 — DirtyJTAG protocol engine (portable), for openFPGALoader `-c dirtyJtag`.
 *
 * Wire protocol (vendor bulk interface 0, EP 0x01 OUT / 0x82 IN — openFPGALoader hard-codes
 * interface 0 and these endpoints). Command byte: low nibble = command, high bits = modifiers.
 *   0x00 STOP                           end of batch (no-op here: input is a byte stream)
 *   0x01 INFO                -> 10 B    "DJTAG2\n" / "DJTAG3\n" + NULs
 *   0x02 FREQ   khz_hi khz_lo           TCK frequency in kHz (big-endian)
 *   0x03 XFER   v2: len8 data[]         len = len8 (+256 if modifier 0x40), max 511 bits
 *               v3: len_hi len_lo data[] max DJTAG_MAX_BITS; modifier 0x80 = NO_READ
 *                                -> ceil(len/8) B of TDO unless NO_READ. TMS held low.
 *   0x04 SETSIG mask value               DJ_SIG_* bits
 *   0x05 GETSIG              -> 1 B     DJ_SIG_* (TDO = live pin)
 *   0x06 CLK    signals count            count TCK pulses with TMS/TDI from signals
 *                                -> 1 B (0xFF/0x00 TDO) only with modifier 0x80 READOUT
 *   0x07 SETVOLTAGE v                    accepted, ignored (fixed 3.3 V I/O)
 *   0x08 GOTOBOOTLOADER                  reboot the RP2040 into BOOTSEL (UF2) mode
 * Commands may be split/concatenated arbitrarily across USB packets. A partial command idle for
 * DJTAG_IDLE_RESET_MS (aborted host session) is discarded; an unknown command flushes the input.
 * MIT License
 */
#ifndef OPENSFP_DJTAG_H
#define OPENSFP_DJTAG_H

#include "jtag_core.h"
#include <stddef.h>
#include <stdint.h>

#define DJTAG_MAX_BITS        4096u
#define DJTAG_BUF_LEN         (3u + DJTAG_MAX_BITS / 8u)
#define DJTAG_RESP_LEN        (DJTAG_MAX_BITS / 8u + 16u)
#define DJTAG_IDLE_RESET_MS   500u

enum {
    DJ_CMD_STOP = 0x00, DJ_CMD_INFO = 0x01, DJ_CMD_FREQ = 0x02, DJ_CMD_XFER = 0x03,
    DJ_CMD_SETSIG = 0x04, DJ_CMD_GETSIG = 0x05, DJ_CMD_CLK = 0x06, DJ_CMD_SETVOLTAGE = 0x07,
    DJ_CMD_GOTOBOOTLOADER = 0x08,
};
#define DJ_MOD_NO_READ        0x80u
#define DJ_MOD_EXTEND_LENGTH  0x40u
#define DJ_MOD_READOUT        0x80u

typedef void (*djtag_out_fn)(void *ctx, const uint8_t *data, size_t len);

typedef struct {
    jtag_core_t *jtag;
    uint8_t      version;                 /* 2 or 3 */
    djtag_out_fn out;
    void        *out_ctx;
    void       (*bootloader)(void *ctx);  /* optional, called with out_ctx */
    uint8_t      buf[DJTAG_BUF_LEN];
    size_t       n;
    uint32_t     last_rx_ms;
    uint8_t      resp[DJTAG_RESP_LEN];
    size_t       resp_n;
    /* statistics */
    uint32_t     commands, errors, idle_resets;
} djtag_t;

void djtag_init(djtag_t *d, jtag_core_t *jtag, uint8_t version, djtag_out_fn out, void *out_ctx);
void djtag_feed(djtag_t *d, const uint8_t *data, size_t len, uint32_t now_ms);
void djtag_tick(djtag_t *d, uint32_t now_ms);

#endif
