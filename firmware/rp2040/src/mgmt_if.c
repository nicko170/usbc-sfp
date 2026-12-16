/* OpenSFP-USB rev2 — management interface dispatcher. See mgmt_if.h / mgmt_proto.h.
 * MIT License
 */
#include "mgmt_if.h"
#include "fw_config.h"
#include "flash_layout.h"
#include "mgmt_proto.h"
#include <string.h>

void mgmt_if_init(mgmt_if_t *m) {
    memset(m, 0, sizeof(*m));
    frame_rx_init(&m->rx);
}

/* response payload is built in place at tx + FRAME_HDR_LEN */
#define RESP(m) ((m)->tx + FRAME_HDR_LEN)
#define RESP_MAX FRAME_MAX_PAYLOAD

static void send(mgmt_if_t *m, const frame_t *req, uint8_t status, uint16_t len) {
    if (status != MGMT_ST_OK) { m->errors++; len = 0; }
    size_t n = frame_encode(m->tx, sizeof(m->tx), (uint8_t)(req->cmd | FRAME_RESP_FLAG), req->seq,
                            status, RESP(m), len);
    if (n && m->out) m->out(m->out_ctx, m->tx, n);
}

static void copy_str(char *dst, const char *src, size_t n) {
    memset(dst, 0, n);
    for (size_t i = 0; src && i < n && src[i]; i++) dst[i] = src[i];   /* NUL padded, unterminated if full */
}

static uint8_t do_info(mgmt_if_t *m, uint16_t *len) {
    mgmt_info_t info;
    memset(&info, 0, sizeof(info));
    info.magic = MGMT_INFO_MAGIC;
    info.fw_version = MGMT_FW_VERSION;
    info.proto_version = MGMT_PROTO_VERSION;
    info.max_payload = FRAME_MAX_PAYLOAD;
    info.djtag_version = m->djtag_version;
    /* reserved: bit 0 = safe mode (Task 8), bit 1 = multiboot layout (golden @0, update @0x800000) */
    info.reserved = (uint8_t)((m->safe_mode ? 1u : 0u) | (FLASH_LAYOUT.update_addr != 0 ? 2u : 0u));
    copy_str(info.build, m->build_id, sizeof(info.build));
    memcpy(RESP(m), &info, sizeof(info));
    *len = sizeof(info);
    return MGMT_ST_OK;
}

static uint8_t do_fpga_status(mgmt_if_t *m, uint16_t *len) {
    if (!m->fpga) return MGMT_ST_UNSUPPORTED;
    mgmt_fpga_status_t s;
    memset(&s, 0, sizeof(s));
    s.state = (uint8_t)m->fpga->state;
    s.done = m->fpga_done ? m->fpga_done(m->out_ctx) : 0;
    s.ready = m->fpga_ready ? m->fpga_ready(m->out_ctx) : 0;
    s.flash_owned = m->fpga->flash_owned;
    s.configs_ok = m->fpga->configs_ok;
    s.config_failures = m->fpga->config_failures;
    s.power_faults = m->fpga->power_faults;
    s.last_config_ms = m->fpga->last_config_ms;
    memcpy(RESP(m), &s, sizeof(s));
    *len = sizeof(s);
    return MGMT_ST_OK;
}

