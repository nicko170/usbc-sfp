/* OpenSFP-USB rev2 — FPGA heartbeat. See fpga_heartbeat.h.
 * MIT License
 */
#include "fpga_heartbeat.h"
#include "log.h"

void fpga_heartbeat_init(fpga_heartbeat_t *h) {
    h->state = HB_DOWN;
    h->misses = 0;
    h->serial_sent = false;
    h->last_id = 0;
    h->warned_no_csr = false;
    h->usb_u0 = false;
}

#if FPGA_HB_HAVE_CSR
static uint32_t le32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
#endif

static void hand_off_serial(fpga_heartbeat_t *h, fpga_link_t *l, const uint8_t uid[8]) {
#if FPGA_HB_HAVE_CSR
    uint32_t w0 = le32(uid), w1 = le32(uid + 4);
    if (fpga_link_write(l, FPGA_HB_SERIAL0_ADDR, &w0, 1) == 0 &&
        fpga_link_write(l, FPGA_HB_SERIAL1_ADDR, &w1, 1) == 0)
        h->serial_sent = true;
#else
    (void)l; (void)uid;
    if (!h->warned_no_csr) {
        h->warned_no_csr = true;
        LOGW("no generated csr.h: USB serial hand-off to the FPGA disabled");
    }
    h->serial_sent = true;      /* nothing to retry */
#endif
}

hb_state_t fpga_heartbeat_poll(fpga_heartbeat_t *h, fpga_link_t *l, bool fpga_running, bool bridge_open,
                               const uint8_t uid[8]) {
    if (!fpga_running) {
        h->usb_u0 = false;
        h->state = HB_DOWN;
        h->misses = 0;
        h->serial_sent = false;
        return h->state;
    }
    if (bridge_open) return h->state;          /* the host owns the wire: stay silent */

    uint32_t id = 0;
    if (fpga_link_read(l, FPGA_HB_CTRL_ID_ADDR, &id, 1) != 0) {
        if (h->misses < 255) h->misses++;
        if (h->misses >= HB_MISSES_DOWN) { h->state = HB_DOWN; h->usb_u0 = false; }
        return h->state;
    }
    h->misses = 0;
    h->last_id = id;
    if (id != FPGA_CTRL_ID_EXPECTED) {
        h->state = HB_WRONG_ID;
        h->usb_u0 = false;
        return h->state;
    }
    h->state = HB_UP;
#if FPGA_HB_HAVE_USB_STATUS
    uint32_t us = 0;
    if (fpga_link_read(l, FPGA_HB_USB_STATUS_ADDR, &us, 1) == 0) {
        h->usb_u0 = (us & FPGA_HB_USB_U0_MASK) != 0;
    } else {                                     /* same tolerance as the ctrl_id read */
        if (h->misses < 255) h->misses++;
        if (h->misses >= HB_MISSES_DOWN) { h->state = HB_DOWN; h->usb_u0 = false; }
        return h->state;
    }
#else
    h->usb_u0 = false;
#endif
    if (!h->serial_sent) hand_off_serial(h, l, uid);
    return h->state;
}

bool fpga_heartbeat_bridge_busy(fpga_heartbeat_t *h, fpga_link_t *l) {
    (void)h;
    return !fpga_link_quiesce(l);
}
