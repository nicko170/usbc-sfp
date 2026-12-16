/* Host tests: C4 heartbeat on ctrl_id, USB serial hand-off, bridge interlock (Task 6).
 * MIT License */
#include "csr.h"
#include "fpga_heartbeat.h"
#include "log.h"
#include "unit.h"
#include "uartbone_sim.h"

static ubsim_t sim;
static fpga_link_t link_;
static fpga_heartbeat_t hb;
static const uint8_t UID[8] = { 1, 2, 3, 4, 5, 6, 7, 8 };

static void setup(uint32_t id) {
    ubsim_init(&sim);
    ubsim_set_reg(&sim, CSR_CTRL_ID_ADDR, id);
    ubsim_set_reg(&sim, CSR_USB_SERIAL0_ADDR, 0);
    ubsim_set_reg(&sim, CSR_USB_SERIAL1_ADDR, 0);
    fpga_link_ops_t o = ubsim_ops(&sim);
    fpga_link_init(&link_, &o);
    fpga_heartbeat_init(&hb);
}

static void test_up_on_correct_id(void) {
    setup(0x0F5F0002u);
    CHECK_EQ(fpga_heartbeat_poll(&hb, &link_, true, false, UID), HB_UP);
    CHECK_EQ(hb.last_id, 0x0F5F0002u);
}

static void test_wrong_id(void) {
    setup(0x12345678u);
    CHECK_EQ(fpga_heartbeat_poll(&hb, &link_, true, false, UID), HB_WRONG_ID);
    CHECK_EQ(hb.last_id, 0x12345678u);
    CHECK_EQ(ubsim_writes(&sim, CSR_USB_SERIAL0_ADDR), 0);   /* no hand-off to an unknown design */
}

static void test_usb_u0_tracked(void) {
    setup(0x0F5F0002u);
    ubsim_set_reg(&sim, CSR_USB_STATUS_ADDR, 0);
    CHECK_EQ(fpga_heartbeat_poll(&hb, &link_, true, false, UID), HB_UP);
    CHECK(!hb.usb_u0);
    ubsim_set_reg(&sim, CSR_USB_STATUS_ADDR, 1u << CSR_USB_STATUS_U0_OFFSET);
    fpga_heartbeat_poll(&hb, &link_, true, false, UID);
    CHECK(hb.usb_u0);
    ubsim_set_reg(&sim, CSR_USB_STATUS_ADDR, (1u << CSR_USB_STATUS_LANE_OFFSET) | (1u << CSR_USB_STATUS_GEN_OFFSET));
    fpga_heartbeat_poll(&hb, &link_, true, false, UID);
    CHECK(!hb.usb_u0);                                       /* lane/gen bits alone are not U0 */
    ubsim_set_reg(&sim, CSR_USB_STATUS_ADDR, 1);
    fpga_heartbeat_poll(&hb, &link_, true, false, UID);
    CHECK(hb.usb_u0);
    fpga_heartbeat_poll(&hb, &link_, true, true, UID);       /* bridge open: silent, value held */
    CHECK(hb.usb_u0);
    fpga_heartbeat_poll(&hb, &link_, false, false, UID);     /* FPGA no longer running */
    CHECK(!hb.usb_u0);
    /* heartbeat lost: u0 forgotten once the link is declared down */
    fpga_heartbeat_poll(&hb, &link_, true, false, UID);
    CHECK(hb.usb_u0);
    sim.silent = true;
    fpga_heartbeat_poll(&hb, &link_, true, false, UID);
    fpga_heartbeat_poll(&hb, &link_, true, false, UID);
    fpga_heartbeat_poll(&hb, &link_, true, false, UID);
    CHECK_EQ(hb.state, HB_DOWN);
    CHECK(!hb.usb_u0);
}

static void test_down_after_misses(void) {
    setup(0x0F5F0002u);
    CHECK_EQ(fpga_heartbeat_poll(&hb, &link_, true, false, UID), HB_UP);
    sim.silent = true;
    CHECK_EQ(fpga_heartbeat_poll(&hb, &link_, true, false, UID), HB_UP);   /* miss 1 */
    CHECK_EQ(fpga_heartbeat_poll(&hb, &link_, true, false, UID), HB_UP);   /* miss 2 */
    CHECK_EQ(fpga_heartbeat_poll(&hb, &link_, true, false, UID), HB_DOWN); /* miss 3 */
    sim.silent = false;
    sim.nreq = 0;
    for (int i = 0; i < 60; i++) sim.ms++;                                  /* let the gateware resync */
    CHECK_EQ(fpga_heartbeat_poll(&hb, &link_, true, false, UID), HB_UP);
    CHECK_EQ(hb.misses, 0);
}

