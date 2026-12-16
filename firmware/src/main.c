/* OpenSFP-USB — Infineon EZ-USB FX20 (CYUSB4024-FCAXI) Bare-Metal Cortex-M4F Entry
 * Manages:
 *   - SPI Control/Status bridge to Lattice ECP5-5G FPGA
 *   - TI TLK10232 10GbE PHY initialization & link state machine
 *   - SFF-8472 SFP+ EEPROM & DDM polling
 *   - Zero-copy 1 MB HB-DMA SRAM CDC-NCM NTB-16 TX/RX rings
 * MIT License
 */

#include "opensfp_fw.h"
#include <string.h>

/* ---- FX20 Memory-Mapped Peripheral Bases (CYUSB4024 TRM) ---- */
#define FX20_SPI0_BASE       0x40610000u
#define FX20_GPIF_BASE       0x44000000u
#define FX20_USBSS_BASE      0x44100000u

#define REG32(addr)          (*(volatile uint32_t *)(addr))

/* 1 MB HB-DMA Zero-Copy Ring Buffers (placed in .hbdma @ 0x1C000000) */
__attribute__((section(".hbdma"), aligned(64)))
static uint8_t g_tx_ntb_ring[8][NCM_NTB_MAX_SIZE];

__attribute__((section(".hbdma"), aligned(64)))
static uint8_t g_rx_ntb_ring[8][NCM_NTB_MAX_SIZE];

static sfp_telemetry_t g_sfp_telem;
static volatile uint32_t g_tick_ms = 0;

/* Minimal SPI0 Master transaction to ECP5 spi_ctrl_slave (40-bit frame) */
static uint32_t fpga_spi_xfer(bool is_write, uint8_t addr, uint32_t wdata) {
    uint32_t cmd = ((uint32_t)(is_write ? 1u : 0u) << 7) | (addr & 0x7Fu);
    REG32(FX20_SPI0_BASE + 0x04u) = cmd;
    REG32(FX20_SPI0_BASE + 0x08u) = wdata;
    REG32(FX20_SPI0_BASE + 0x00u) = 0x01u; /* START */
    while (REG32(FX20_SPI0_BASE + 0x0Cu) & 0x01u) { /* wait BUSY clear */ }
    return REG32(FX20_SPI0_BASE + 0x10u);
}

static int hal_mdio_write(uint8_t prtad, uint8_t devad, uint16_t reg, uint16_t val) {
    uint32_t a = ((uint32_t)(prtad & 0x1Fu) << 21) | ((uint32_t)(devad & 0x1Fu) << 16) | reg;
    fpga_spi_xfer(true, FPGA_REG_MDIO_ADDR, a);
    fpga_spi_xfer(true, FPGA_REG_MDIO_CMD, (1u << 31) | val);
    for (uint32_t t = 0; t < 50000u; t++) {
        if ((fpga_spi_xfer(false, FPGA_REG_STATUS, 0) & FPGA_STAT_MDIO_BUSY) == 0u) return 0;
    }
    return -1;
}

static int hal_mdio_read(uint8_t prtad, uint8_t devad, uint16_t reg, uint16_t *val) {
    uint32_t a = ((uint32_t)(prtad & 0x1Fu) << 21) | ((uint32_t)(devad & 0x1Fu) << 16) | reg;
    fpga_spi_xfer(true, FPGA_REG_MDIO_ADDR, a);
    fpga_spi_xfer(true, FPGA_REG_MDIO_CMD, (1u << 30));
    for (uint32_t t = 0; t < 50000u; t++) {
        if ((fpga_spi_xfer(false, FPGA_REG_STATUS, 0) & FPGA_STAT_MDIO_BUSY) == 0u) {
            *val = (uint16_t)(fpga_spi_xfer(false, FPGA_REG_MDIO_CMD, 0) & 0xFFFFu);
            return 0;
        }
    }
    return -1;
}

static int hal_i2c_read(uint8_t dev_addr7, uint8_t reg_addr, uint8_t *val) {
    uint32_t cmd = (1u << 30) | ((uint32_t)(dev_addr7 & 0x7Fu) << 16) | ((uint32_t)reg_addr << 8);
    fpga_spi_xfer(true, FPGA_REG_I2C_CMD, cmd);
    for (uint32_t t = 0; t < 100000u; t++) {
        uint32_t st = fpga_spi_xfer(false, FPGA_REG_STATUS, 0);
        if ((st & FPGA_STAT_I2C_BUSY) == 0u) {
            if (st & FPGA_STAT_I2C_ACK_ERR) return -2;
            *val = (uint8_t)(fpga_spi_xfer(false, FPGA_REG_I2C_RDATA, 0) & 0xFFu);
            return 0;
        }
    }
    return -1;
}

static void hal_delay_ms(uint32_t ms) {
    uint32_t start = g_tick_ms;
    while ((g_tick_ms - start) < ms) {
        __asm__ volatile("nop");
    }
}

static void gpif_tx_emit_frame(const uint8_t *frame, uint16_t len, void *ctx) {
    (void)ctx;
    /* Emit 32-bit GPIF III framing header (0xA55A | len) + little-endian payload words */
    uint32_t hdr = (0xA55Au << 16) | (len & 0x3FFFu);
    REG32(FX20_GPIF_BASE + 0x20u) = hdr;
    for (uint16_t i = 0; i < len; i += 4u) {
        uint32_t w = 0;
        for (uint16_t b = 0; b < 4u && (i + b) < len; b++) {
            w |= ((uint32_t)frame[i + b]) << (b * 8u);
        }
        REG32(FX20_GPIF_BASE + 0x20u) = w;
    }
}