static uint8_t do_sfp_status(mgmt_if_t *m, uint16_t *len) {
    const sfp_mgmt_t *sf = m->sfp;
    if (!sf) return MGMT_ST_UNSUPPORTED;
    mgmt_sfp_status_t s;
    memset(&s, 0, sizeof(s));
    s.state = (uint8_t)sf->state;
    s.flags = (uint8_t)((sf->have_info ? MGMT_SFP_F_INFO : 0) | (sf->have_ddm ? MGMT_SFP_F_DDM : 0) |
                        (sf->tx_disabled ? MGMT_SFP_F_TX_DISABLED : 0) |
                        (sf->power_denied ? MGMT_SFP_F_POWER_DENIED : 0) |
                        (sf->pin_rx_los ? MGMT_SFP_F_RX_LOS : 0) |
                        (sf->pin_tx_fault ? MGMT_SFP_F_TX_FAULT : 0) |
                        (sf->rate_high ? MGMT_SFP_F_RATE_HIGH : 0) |
                        (sf->have_info && sf->info.is_10g ? MGMT_SFP_F_10G : 0));
    if (sf->have_info) {
        s.power_level = sf->info.power_level;
        s.connector = sf->info.connector_type;
        s.wavelength_nm = sf->info.wavelength_nm;
        s.br_nominal_mbd = sf->info.br_nominal_mbd;
        memcpy(s.vendor, sf->info.vendor_name, 16);
        memcpy(s.part, sf->info.vendor_pn, 16);
        memcpy(s.serial, sf->info.vendor_sn, 16);
        memcpy(s.rev, sf->info.vendor_rev, 4);
    }
    if (sf->have_ddm) {
        s.temp_mC = sf->ddm.temp_mC;
        s.vcc_mV = sf->ddm.vcc_mV;
        s.tx_bias_uA = sf->ddm.tx_bias_uA;
        s.tx_power_nW = sf->ddm.tx_power_nW;
        s.rx_power_nW = sf->ddm.rx_power_nW;
        s.alarm_flags = sf->ddm.alarm_flags;
        s.warn_flags = sf->ddm.warn_flags;
    }
    s.insertions = sf->insertions;
    s.i2c_errors = sf->i2c_errors;
    memcpy(RESP(m), &s, sizeof(s));
    *len = sizeof(s);
    return MGMT_ST_OK;
}

static uint8_t do_power_status(mgmt_if_t *m, uint16_t *len) {
    if (!m->power) return MGMT_ST_UNSUPPORTED;
    mgmt_power_status_t s;
    memset(&s, 0, sizeof(s));
    s.cc1_mV = m->power->cc1_mV;
    s.cc2_mV = m->power->cc2_mV;
    s.advert = (uint8_t)m->power->advert;
    s.orient = (uint8_t)m->power->orient;
    s.host_budget_mw = m->power->host_budget_mw;
    s.sfp_budget_mw = m->power->sfp_budget_mw;
    s.usb_u0 = m->power->link_u0 ? 1 : 0;
    if (m->sfp) {
        s.sfp_deny = (uint8_t)m->sfp->deny;
        s.module_max_mw = m->sfp->have_info ? m->sfp->info.max_power_mw : 0;
    }
    wr_le16(RESP(m) + 0, s.cc1_mV);
    wr_le16(RESP(m) + 2, s.cc2_mV);
    RESP(m)[4] = s.advert; RESP(m)[5] = s.orient; RESP(m)[6] = s.sfp_deny; RESP(m)[7] = s.usb_u0;
    wr_le16(RESP(m) + 8, s.host_budget_mw);
    wr_le16(RESP(m) + 10, s.sfp_budget_mw);
    wr_le16(RESP(m) + 12, s.module_max_mw);
    wr_le16(RESP(m) + 14, 0);
    *len = sizeof(s);
    return MGMT_ST_OK;
}

