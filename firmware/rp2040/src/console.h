/* OpenSFP-USB rev2 — line-oriented operator console on CDC-ACM port 0 (portable).
 * MIT License
 */
#ifndef OPENSFP_CONSOLE_H
#define OPENSFP_CONSOLE_H

#include "djtag.h"
#include "fpga_ctrl.h"
#include "fpga_link.h"
#include "mgmt_if.h"
#include "sfp_mgmt.h"

typedef struct {
    void         (*write)(void *ctx, const char *s, size_t n);
    void          *ctx;      /* also passed to the optional pin callbacks below */
    sfp_mgmt_t    *sfp;
    fpga_ctrl_t   *fpga;
    fpga_link_t   *link;
    jtag_core_t   *jtag;
    djtag_t       *djtag;
    bool         (*link_available)(void *ctx);
    bool         (*fpga_done)(void *ctx);
    bool         (*fpga_ready)(void *ctx);
    bool         (*power_good)(void *ctx);
    const char    *build_id;
    mgmt_reboot_t  pending_reboot;
    bool           safe_mode;    /* watchdog safe mode: power/SFP commands refused */
    bool           replay_log;   /* set by `log`, consumed by main */
    char           line[96];
    size_t         n;
} console_t;

void console_init(console_t *c);
void console_input(console_t *c, const char *data, size_t len);   /* echo + line editing */
void console_exec(console_t *c, char *line);                      /* one command (tests) */
void console_printf(console_t *c, const char *fmt, ...) __attribute__((format(printf, 2, 3)));

#endif
