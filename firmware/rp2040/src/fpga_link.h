/* OpenSFP-USB rev2 — RP2040 <-> FPGA side channel: LiteX UARTBone (UART -> Wishbone bridge).
 *
 * Protocol (litex/soc/cores/uart.py Stream2Wishbone, litex/tools/remote/comm_uart.py):
 *   request  : cmd(1) length(1, words) word_address(4, big-endian = byte_address/4) [data BE32...]
 *   cmd      : 0x01 write burst incr, 0x02 read burst incr, 0x03 write fixed, 0x04 read fixed
 *   response : reads only, 4*length bytes, big-endian words. Writes are not acknowledged.
 *   The gateware FSM resets after 100 ms of inactivity outside RECEIVE-CMD (resync = wait).
 * The same UART is bridged to the host on the second CDC-ACM port (`litex_server --uart`);
 * fpga_link only issues transactions while that bridge is closed (see main.c).
 * MIT License
 */
#ifndef OPENSFP_FPGA_LINK_H
#define OPENSFP_FPGA_LINK_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define UARTBONE_CMD_WRITE_INCR   0x01u
#define UARTBONE_CMD_READ_INCR    0x02u
#define UARTBONE_CMD_WRITE_FIXED  0x03u
#define UARTBONE_CMD_READ_FIXED   0x04u
#define UARTBONE_MAX_WORDS        255u
#define FPGA_LINK_TIMEOUT_MS      20u
#define FPGA_LINK_RESYNC_MS       110u

typedef struct {
    void *ctx;
    void   (*write)(void *ctx, const uint8_t *buf, size_t len);
    /* read up to len bytes available now (non-blocking); returns count */
    size_t (*read)(void *ctx, uint8_t *buf, size_t len);
    uint32_t (*millis)(void *ctx);
    void   (*yield)(void *ctx);       /* optional */
} fpga_link_ops_t;

typedef struct {
    fpga_link_ops_t ops;
    uint32_t        timeouts, ok;
    uint8_t         outstanding;       /* response bytes still owed after a timed-out read */
    uint32_t        outstanding_deadline;
} fpga_link_t;

/* Pure encoders (host-tested). Return bytes written to out (0 if count invalid / no room). */
size_t uartbone_encode_read(uint8_t *out, size_t cap, uint32_t byte_addr, uint8_t count, bool incr);
size_t uartbone_encode_write(uint8_t *out, size_t cap, uint32_t byte_addr, const uint32_t *words,
                             uint8_t count, bool incr);
void   uartbone_decode_words(const uint8_t *in, uint32_t *words, uint8_t count);

void fpga_link_init(fpga_link_t *l, const fpga_link_ops_t *ops);
int  fpga_link_read(fpga_link_t *l, uint32_t byte_addr, uint32_t *words, uint8_t count); /* 0 ok */
/* After a timed-out read the tail of its response may still arrive. Call (non-blocking) before
 * forwarding FPGA bytes to the host: consumes and discards only those stale bytes and returns true
 * once none can arrive any more (all received, or FPGA_LINK_TIMEOUT_MS past the timeout). */
bool fpga_link_quiesce(fpga_link_t *l);
int  fpga_link_write(fpga_link_t *l, uint32_t byte_addr, const uint32_t *words, uint8_t count);

#endif
