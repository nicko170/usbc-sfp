/* OpenSFP-USB rev2 — operator console. Type `help`.
 * MIT License
 */
#include "console.h"
#include "fw_config.h"
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void console_init(console_t *c) {
    c->n = 0;
    c->pending_reboot = MGMT_REBOOT_NONE;
    c->replay_log = false;
}

void console_printf(console_t *c, const char *fmt, ...) {
    char buf[192];
    va_list ap;
    va_start(ap, fmt);
    int k = vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    if (k < 0) return;
    if ((size_t)k >= sizeof(buf)) k = (int)sizeof(buf) - 1;
    if (c->write) c->write(c->ctx, buf, (size_t)k);
}

/* signed milli-units -> "x.yyy" */
static const char *milli(char *b, size_t n, int32_t v, int decimals) {
    const char *sign = v < 0 ? "-" : "";
    uint32_t a = (uint32_t)(v < 0 ? -(int64_t)v : v);
    uint32_t div = decimals == 1 ? 100u : decimals == 2 ? 10u : 1u;
    uint32_t frac = (a % 1000u) / div;
    snprintf(b, n, decimals == 1 ? "%s%lu.%01lu" : decimals == 2 ? "%s%lu.%02lu" : "%s%lu.%03lu",
             sign, (unsigned long)(a / 1000u), (unsigned long)frac);
    return b;
}

static void cmd_help(console_t *c) {
    console_printf(c,
        "commands:\r\n"
        "  status                      overall state\r\n"
        "  sfp | sfp raw a0|a2         module info + DDM | hex dump\r\n"
        "  sfp tx on|off               laser enable (TX_DISABLE)\r\n"
        "  sfp rate auto|low|high      RS0/RS1 policy\r\n"
        "  sfp budget <mW>             module power budget\r\n"
        "  fpga power on|off | fpga reconfig\r\n"
        "  jtag | jtag release         probe stats | release pins (Hi-Z)\r\n"
        "  reg <addr> [n] | regw <addr> <val>   UARTBone wishbone access\r\n"
        "  log | version | reboot | bootsel\r\n");
}

static void cmd_status(console_t *c) {
    console_printf(c, "fw %d.%d (%s)\r\n", MGMT_FW_VERSION_MAJOR, MGMT_FW_VERSION_MINOR,
                   c->build_id ? c->build_id : "?");
    if (c->fpga)
        console_printf(c, "fpga: %s  done=%d ready=%d pg=%d flash=%s cfg_ok=%lu cfg_fail=%lu pfault=%lu\r\n",
                       fpga_state_name(c->fpga->state), c->fpga_done ? c->fpga_done(c->ctx) : -1,
                       c->fpga_ready ? c->fpga_ready(c->ctx) : -1,
                       c->power_good ? c->power_good(c->ctx) : -1,
                       c->fpga->flash_owned ? "rp2040" : "fpga",
                       (unsigned long)c->fpga->configs_ok, (unsigned long)c->fpga->config_failures,
                       (unsigned long)c->fpga->power_faults);
    if (c->sfp)
        console_printf(c, "sfp:  %s  tx=%s los=%d fault=%d rate=%s%s\r\n", sfp_state_name(c->sfp->state),
                       c->sfp->tx_disabled ? "off" : "on", c->sfp->pin_rx_los, c->sfp->pin_tx_fault,
                       c->sfp->rate_high ? "high" : "low",
                       c->sfp->power_denied ? " POWER-DENIED" : "");
    if (c->jtag)
        console_printf(c, "jtag: %s %lu kHz, %lu bits shifted\r\n", c->jtag->enabled ? "driven" : "hi-z",
                       (unsigned long)c->jtag->khz, (unsigned long)c->jtag->bits_shifted);
}