static void test_not_running_is_down_and_silent(void) {
    setup(0x0F5F0002u);
    CHECK_EQ(fpga_heartbeat_poll(&hb, &link_, false, false, UID), HB_DOWN);
    CHECK_EQ(sim.tx_bytes, 0);
}

static void test_serial_written_once(void) {
    setup(0x0F5F0002u);
    for (int i = 0; i < 10; i++) fpga_heartbeat_poll(&hb, &link_, true, false, UID);
    CHECK_EQ(ubsim_get_reg(&sim, CSR_USB_SERIAL0_ADDR), 0x04030201u);
    CHECK_EQ(ubsim_get_reg(&sim, CSR_USB_SERIAL1_ADDR), 0x08070605u);
    CHECK_EQ(ubsim_writes(&sim, CSR_USB_SERIAL0_ADDR), 1);
    CHECK_EQ(ubsim_writes(&sim, CSR_USB_SERIAL1_ADDR), 1);
    fpga_heartbeat_poll(&hb, &link_, false, false, UID);                    /* FPGA reconfigured */
    for (int i = 0; i < 3; i++) fpga_heartbeat_poll(&hb, &link_, true, false, UID);
    CHECK_EQ(ubsim_writes(&sim, CSR_USB_SERIAL0_ADDR), 2);
    CHECK_EQ(ubsim_writes(&sim, CSR_USB_SERIAL1_ADDR), 2);
}

static void test_bridge_open_during_heartbeat(void) {
    setup(0x0F5F0002u);
    /* 1. bridge open: zero bytes issued */
    uint32_t tx0 = sim.tx_bytes;
    fpga_heartbeat_poll(&hb, &link_, true, true, UID);
    CHECK_EQ(sim.tx_bytes, tx0);

    /* 2. a response is in flight (last 2 bytes arrive 25 ms late) when the poll gives up */
    sim.tail_bytes = 2;
    sim.tail_delay_ms = 25;
    fpga_heartbeat_poll(&hb, &link_, true, false, UID);       /* times out: partial response */
    CHECK_EQ(hb.misses, 1);
    CHECK(fpga_heartbeat_bridge_busy(&hb, &link_));            /* host bytes must not flow yet */

    /* 3. host opens the bridge: heartbeat drains and discards the stale tail */
    uint32_t t_open = sim.ms;
    uint8_t buf[8];
    unsigned guard = 0;
    while (fpga_heartbeat_bridge_busy(&hb, &link_) && guard++ < 1000) sim.ms++;
    CHECK(guard < 1000);
    CHECK((uint32_t)(sim.ms - t_open) <= FPGA_LINK_TIMEOUT_MS + 6);   /* within the link timeout */
    CHECK_EQ(sim.qpos, sim.qn);                                /* every stale byte consumed */

    /* 4. the first byte the bridge forwards afterwards is host-originated */
    ubsim_emit_host_byte(&sim, 0xA5);
    size_t n = sim.qn;
    (void)n;
    size_t k = ubsim_ops(&sim).read(&sim, buf, sizeof buf);
    CHECK_EQ(k, 1);
    CHECK_EQ(buf[0], 0xA5);
    CHECK_EQ(ubsim_last_tag(&sim), TAG_HOST);
}

static void test_nothing_in_flight_is_not_busy(void) {
    setup(0x0F5F0002u);
    fpga_heartbeat_poll(&hb, &link_, true, false, UID);
    CHECK(!fpga_heartbeat_bridge_busy(&hb, &link_));
}

int main(void) {
    log_init(NULL);
    RUN(test_up_on_correct_id);
    RUN(test_wrong_id);
    RUN(test_usb_u0_tracked);
    RUN(test_down_after_misses);
    RUN(test_not_running_is_down_and_silent);
    RUN(test_serial_written_once);
    RUN(test_bridge_open_during_heartbeat);
    RUN(test_nothing_in_flight_is_not_busy);
    UNIT_END("test_heartbeat");
}
