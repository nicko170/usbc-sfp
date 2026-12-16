/* OpenSFP-USB rev2 — JTAG bit-shifting core. See jtag_core.h.
 * MIT License
 */
#include "jtag_core.h"
#include "jtag_port.h"
#include <string.h>

void jtag_core_init(jtag_core_t *j, uint32_t khz) {
    memset(j, 0, sizeof(*j));
    jtag_port_init();          /* pins left Hi-Z */
    jtag_core_set_khz(j, khz);
}

void jtag_core_enable(jtag_core_t *j, bool enable) {
    if (enable == j->enabled) return;
    j->enabled = enable;
    if (enable) {
        j->tck = false;        /* TMS/TDI idle high (matches the FPGA's internal pull-ups) */
        j->tms = true;
        j->tdi = true;
        jtag_port_write(j->tck, j->tms, j->tdi);
    }
    jtag_port_enable(enable);
}

void jtag_core_set_khz(jtag_core_t *j, uint32_t khz) {
    if (khz == 0) khz = 1;
    j->khz = khz;
    j->half_period = jtag_port_khz_to_delay(khz);
}

void jtag_core_xfer(jtag_core_t *j, const uint8_t *tdi, uint8_t *tdo, uint32_t nbits) {
    const uint32_t hp = j->half_period;
    uint8_t in = 0;
    j->tms = false;
    for (uint32_t i = 0; i < nbits; i++) {
        uint8_t mask = (uint8_t)(0x80u >> (i & 7u));
        bool b = tdi ? (tdi[i >> 3] & mask) != 0 : j->tdi;
        jtag_port_write(false, false, b);
        jtag_port_delay(hp);
        jtag_port_write(true, false, b);
        if (jtag_port_read_tdo()) in |= mask;
        jtag_port_delay(hp);
        if ((i & 7u) == 7u || i + 1 == nbits) {
            if (tdo) tdo[i >> 3] = in;
            in = 0;
        }
        j->tdi = b;
    }
    if (nbits) {
        jtag_port_write(false, false, j->tdi);   /* TCK idles low */
        j->tck = false;
    }
    j->bits_shifted += nbits;
}

bool jtag_core_clk(jtag_core_t *j, bool tms, bool tdi, uint32_t n) {
    const uint32_t hp = j->half_period;
    bool tdo = jtag_port_read_tdo();
    j->tms = tms;
    j->tdi = tdi;
    while (n--) {
        jtag_port_write(false, tms, tdi);
        jtag_port_delay(hp);
        jtag_port_write(true, tms, tdi);
        tdo = jtag_port_read_tdo();
        jtag_port_delay(hp);
    }
    jtag_port_write(false, tms, tdi);
    j->tck = false;
    return tdo;
}

void jtag_core_setsig(jtag_core_t *j, uint8_t mask, uint8_t value) {
    if (mask & DJ_SIG_TCK) j->tck = (value & DJ_SIG_TCK) != 0;
    if (mask & DJ_SIG_TMS) j->tms = (value & DJ_SIG_TMS) != 0;
    if (mask & DJ_SIG_TDI) j->tdi = (value & DJ_SIG_TDI) != 0;
    /* TRST/SRST: not wired on this board (GW5A has no TRST; use RECONFIG_N via fpga_ctrl). */
    jtag_port_write(j->tck, j->tms, j->tdi);
    jtag_port_delay(j->half_period);
}

uint8_t jtag_core_getsig(jtag_core_t *j) {
    uint8_t s = 0;
    if (j->tck) s |= DJ_SIG_TCK;
    if (j->tms) s |= DJ_SIG_TMS;
    if (j->tdi) s |= DJ_SIG_TDI;
    if (jtag_port_read_tdo()) s |= DJ_SIG_TDO;
    return s;
}