int main(void) {
    const opensfp_hal_t hal = {
        .mdio_write = hal_mdio_write,
        .mdio_read  = hal_mdio_read,
        .i2c_read   = hal_i2c_read,
        .delay_ms   = hal_delay_ms
    };

    /* 1. Verify Lattice ECP5-5G FPGA booted cleanly */
    uint32_t magic = fpga_spi_xfer(false, FPGA_REG_MAGIC_ID, 0);
    if (magic == FPGA_MAGIC_EXPECTED) {
        /* Enable SFP+ 10G rate select (RS0=1, RS1=1) and un-mute laser (TX_DISABLE=0) */
        fpga_spi_xfer(true, FPGA_REG_CTRL, FPGA_CTRL_SFP_RS0 | FPGA_CTRL_SFP_RS1);
        /* Initialize TI TLK10232 10GBASE-R SFI <-> XAUI PHY */
        (void)tlk10232_init(&hal, 0, TLK_MODE_10GBASE_R);
    }

    /* 2. Publish USB 3.2 Gen 2x2 CDC-NCM descriptors to USBSS controller */
    REG32(FX20_USBSS_BASE + 0x04u) = (uint32_t)(uintptr_t)opensfp_usb_dev_desc;
    REG32(FX20_USBSS_BASE + 0x08u) = (uint32_t)(uintptr_t)opensfp_usb_bos_desc;
    REG32(FX20_USBSS_BASE + 0x0Cu) = (uint32_t)(uintptr_t)opensfp_usb_cfg_desc;
    REG32(FX20_USBSS_BASE + 0x10u) = (uint32_t)opensfp_usb_cfg_desc_len;
    REG32(FX20_USBSS_BASE + 0x00u) = 0x01u; /* Enable USB 3.2 Gen 2x2 SoftConnect */

    uint16_t rx_seq = 0;
    uint32_t tx_slot = 0, rx_slot = 0;

    /* 3. Main High-Speed Forwarding & Telemetry Loop */
    for (;;) {
        /* Check USB OUT Bulk NTB-16 ready -> forward datagrams to GPIF III TX FIFO */
        uint32_t usb_rx_len = REG32(FX20_USBSS_BASE + 0x40u);
        if (usb_rx_len > 0u && usb_rx_len <= NCM_NTB_MAX_SIZE) {
            (void)ncm_parse_ntb16(g_tx_ntb_ring[tx_slot & 7u], usb_rx_len, gpif_tx_emit_frame, NULL);
            tx_slot++;
        }

        /* Batch incoming 10GbE RX frames into CDC-NCM NTB-16 super-bursts */
        uint32_t gpif_rx_words = REG32(FX20_GPIF_BASE + 0x30u);
        if (gpif_rx_words > 0u) {
            ncm_builder_t nb;
            ncm_builder_init(&nb, g_rx_ntb_ring[rx_slot & 7u], NCM_NTB_MAX_SIZE, rx_seq++);
            uint8_t eth_buf[1536];
            uint16_t elen = (gpif_rx_words * 4u > sizeof(eth_buf)) ? (uint16_t)sizeof(eth_buf) : (uint16_t)(gpif_rx_words * 4u);
            for (uint16_t i = 0; i < elen; i += 4u) {
                uint32_t w = REG32(FX20_GPIF_BASE + 0x34u);
                memcpy(&eth_buf[i], &w, 4u);
            }
            if (ncm_builder_add_frame(&nb, eth_buf, elen) == 0) {
                size_t ntb_len = ncm_builder_finish(&nb);
                REG32(FX20_USBSS_BASE + 0x44u) = (uint32_t)ntb_len;
                rx_slot++;
            }
        }

        /* Periodic SFP+ DDM refresh when module present */
        if ((g_tick_ms & 0xFFu) == 0u) {
            uint32_t st = fpga_spi_xfer(false, FPGA_REG_STATUS, 0);
            if ((st & FPGA_STAT_SFP_MOD_ABS) == 0u) {
                uint8_t a2[128];
                memset(a2, 0, sizeof(a2));
                for (uint8_t r = 96u; r <= 117u; r++) {
                    (void)hal_i2c_read(0x51u, r, &a2[r]);
                }
                sfp_parse_a2(a2, &g_sfp_telem);
            }
        }
    }
}

/* ---- Bare-Metal ARM Cortex-M4F Startup & Vector Table ---- */
extern uint32_t _estack, _sidata, _sdata, _edata, _sbss, _ebss;

void Reset_Handler(void) {
    uint32_t *src = &_sidata;
    uint32_t *dst = &_sdata;
    while (dst < &_edata) *dst++ = *src++;
    dst = &_sbss;
    while (dst < &_ebss) *dst++ = 0u;
    (void)main();
    for (;;) { __asm__ volatile("wfi"); }
}

void SysTick_Handler(void) { g_tick_ms++; }
void Default_Handler(void) { for (;;) { __asm__ volatile("wfi"); } }

__attribute__((section(".isr_vector")))
void (*const g_isr_vector[16])(void) = {
    (void (*)(void))(&_estack),
    Reset_Handler,
    Default_Handler, /* NMI */
    Default_Handler, /* HardFault */
    Default_Handler, /* MemManage */
    Default_Handler, /* BusFault */
    Default_Handler, /* UsageFault */
    0, 0, 0, 0,
    Default_Handler, /* SVCall */
    Default_Handler, /* DebugMon */
    0,
    Default_Handler, /* PendSV */
    SysTick_Handler  /* SysTick 1ms */
};
