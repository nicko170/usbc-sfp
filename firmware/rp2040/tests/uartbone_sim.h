/* Byte-level LiteX UARTBone target for host tests: decodes read/write bursts per fpga_link.h,
 * serves a small register file, and can delay the tail of a response (to model a response that is
 * still in flight when a client gives up). Every byte it emits carries a tag so tests can tell a
 * stale heartbeat response from later, legitimately forwarded data.
 * MIT License
 */
#ifndef OPENSFP_UARTBONE_SIM_H
#define OPENSFP_UARTBONE_SIM_H

#include "fpga_link.h"
#include <stdbool.h>
#include <stdint.h>

#define UBSIM_MAX_REGS 8
#define UBSIM_QMAX 512
enum { TAG_RESPONSE = 1, TAG_HOST = 2 };

typedef struct {
    uint32_t addr, val;
    uint32_t writes;
} ubsim_reg_t;

typedef struct {
    ubsim_reg_t regs[UBSIM_MAX_REGS];
    unsigned    nregs;
    bool        silent;               /* never answer reads */
    unsigned    tail_bytes;           /* delay the last N bytes of the next read response ... */
    uint32_t    tail_delay_ms;        /* ... by this long */
    uint8_t     req[64];
    size_t      nreq;
    uint8_t     q[UBSIM_QMAX], qtag[UBSIM_QMAX];
    uint32_t    qready[UBSIM_QMAX];   /* ms at which the byte becomes readable */
    size_t      qn, qpos;
    uint32_t    ms;                   /* advances one tick per millis() call */
    uint32_t    tx_bytes;             /* total bytes the client sent */
    uint32_t    reads_served, bytes_dropped_by_client_tag[3];
} ubsim_t;

void     ubsim_init(ubsim_t *s);
void     ubsim_set_reg(ubsim_t *s, uint32_t addr, uint32_t val);
uint32_t ubsim_get_reg(const ubsim_t *s, uint32_t addr);
uint32_t ubsim_writes(const ubsim_t *s, uint32_t addr);
void     ubsim_emit_host_byte(ubsim_t *s, uint8_t b);   /* a byte the host's own request elicited */
fpga_link_ops_t ubsim_ops(ubsim_t *s);
/* tag of the most recent byte returned by ops.read */
int      ubsim_last_tag(const ubsim_t *s);

#endif
