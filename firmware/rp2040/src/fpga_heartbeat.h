/* OpenSFP-USB rev2 — FPGA liveness via the C4 register map: read ctrl_id over UARTBone, expect
 * 0x0F5F0002 ("OpenSFP rev2"); on first contact hand the RP2040 unique ID to the gateware
 * (usb_serial0/1) so the NCM device reports the same serial (C6). Never talks while the host owns
 * the UART bridge, and never lets a stale response leak into the host's session.
 * csr.h is Plan 01's generated file (fpga/rev2/generated/csr.h), required (no fallback).
 * MIT License
 */
#ifndef OPENSFP_FPGA_HEARTBEAT_H
#define OPENSFP_FPGA_HEARTBEAT_H

#include "fpga_link.h"
#include <stdbool.h>
#include <stdint.h>

#include "csr.h"      /* fpga/rev2/generated/csr.h (C4), the only source of register addresses */

#define FPGA_HB_CTRL_ID_ADDR    ((uint32_t)CSR_CTRL_ID_ADDR)
#define FPGA_HB_SERIAL0_ADDR    ((uint32_t)CSR_USB_SERIAL0_ADDR)
#define FPGA_HB_SERIAL1_ADDR    ((uint32_t)CSR_USB_SERIAL1_ADDR)
#define FPGA_HB_USB_STATUS_ADDR ((uint32_t)CSR_USB_STATUS_ADDR)

/* C4 usb_status: bit0 u0 (U0 held 2 ms, debounced), bit1 lane (0 = CC1/lane0, 1 = CC2/lane1),
 * bits 3:2 gen (1 = Gen 1). Compile-time check that the generated header still says so. */
_Static_assert(CSR_USB_STATUS_U0_OFFSET == 0 && CSR_USB_STATUS_U0_SIZE == 1, "C4 usb_status.u0 moved");
_Static_assert(CSR_USB_STATUS_LANE_OFFSET == 1 && CSR_USB_STATUS_LANE_SIZE == 1, "C4 usb_status.lane moved");
_Static_assert(CSR_USB_STATUS_GEN_OFFSET == 2 && CSR_USB_STATUS_GEN_SIZE == 2, "C4 usb_status.gen moved");
#define FPGA_HB_USB_U0_MASK     (1u << CSR_USB_STATUS_U0_OFFSET)
#define FPGA_HB_USB_LANE(v)     (((v) >> CSR_USB_STATUS_LANE_OFFSET) & 1u)
#define FPGA_HB_USB_GEN(v)      (((v) >> CSR_USB_STATUS_GEN_OFFSET) & 3u)

#define FPGA_CTRL_ID_EXPECTED 0x0F5F0002u
#define HB_MISSES_DOWN        3u

typedef enum { HB_DOWN = 0, HB_UP, HB_WRONG_ID } hb_state_t;

typedef struct {
    hb_state_t state;
    uint8_t    misses;
    bool       serial_sent;
    uint32_t   last_id;
    bool       usb_u0;         /* last usb_status.u0 (false whenever the FPGA is not known to be up) */
    uint8_t    usb_lane;       /* last usb_status.lane (0 CC1 / 1 CC2); valid while usb_u0 */
    uint8_t    usb_gen;        /* last usb_status.gen (1 = Gen 1); 0 when not linked */
} fpga_heartbeat_t;

void fpga_heartbeat_init(fpga_heartbeat_t *h);
/* usb_serial0/1 for a RP2040 unique ID: the gateware renders {serial0, serial1} as 16 uppercase hex
 * digits, serial0 bits 31..28 first, i.e. big-endian words of the UID bytes. That equals the
 * pico_get_unique_board_id_string() serial of the management device. */
void fpga_heartbeat_serial_words(const uint8_t uid[8], uint32_t *w0, uint32_t *w1);
/* Poll once; returns the new state. Issues no transaction when bridge_open or !fpga_running. */
hb_state_t fpga_heartbeat_poll(fpga_heartbeat_t *h, fpga_link_t *l, bool fpga_running, bool bridge_open,
                               const uint8_t uid[8]);
/* True while a stale heartbeat response may still arrive: the UART bridge must not forward FPGA
 * bytes to the host until this returns false (it drains/discards them itself). */
bool fpga_heartbeat_bridge_busy(fpga_heartbeat_t *h, fpga_link_t *l);

#endif
