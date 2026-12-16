/* LiteX UARTBone target simulator. See uartbone_sim.h.
 * MIT License
 */
#include "uartbone_sim.h"
#include <string.h>

static int last_tag;

void ubsim_init(ubsim_t *s) { memset(s, 0, sizeof(*s)); last_tag = 0; }

static ubsim_reg_t *find(ubsim_t *s, uint32_t addr) {
    for (unsigned i = 0; i < s->nregs; i++) if (s->regs[i].addr == addr) return &s->regs[i];
    return NULL;
}
void ubsim_set_reg(ubsim_t *s, uint32_t addr, uint32_t val) {
    ubsim_reg_t *r = find(s, addr);
    if (!r && s->nregs < UBSIM_MAX_REGS) { r = &s->regs[s->nregs++]; r->addr = addr; }
    if (r) r->val = val;
}
uint32_t ubsim_get_reg(const ubsim_t *s, uint32_t addr) {
    for (unsigned i = 0; i < s->nregs; i++) if (s->regs[i].addr == addr) return s->regs[i].val;
    return 0;
}
uint32_t ubsim_writes(const ubsim_t *s, uint32_t addr) {
    for (unsigned i = 0; i < s->nregs; i++) if (s->regs[i].addr == addr) return s->regs[i].writes;
    return 0;
}

static void push(ubsim_t *s, uint8_t b, uint8_t tag, uint32_t ready) {
    if (s->qn < UBSIM_QMAX) { s->q[s->qn] = b; s->qtag[s->qn] = tag; s->qready[s->qn] = ready; s->qn++; }
}
void ubsim_emit_host_byte(ubsim_t *s, uint8_t b) { push(s, b, TAG_HOST, s->ms); }

static uint32_t rd_be32(const uint8_t *p) {
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | p[3];
}

static void process(ubsim_t *s) {
    if (s->nreq < 6) return;
    uint8_t cmd = s->req[0], cnt = s->req[1];
    uint32_t addr = rd_be32(&s->req[2]) << 2;
    if (cmd == UARTBONE_CMD_READ_INCR) {
        if (!s->silent) {
            size_t total = 4u * cnt, k = 0;
            for (uint8_t i = 0; i < cnt; i++) {
                ubsim_reg_t *r = find(s, addr + 4u * i);
                uint32_t v = r ? r->val : 0;
                for (int b = 3; b >= 0; b--, k++) {
                    bool late = s->tail_bytes && k >= total - s->tail_bytes;
                    push(s, (uint8_t)(v >> (8 * b)), TAG_RESPONSE, s->ms + (late ? s->tail_delay_ms : 0));
                }
            }
            s->tail_bytes = 0;
            s->reads_served++;
        }
        s->nreq = 0;
    } else if (cmd == UARTBONE_CMD_WRITE_INCR) {
        if (s->nreq < 6u + 4u * cnt) return;
        for (uint8_t i = 0; i < cnt; i++) {
            ubsim_reg_t *r = find(s, addr + 4u * i);
            if (!r) { ubsim_set_reg(s, addr + 4u * i, 0); r = find(s, addr + 4u * i); }
            if (r) { r->val = rd_be32(&s->req[6 + 4 * i]); r->writes++; }
        }
        s->nreq = 0;
    } else {
        s->nreq = 0;
    }
}

static void u_write(void *c, const uint8_t *b, size_t n) {
    ubsim_t *s = c;
    s->tx_bytes += (uint32_t)n;
    for (size_t i = 0; i < n; i++) {
        if (s->nreq < sizeof(s->req)) s->req[s->nreq++] = b[i];
        process(s);
    }
}

static size_t u_read(void *c, uint8_t *b, size_t n) {
    ubsim_t *s = c;
    size_t k = 0;
    while (k < n && s->qpos < s->qn && (int32_t)(s->ms - s->qready[s->qpos]) >= 0) {
        last_tag = s->qtag[s->qpos];
        b[k++] = s->q[s->qpos++];
    }
    return k;
}

static uint32_t u_millis(void *c) { return ((ubsim_t *)c)->ms++; }

fpga_link_ops_t ubsim_ops(ubsim_t *s) {
    fpga_link_ops_t o = { .ctx = s, .write = u_write, .read = u_read, .millis = u_millis, .yield = NULL };
    return o;
}

int ubsim_last_tag(const ubsim_t *s) { (void)s; return last_tag; }