static void cmd_sfp(console_t *c) {
    const sfp_mgmt_t *s = c->sfp;
    char b1[16], b2[16], b3[16], b4[16], b5[16];
    console_printf(c, "state %s, insertions %lu, i2c errors %lu, tx faults %lu\r\n",
                   sfp_state_name(s->state), (unsigned long)s->insertions,
                   (unsigned long)s->i2c_errors, (unsigned long)s->tx_faults);
    if (!s->have_info) return;
    const sfp_info_t *i = &s->info;
    console_printf(c, "%s %s rev %s sn %s date %s\r\n", i->vendor_name, i->vendor_pn, i->vendor_rev,
                   i->vendor_sn, i->date_code);
    console_printf(c, "id 0x%02x conn 0x%02x %u nm, %u MBd%s, power level %u (%u mW), ddm %s%s, cc %s/%s\r\n",
                   i->identifier, i->connector_type, i->wavelength_nm, i->br_nominal_mbd,
                   i->is_10g ? " (10G)" : "", i->power_level, i->max_power_mw,
                   i->ddm_supported ? (i->ddm_ext_cal ? "ext-cal" : "int-cal") : "none",
                   i->ddm_addr_change ? " (addr-change: unsupported)" : "",
                   i->checksum_base_ok ? "ok" : "BAD", i->checksum_ext_ok ? "ok" : "BAD");
    if (!s->have_ddm) return;
    const sfp_ddm_t *d = &s->ddm;
    console_printf(c, "temp %s C  vcc %s V  bias %s mA  tx %s dBm  rx %s dBm  alarm %04x warn %04x\r\n",
                   milli(b1, sizeof b1, d->temp_mC, 1), milli(b2, sizeof b2, (int32_t)d->vcc_mV, 3),
                   milli(b3, sizeof b3, (int32_t)d->tx_bias_uA, 2),
                   milli(b4, sizeof b4, sfp_nw_to_mdbm(d->tx_power_nW), 2),
                   milli(b5, sizeof b5, sfp_nw_to_mdbm(d->rx_power_nW), 2), d->alarm_flags, d->warn_flags);
}

static void hexdump(console_t *c, const uint8_t *p, size_t n) {
    for (size_t i = 0; i < n; i += 16) {
        char line[80];
        size_t k = (size_t)snprintf(line, sizeof line, "%02x:", (unsigned)i);
        for (size_t j = 0; j < 16 && i + j < n; j++)
            k += (size_t)snprintf(line + k, sizeof line - k, " %02x", p[i + j]);
        console_printf(c, "%s\r\n", line);
    }
}

static char *next_tok(char **s) {
    while (**s == ' ') (*s)++;
    if (!**s) return NULL;
    char *t = *s;
    while (**s && **s != ' ') (*s)++;
    if (**s) *(*s)++ = '\0';
    return t;
}

