/* OpenSFP-USB — Texas Instruments TLK10232 Dual-Channel 10GbE XAUI-to-SFI PHY Driver
 * Implements public datasheet (SLLSEE1) IEEE 802.3 Clause 45 initialization for:
 *   - 10GBASE-R SFI (10.3125 Gbps) <-> 4-lane XAUI (4 x 3.125 Gbps) with adaptive EDC
 *   - 1000BASE-X (1.25 Gbps) SFP optical fallback
 *   - Deep Line/System Loopback diagnostic mode
 * Reference clock: 156.25 MHz LVDS on REFCLK0 (SiTime SiT9121 + TI CDCLVD1204).
 * MIT License
 */

#include "opensfp_fw.h"

int tlk10232_init(const opensfp_hal_t *hal, uint8_t prtad, tlk_mode_t mode) {
    if (!hal || !hal->mdio_write || !hal->mdio_read) return -1;

    /* 1. Soft reset channel via Vendor MMD 0x1E Reg 0x0000 (GLOBAL_CONTROL_1) */
    if (hal->mdio_write(prtad, TLK_MMD_VENDOR, TLK_REG_GLOBAL_CTRL_1, 0x8610u) != 0) return -2;
    if (hal->delay_ms) hal->delay_ms(5);
    if (hal->mdio_write(prtad, TLK_MMD_VENDOR, TLK_REG_GLOBAL_CTRL_1, 0x0610u) != 0) return -3;

    /* 2. Configure 156.25 MHz Reference Clock Selection (MMD 0x1E Reg 0x001D) */
    if (hal->mdio_write(prtad, TLK_MMD_VENDOR, TLK_REG_CLK_CTRL, 0x0000u) != 0) return -4;

    if (mode == TLK_MODE_10GBASE_R || mode == TLK_MODE_DEEP_LOOPBACK) {
        /* 3a. Disable 10GBASE-KR Auto-Negotiation (SFP+ optics use fixed 10GBASE-R SFI) */
        if (hal->mdio_write(prtad, TLK_MMD_AN, 0x0000u, 0x2000u) != 0) return -5;
        /* 3b. Enable 10GBASE-R mode + XAUI 4-lane LS interface + adaptive EDC on HS RX */
        uint16_t ch_ctrl1 = (mode == TLK_MODE_DEEP_LOOPBACK) ? 0x0B01u : 0x0B00u;
        if (hal->mdio_write(prtad, TLK_MMD_VENDOR, TLK_REG_CHANNEL_CTRL_1, ch_ctrl1) != 0) return -6;
        /* HS SERDES: 10.3125G (156.25MHz * 33x DDR), adaptive DFE/EDC enabled */
        if (hal->mdio_write(prtad, TLK_MMD_VENDOR, TLK_REG_HS_SERDES_CTRL1, 0x2848u) != 0) return -7;
        if (hal->mdio_write(prtad, TLK_MMD_VENDOR, TLK_REG_HS_SERDES_CTRL2, 0x3500u) != 0) return -8;
        /* LS SERDES: 3.125G XAUI (156.25MHz * 10x DDR) */
        if (hal->mdio_write(prtad, TLK_MMD_VENDOR, TLK_REG_LS_SERDES_CTRL1, 0x1208u) != 0) return -9;
    } else {
        /* 3c. 1000BASE-X 1.25 Gbps SFP Optical Mode (1:1 SERDES passthrough) */
        if (hal->mdio_write(prtad, TLK_MMD_AN, 0x0000u, 0x1000u) != 0) return -5;
        if (hal->mdio_write(prtad, TLK_MMD_VENDOR, TLK_REG_CHANNEL_CTRL_1, 0x0300u) != 0) return -6;
        if (hal->mdio_write(prtad, TLK_MMD_VENDOR, TLK_REG_HS_SERDES_CTRL1, 0x1814u) != 0) return -7;
        if (hal->mdio_write(prtad, TLK_MMD_VENDOR, TLK_REG_LS_SERDES_CTRL1, 0x1004u) != 0) return -9;
    }

    /* 4. Datapath reset pulse to lock HS & LS PLLs cleanly */
    if (hal->mdio_write(prtad, TLK_MMD_VENDOR, 0x000Eu, 0x0008u) != 0) return -10;
    if (hal->delay_ms) hal->delay_ms(2);
    if (hal->mdio_write(prtad, TLK_MMD_VENDOR, 0x000Eu, 0x0000u) != 0) return -11;

    return 0;
}

int tlk10232_get_link_up(const opensfp_hal_t *hal, uint8_t prtad, bool *link_up) {
    if (!hal || !hal->mdio_read || !link_up) return -1;
    uint16_t status = 0;
    /* Read twice (IEEE 802.3 latch-low link status bit in PCS Status 1, MMD 0x03 Reg 0x0001) */
    if (hal->mdio_read(prtad, TLK_MMD_PCS, 0x0001u, &status) != 0) return -2;
    if (hal->mdio_read(prtad, TLK_MMD_PCS, 0x0001u, &status) != 0) return -3;
    *link_up = ((status & (1u << 2)) != 0u);
    return 0;
}
