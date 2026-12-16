/* OpenSFP-USB rev2 — management interface dispatcher: deframes requests from the vendor bulk
 * interface, executes them against the subsystem modules, frames responses.
 * Any module pointer may be NULL (command answers MGMT_ST_UNSUPPORTED) — used by the tests.
 * MIT License
 */
#ifndef OPENSFP_MGMT_IF_H
#define OPENSFP_MGMT_IF_H

#include "flash_update.h"
#include "fpga_ctrl.h"
#include "fpga_link.h"
#include "frame.h"
#include "sfp_mgmt.h"
#include "usbc_power.h"

typedef enum { MGMT_REBOOT_NONE = 0, MGMT_REBOOT_APP, MGMT_REBOOT_BOOTSEL } mgmt_reboot_t;

typedef struct {
    frame_rx_t      rx;
    uint8_t         tx[FRAME_MAX_LEN];
    void          (*out)(void *ctx, const uint8_t *data, size_t len);
    void           *out_ctx;
    flash_update_t *flash;
    fpga_ctrl_t    *fpga;
    bool          (*fpga_done)(void *ctx);    /* live pin reads for FPGA_STATUS (optional) */
    bool          (*fpga_ready)(void *ctx);
    sfp_mgmt_t     *sfp;
    const usbc_power_t *power;   /* USB-C advert (POWER_STATUS) */
    fpga_link_t    *link;
    bool          (*link_available)(void *ctx);   /* false while the host owns the UART bridge */
    const char     *build_id;
    uint8_t         djtag_version;
    mgmt_reboot_t   pending_reboot;   /* executed by the main loop after the response is sent */
    bool            safe_mode;        /* BOOT_SAFE: FPGA + SFP power off (Task 8) */
    bool            busy;
    uint32_t        now_ms;           /* time of the frame being dispatched */
    uint32_t        requests, errors;
} mgmt_if_t;

void mgmt_if_init(mgmt_if_t *m);
void mgmt_if_feed(mgmt_if_t *m, const uint8_t *data, size_t len, uint32_t now_ms);
void mgmt_if_tick(mgmt_if_t *m, uint32_t now_ms);

#endif