static uint8_t dispatch(mgmt_if_t *m, const frame_t *f, uint16_t *len) {
    const uint8_t *p = f->payload;
    const uint16_t n = f->len;
    *len = 0;
    if (m->safe_mode) {                       /* watchdog safe mode: nothing may power anything up */
        switch (f->cmd) {
        case MGMT_CMD_FLASH_ACQUIRE:
        case MGMT_CMD_FPGA_RECONFIG:
        case MGMT_CMD_SFP_CTRL:
            return MGMT_ST_BUSY;
        case MGMT_CMD_FPGA_POWER:
            if (n == 1 && p[0]) return MGMT_ST_BUSY;
            break;
        default:
            break;
        }
    }
    switch (f->cmd) {
    case MGMT_CMD_INFO:
        return do_info(m, len);

    case MGMT_CMD_REBOOT:
        if (n != 1 || p[0] > 1) return MGMT_ST_BAD_ARG;
        m->pending_reboot = p[0] ? MGMT_REBOOT_BOOTSEL : MGMT_REBOOT_APP;
        return MGMT_ST_OK;

    case MGMT_CMD_FLASH_ACQUIRE: {
        if (!m->flash) return MGMT_ST_UNSUPPORTED;
        if (n > 1) return MGMT_ST_BAD_LEN;     /* flags are optional (absent = 0) */
        mgmt_flash_info_t fi;
        uint8_t st = flash_update_acquire2(m->flash, n ? p[0] : 0, fi.jedec, &fi.sr1, &fi.size);
        if (st == MGMT_ST_OK) { memcpy(RESP(m), &fi, sizeof(fi)); *len = sizeof(fi); }
        return st;
    }
    case MGMT_CMD_FLASH_RELEASE:
        if (!m->flash) return MGMT_ST_UNSUPPORTED;
        if (n != 1) return MGMT_ST_BAD_LEN;
        return flash_update_release(m->flash, p[0] != 0);
    case MGMT_CMD_FLASH_ERASE:
        if (!m->flash) return MGMT_ST_UNSUPPORTED;
        if (n != 8) return MGMT_ST_BAD_LEN;
        return flash_update_erase(m->flash, rd_le32(p), rd_le32(p + 4));
    case MGMT_CMD_FLASH_WRITE:
        if (!m->flash) return MGMT_ST_UNSUPPORTED;
        if (n < 5) return MGMT_ST_BAD_LEN;
        return flash_update_write(m->flash, rd_le32(p), p + 4, (uint32_t)n - 4u);
    case MGMT_CMD_FLASH_READ: {
        if (!m->flash) return MGMT_ST_UNSUPPORTED;
        if (n != 6) return MGMT_ST_BAD_LEN;
        uint16_t want = rd_le16(p + 4);
        if (want == 0 || want > RESP_MAX) return MGMT_ST_BAD_ARG;
        uint8_t st = flash_update_read(m->flash, rd_le32(p), RESP(m), want);
        if (st == MGMT_ST_OK) *len = want;
        return st;
    }
    case MGMT_CMD_FLASH_CRC32: {
        if (!m->flash) return MGMT_ST_UNSUPPORTED;
        if (n != 8) return MGMT_ST_BAD_LEN;
        uint32_t crc = 0;
        uint8_t st = flash_update_crc32(m->flash, rd_le32(p), rd_le32(p + 4), &crc);
        if (st == MGMT_ST_OK) { wr_le32(RESP(m), crc); *len = 4; }
        return st;
    }

    case MGMT_CMD_IMAGE_COMMIT:
        if (!m->flash) return MGMT_ST_UNSUPPORTED;
        if (n != 16) return MGMT_ST_BAD_LEN;
        return flash_update_commit(m->flash, rd_le32(p), rd_le32(p + 4), rd_le32(p + 8), rd_le32(p + 12));
    case MGMT_CMD_IMAGE_INFO: {
        if (!m->flash) return MGMT_ST_UNSUPPORTED;
        if (n) return MGMT_ST_BAD_LEN;
        image_header_t h;
        bool valid = false;
        uint8_t st = flash_update_read_header(m->flash, &h, &valid);
        if (st == MGMT_ST_OK) {
            memcpy(RESP(m), &h, sizeof(h));
            RESP(m)[sizeof(h)] = valid ? 1 : 0;
            *len = sizeof(h) + 1;
        }
        return st;
    }

    case MGMT_CMD_FPGA_STATUS:
        return do_fpga_status(m, len);
    case MGMT_CMD_FPGA_RECONFIG:
        if (!m->fpga) return MGMT_ST_UNSUPPORTED;
        if (m->fpga->flash_owned || m->fpga->state == FPGA_ST_HOLD) return MGMT_ST_BUSY;
        return fpga_ctrl_reconfigure(m->fpga) ? MGMT_ST_OK : MGMT_ST_BUSY;   /* OFF/POWERING/FAULT */
    case MGMT_CMD_FPGA_POWER:
        if (!m->fpga) return MGMT_ST_UNSUPPORTED;
        if (n != 1) return MGMT_ST_BAD_LEN;
        if (!p[0] && m->flash && m->flash->acquired) return MGMT_ST_BUSY;
        fpga_ctrl_power(m->fpga, p[0] != 0);
        return MGMT_ST_OK;

    case MGMT_CMD_SFP_STATUS:
        return do_sfp_status(m, len);
    case MGMT_CMD_SFP_READ: {
        if (!m->sfp) return MGMT_ST_UNSUPPORTED;
        if (n != 3) return MGMT_ST_BAD_LEN;
        uint8_t addr = p[0], off = p[1], cnt = p[2];
        if ((addr != SFP_I2C_ADDR_A0 && addr != SFP_I2C_ADDR_A2) || cnt == 0 || cnt > 128 ||
            (unsigned)off + cnt > 256u)
            return MGMT_ST_BAD_ARG;
        if (m->sfp->state == SFP_ST_ABSENT) return MGMT_ST_NO_DEVICE;
        if (m->sfp->ops.i2c_read(m->sfp->ops.ctx, addr, off, RESP(m), cnt)) return MGMT_ST_IO;
        *len = cnt;
        return MGMT_ST_OK;
    }
    case MGMT_CMD_SFP_CTRL:
        if (!m->sfp) return MGMT_ST_UNSUPPORTED;
        if (n != 4) return MGMT_ST_BAD_LEN;
        if ((p[0] > 1 && p[0] != 0xFF) || (p[1] > SFP_RATE_HIGH && p[1] != 0xFF)) return MGMT_ST_BAD_ARG;
        if (rd_le16(p + 2)) sfp_mgmt_set_power_budget(m->sfp, rd_le16(p + 2));
        if (p[1] != 0xFF) sfp_mgmt_set_rate_policy(m->sfp, (sfp_rate_policy_t)p[1]);
        if (p[0] != 0xFF) sfp_mgmt_set_tx_disable(m->sfp, p[0] != 0);
        return MGMT_ST_OK;

    case MGMT_CMD_POWER_STATUS:
        if (n) return MGMT_ST_BAD_LEN;
        return do_power_status(m, len);

    case MGMT_CMD_FPGA_REG_READ: {
        if (!m->link) return MGMT_ST_UNSUPPORTED;
        if (n != 5) return MGMT_ST_BAD_LEN;
        uint8_t cnt = p[4];
        if (cnt == 0 || cnt > 32) return MGMT_ST_BAD_ARG;
        if (m->link_available && !m->link_available(m->out_ctx)) return MGMT_ST_BUSY;
        uint32_t w[32];
        if (fpga_link_read(m->link, rd_le32(p), w, cnt)) return MGMT_ST_TIMEOUT;
        for (uint8_t i = 0; i < cnt; i++) wr_le32(RESP(m) + 4 * i, w[i]);
        *len = (uint16_t)(4u * cnt);
        return MGMT_ST_OK;
    }
    case MGMT_CMD_FPGA_REG_WRITE: {
        if (!m->link) return MGMT_ST_UNSUPPORTED;
        if (n < 8 || (n - 4) % 4 || (n - 4) / 4 > 32) return MGMT_ST_BAD_LEN;
        if (m->link_available && !m->link_available(m->out_ctx)) return MGMT_ST_BUSY;
        uint32_t w[32];
        uint8_t cnt = (uint8_t)((n - 4) / 4);
        for (uint8_t i = 0; i < cnt; i++) w[i] = rd_le32(p + 4 + 4 * i);
        return fpga_link_write(m->link, rd_le32(p), w, cnt) ? MGMT_ST_IO : MGMT_ST_OK;
    }
    default:
        return MGMT_ST_BAD_CMD;
    }
}

static void on_frame(const frame_t *f, void *ctx) {
    mgmt_if_t *m = (mgmt_if_t *)ctx;
    if (f->cmd & FRAME_RESP_FLAG) return;   /* ignore echoed responses */
    m->requests++;
    if (m->flash) flash_update_touch(m->flash, m->now_ms);   /* any mgmt traffic keeps the hold alive */
    uint16_t len = 0;
    uint8_t st = dispatch(m, f, &len);
    send(m, f, st, len);
}

void mgmt_if_feed(mgmt_if_t *m, const uint8_t *data, size_t len, uint32_t now_ms) {
    if (m->busy) return;   /* re-entered from a yield() inside a long flash operation */
    m->busy = true;
    m->now_ms = now_ms;
    frame_rx_feed(&m->rx, data, len, now_ms, on_frame, m);
    m->busy = false;
}

void mgmt_if_tick(mgmt_if_t *m, uint32_t now_ms) { frame_rx_tick(&m->rx, now_ms); }