void console_exec(console_t *c, char *line) {
    char *rest = line;
    char *cmd = next_tok(&rest);
    char *a1 = next_tok(&rest);
    char *a2 = next_tok(&rest);
    if (!cmd) return;

    if (!strcmp(cmd, "help") || !strcmp(cmd, "?")) {
        cmd_help(c);
    } else if (!strcmp(cmd, "version")) {
        console_printf(c, "opensfp-mgmt %d.%d %s, usb %04x:%04x, djtag v%d\r\n", MGMT_FW_VERSION_MAJOR,
                       MGMT_FW_VERSION_MINOR, c->build_id ? c->build_id : "?", MGMT_USB_VID,
                       MGMT_USB_PID, DJTAG_PROTO_VERSION);
    } else if (!strcmp(cmd, "status")) {
        cmd_status(c);
    } else if (!strcmp(cmd, "sfp") && c->sfp) {
        if (!a1) {
            cmd_sfp(c);
        } else if (!strcmp(a1, "raw") && a2 && (!strcmp(a2, "a0") || !strcmp(a2, "a2"))) {
            uint8_t buf[128];
            if (c->sfp->state == SFP_ST_ABSENT ||
                c->sfp->ops.i2c_read(c->sfp->ops.ctx, a2[1] == '0' ? SFP_I2C_ADDR_A0 : SFP_I2C_ADDR_A2,
                                     0, buf, sizeof buf))
                console_printf(c, "i2c read failed\r\n");
            else
                hexdump(c, buf, sizeof buf);
        } else if (c->safe_mode && a1) {
            console_printf(c, "refused: safe mode (watchdog resets); `reboot` to leave\r\n");
        } else if (!strcmp(a1, "tx") && a2) {
            sfp_mgmt_set_tx_disable(c->sfp, strcmp(a2, "on") != 0);
            console_printf(c, "tx %s\r\n", c->sfp->tx_disabled ? "disabled" : "enabled");
        } else if (!strcmp(a1, "rate") && a2) {
            sfp_mgmt_set_rate_policy(c->sfp, !strcmp(a2, "high") ? SFP_RATE_HIGH
                                             : !strcmp(a2, "low") ? SFP_RATE_LOW : SFP_RATE_AUTO);
            console_printf(c, "rate %s\r\n", c->sfp->rate_high ? "high" : "low");
        } else if (!strcmp(a1, "budget") && a2) {
            sfp_mgmt_set_power_budget(c->sfp, (uint16_t)strtoul(a2, NULL, 0));
            console_printf(c, "budget %u mW\r\n", c->sfp->power_budget_mw);
        } else {
            console_printf(c, "usage: sfp [raw a0|a2 | tx on|off | rate auto|low|high | budget mW]\r\n");
        }
    } else if (!strcmp(cmd, "fpga") && c->fpga) {
        if (c->safe_mode && a1 && (!strcmp(a1, "power") || !strcmp(a1, "reconfig"))) {
            console_printf(c, "refused: safe mode (watchdog resets); `reboot` to leave\r\n");
        } else if (a1 && !strcmp(a1, "power") && a2) {
            fpga_ctrl_power(c->fpga, !strcmp(a2, "on"));
        } else if (a1 && !strcmp(a1, "reconfig")) {
            if (!fpga_ctrl_reconfigure(c->fpga)) console_printf(c, "refused: fpga not powered\r\n");
        }
        console_printf(c, "fpga %s\r\n", fpga_state_name(c->fpga->state));
    } else if (!strcmp(cmd, "jtag") && c->jtag) {
        if (a1 && !strcmp(a1, "release")) jtag_core_enable(c->jtag, false);
        console_printf(c, "jtag %s, %lu kHz, %lu bits, %lu cmds, %lu errors\r\n",
                       c->jtag->enabled ? "driven" : "hi-z", (unsigned long)c->jtag->khz,
                       (unsigned long)c->jtag->bits_shifted, c->djtag ? (unsigned long)c->djtag->commands : 0ul,
                       c->djtag ? (unsigned long)c->djtag->errors : 0ul);
    } else if ((!strcmp(cmd, "reg") || !strcmp(cmd, "regw")) && c->link && a1) {
        if (c->link_available && !c->link_available(c->ctx)) {
            console_printf(c, "uart bridge in use by host\r\n");
            return;
        }
        uint32_t addr = (uint32_t)strtoul(a1, NULL, 0);
        if (cmd[3] == 'w') {
            uint32_t v = a2 ? (uint32_t)strtoul(a2, NULL, 0) : 0;
            fpga_link_write(c->link, addr, &v, 1);
            console_printf(c, "0x%08lx <= 0x%08lx\r\n", (unsigned long)addr, (unsigned long)v);
        } else {
            uint32_t w[16];
            unsigned cnt = a2 ? (unsigned)strtoul(a2, NULL, 0) : 1u;
            if (cnt < 1 || cnt > 16) cnt = 1;
            if (fpga_link_read(c->link, addr, w, (uint8_t)cnt)) {
                console_printf(c, "timeout\r\n");
                return;
            }
            for (unsigned i = 0; i < cnt; i++)
                console_printf(c, "0x%08lx: 0x%08lx\r\n", (unsigned long)(addr + 4 * i), (unsigned long)w[i]);
        }
    } else if (!strcmp(cmd, "log")) {
        c->replay_log = true;
    } else if (!strcmp(cmd, "reboot")) {
        c->pending_reboot = MGMT_REBOOT_APP;
    } else if (!strcmp(cmd, "bootsel")) {
        c->pending_reboot = MGMT_REBOOT_BOOTSEL;
    } else {
        console_printf(c, "unknown command '%s' (try help)\r\n", cmd);
    }
}

void console_input(console_t *c, const char *data, size_t len) {
    for (size_t i = 0; i < len; i++) {
        char ch = data[i];
        if (ch == '\r' || ch == '\n') {
            if (ch == '\n' && i > 0 && data[i - 1] == '\r') continue;
            console_printf(c, "\r\n");
            c->line[c->n] = '\0';
            console_exec(c, c->line);
            c->n = 0;
            console_printf(c, "> ");
        } else if (ch == 0x08 || ch == 0x7F) {
            if (c->n) { c->n--; console_printf(c, "\b \b"); }
        } else if (ch == 0x03) {   /* ^C */
            c->n = 0;
            console_printf(c, "^C\r\n> ");
        } else if (ch >= 0x20 && ch < 0x7F && c->n < sizeof(c->line) - 1) {
            c->line[c->n++] = ch;
            if (c->write) c->write(c->ctx, &ch, 1);
        }
    }
}
