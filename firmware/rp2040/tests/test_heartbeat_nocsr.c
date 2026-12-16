/* Host test: heartbeat builds and behaves without a generated csr.h (fallback ctrl_id @ 0x0,
 * serial hand-off disabled). Built WITHOUT tests/fixtures on the include path.
 * MIT License */
#include "fpga_heartbeat.h"
#include "log.h"
#include <string.h>
#include "unit.h"
#include "uartbone_sim.h"

static void test_fallback(void) {
    CHECK_EQ(FPGA_HB_HAVE_CSR, 0);
    ubsim_t sim; fpga_link_t l; fpga_heartbeat_t hb;
    ubsim_init(&sim);
    ubsim_set_reg(&sim, 0x0, 0x0F5F0002u);
    fpga_link_ops_t o = ubsim_ops(&sim);
    fpga_link_init(&l, &o);
    fpga_heartbeat_init(&hb);
    uint8_t uid[8] = { 1, 2, 3, 4, 5, 6, 7, 8 };
    CHECK_EQ(fpga_heartbeat_poll(&hb, &l, true, false, uid), HB_UP);
    CHECK_EQ(fpga_heartbeat_poll(&hb, &l, true, false, uid), HB_UP);
    CHECK_EQ(sim.nregs, 1);                                    /* nothing was written */
    char b[256]; size_t n = log_drain(b, sizeof b - 1); b[n] = 0;
    int warns = 0;
    for (char *p = b; (p = strstr(p, "warn:")) != NULL; p++) warns++;
    CHECK_EQ(warns, 1);                                        /* LOGW once */
}

int main(void) {
    log_init(NULL);
    RUN(test_fallback);
    UNIT_END("test_heartbeat_nocsr");
}
