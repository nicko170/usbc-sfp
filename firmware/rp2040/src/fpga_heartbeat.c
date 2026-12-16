/* OpenSFP-USB rev2 — FPGA heartbeat. See fpga_heartbeat.h.
 * MIT License
 */
#include "fpga_heartbeat.h"

void fpga_heartbeat_init(fpga_heartbeat_t *h) {
    h->state = HB_DOWN;
    h->misses = 0;
    h->serial_sent = false;
    h->last_id = 0;
    h->usb_u0 = false;
    h->usb_lane = 0;
    h->usb_gen = 0;
}

static uint32_t be32(const uint8_t *p) {
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}

void fpga_heartbeat_serial_words(const uint8_t uid[8], uint32_t *w0, uint32_t *w1) {
    *w0 = be32(uid);
    *w1 = be32(uid + 4);
}

static void hand_off_serial(fpga_heartbeat_t *h, fpga_link_t *l, const uint8_t uid[8]) {
    uint32_t w0, w1;
    fpga_heartbeat_serial_words(uid, &w0, &w1);
    if (fpga_link_write(l, FPGA_HB_SERIAL0_ADDR, &w0, 1) == 0 &&
        fpga_link_write(l, FPGA_HB_SERIAL1_ADDR, &w1, 1) == 0)
        h->serial_sent = true;
}

hb_state_t fpga_heartbeat_poll(fpga_heartbeat_t *h, fpga_link_t *l, bool fpga_running, bool bridge_open,
                               const uint8_t uid[8]) {
    if (!fpga_running) {
        h->usb_u0 = false; h->usb_gen = 0;
        h->state = HB_DOWN;
        h->misses = 0;
        h->serial_sent = false;
        return h->state;
    }
    if (bridge_open) return h->state;          /* the host owns the wire: stay silent */

    uint32_t id = 0;
    if (fpga_link_read(l, FPGA_HB_CTRL_ID_ADDR, &id, 1) != 0) {
        if (h->misses < 255) h->misses++;
        if (h->misses >= HB_MISSES_DOWN) { h->state = HB_DOWN; h->usb_u0 = false; h->usb_gen = 0; }
        return h->state;
    }
    h->misses = 0;
    h->last_id = id;
    if (id != FPGA_CTRL_ID_EXPECTED) {
        h->state = HB_WRONG_ID;
        h->usb_u0 = false;
        h->usb_gen = 0;
        return h->state;
    }
    h->state = HB_UP;
    uint32_t us = 0;
    if (fpga_link_read(l, FPGA_HB_USB_STATUS_ADDR, &us, 1) == 0) {
        h->usb_u0   = (us & FPGA_HB_USB_U0_MASK) != 0;
        h->usb_lane = (uint8_t)FPGA_HB_USB_LANE(us);
        h->usb_gen  = (uint8_t)FPGA_HB_USB_GEN(us);
    } else {                                     /* same tolerance as the ctrl_id read */
        if (h->misses < 255) h->misses++;
        if (h->misses >= HB_MISSES_DOWN) { h->state = HB_DOWN; h->usb_u0 = false; h->usb_gen = 0; }
        return h->state;
    }
    if (!h->serial_sent) hand_off_serial(h, l, uid);
    return h->state;
}

bool fpga_heartbeat_bridge_busy(fpga_heartbeat_t *h, fpga_link_t *l) {
    (void)h;
    return !fpga_link_quiesce(l);
}
