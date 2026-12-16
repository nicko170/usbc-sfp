/* OpenSFP-USB rev2 — FPGA liveness via the C4 register map: read ctrl_id over UARTBone, expect
 * 0x0F5F0002 ("OpenSFP rev2"); on first contact hand the RP2040 unique ID to the gateware
 * (usb_serial0/1) so the NCM device reports the same serial (C6). Never talks while the host owns
 * the UART bridge, and never lets a stale response leak into the host's session.
 * csr.h is Plan 01's generated file (fpga/rev2/generated/csr.h); until it exists the fallback
 * is ctrl_id @ 0x0 with the serial hand-off disabled (one warning).
 * MIT License
 */
#ifndef OPENSFP_FPGA_HEARTBEAT_H
#define OPENSFP_FPGA_HEARTBEAT_H

#include "fpga_link.h"
#include <stdbool.h>
#include <stdint.h>

#if defined(__has_include)
#if __has_include("csr.h")
#include "csr.h"
#endif
#endif

#if defined(CSR_CTRL_ID_ADDR) && defined(CSR_USB_SERIAL0_ADDR) && defined(CSR_USB_SERIAL1_ADDR)
#define FPGA_HB_HAVE_CSR 1
#define FPGA_HB_CTRL_ID_ADDR   ((uint32_t)CSR_CTRL_ID_ADDR)
#define FPGA_HB_SERIAL0_ADDR   ((uint32_t)CSR_USB_SERIAL0_ADDR)
#define FPGA_HB_SERIAL1_ADDR   ((uint32_t)CSR_USB_SERIAL1_ADDR)
#else
#define FPGA_HB_HAVE_CSR 0
#define FPGA_HB_CTRL_ID_ADDR   0x0u
#endif

/* C4 usb_status (fields u0, lane, gen): u0 = SuperSpeed link in U0. Without it in csr.h the link is
 * never reported up, so a Default/no-Rp advert keeps the conservative 2500 mW budget. */
#if defined(CSR_USB_STATUS_ADDR)
#define FPGA_HB_HAVE_USB_STATUS 1
#define FPGA_HB_USB_STATUS_ADDR ((uint32_t)CSR_USB_STATUS_ADDR)
#ifdef CSR_USB_STATUS_U0_OFFSET
#define FPGA_HB_USB_U0_MASK     (1u << CSR_USB_STATUS_U0_OFFSET)
#else
#define FPGA_HB_USB_U0_MASK     1u
#endif
#else
#define FPGA_HB_HAVE_USB_STATUS 0
#endif

#define FPGA_CTRL_ID_EXPECTED 0x0F5F0002u
#define HB_MISSES_DOWN        3u

typedef enum { HB_DOWN = 0, HB_UP, HB_WRONG_ID } hb_state_t;

typedef struct {
    hb_state_t state;
    uint8_t    misses;
    bool       serial_sent;
    uint32_t   last_id;
    bool       warned_no_csr;
    bool       usb_u0;         /* last usb_status.u0 (false whenever the FPGA is not known to be up) */
} fpga_heartbeat_t;

void fpga_heartbeat_init(fpga_heartbeat_t *h);
/* Poll once; returns the new state. Issues no transaction when bridge_open or !fpga_running. */
hb_state_t fpga_heartbeat_poll(fpga_heartbeat_t *h, fpga_link_t *l, bool fpga_running, bool bridge_open,
                               const uint8_t uid[8]);
/* True while a stale heartbeat response may still arrive: the UART bridge must not forward FPGA
 * bytes to the host until this returns false (it drains/discards them itself). */
bool fpga_heartbeat_bridge_busy(fpga_heartbeat_t *h, fpga_link_t *l);

#endif
