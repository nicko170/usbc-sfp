/* OpenSFP-USB rev2 — RP2040 hardware glue for the portable modules. All pin numbers come from
 * include/board_pins.h; signals set to BOARD_PIN_NONE degrade to safe constants.
 * MIT License
 */
#include "hal_rp2040.h"
#include "board_pins.h"
#include "hardware/adc.h"
#include "hardware/gpio.h"
#include "hardware/i2c.h"
#include "hardware/spi.h"
#include "hardware/uart.h"
#include "hardware/watchdog.h"
#include "pico/bootrom.h"
#include "pico/stdlib.h"

#define SFP_I2C        i2c0
#define FLASH_SPI      spi1
#define FPGA_UART      uart0
#define I2C_TIMEOUT_US 50000u

/* ---- generic helpers ---- */
static void out_init(int pin, bool level) {
    if (pin < 0) return;
    gpio_init((uint)pin);
    gpio_put((uint)pin, level);
    gpio_set_dir((uint)pin, GPIO_OUT);
}

static void in_init(int pin, bool pull_up) {
    if (pin < 0) return;
    gpio_init((uint)pin);
    gpio_set_dir((uint)pin, GPIO_IN);
    if (pull_up) gpio_pull_up((uint)pin); else gpio_disable_pulls((uint)pin);
}

/* open-drain emulation: low = output 0, release = input (external pull-up) */
static void od_set(int pin, bool low) {
    if (pin < 0) return;
    gpio_put((uint)pin, 0);
    gpio_set_dir((uint)pin, low ? GPIO_OUT : GPIO_IN);
}

static bool rd(int pin, bool dflt) { return pin < 0 ? dflt : gpio_get((uint)pin); }

static bool rail_up[HAL_FPGA_RAILS];
static bool flash_requested, jtag_requested;

uint32_t hal_millis(void) { return to_ms_since_boot(get_absolute_time()); }

static uint32_t ms_cb(void *ctx) { (void)ctx; return hal_millis(); }

void hal_init(void) {
    rail_up[0] = rail_up[1] = false;
    flash_requested = jtag_requested = false;
    /* SFP: fail safe first — laser off, rate low, cage power off. TX_DISABLE stays Hi-Z (laser off via the
     * board's 4.7k pull-up to 3V3_SFP) until the module is admitted. */
    in_init(PIN_SFP_TX_DISABLE, false);
    out_init(PIN_SFP_RS0, false);
    out_init(PIN_SFP_RS1, false);
    out_init(PIN_PWR_EN_SFP, false);
    in_init(PIN_SFP_MOD_ABS, true);
    in_init(PIN_SFP_TX_FAULT, false);
    in_init(PIN_SFP_RX_LOS, false);
    i2c_init(SFP_I2C, SFP_I2C_HZ);
    gpio_set_function(PIN_SFP_SDA, GPIO_FUNC_I2C);
    gpio_set_function(PIN_SFP_SCL, GPIO_FUNC_I2C);   /* external 4.7k pull-ups */

    /* FPGA power + config: rails off, config pins released */
    out_init(PIN_PWR_EN_AUX, false);
    out_init(PIN_PWR_EN_CORE, false);
    in_init(PIN_PWR_PG, false);
    in_init(PIN_FPGA_DONE, false);
    in_init(PIN_FPGA_RECONFIG_N, false);
    in_init(PIN_FPGA_READY, false);

    /* config flash bus: Hi-Z until the FPGA is held (fpga_ctrl -> flash_bus) */
    in_init(PIN_FLASH_CS_N, false);
    in_init(PIN_FLASH_SCK, false);
    in_init(PIN_FLASH_MOSI, false);
    in_init(PIN_FLASH_MISO, false);
    spi_init(FLASH_SPI, FLASH_SPI_HZ);
    spi_set_format(FLASH_SPI, 8, SPI_CPOL_0, SPI_CPHA_0, SPI_MSB_FIRST);

    /* FPGA side-channel UART */
    uart_init(FPGA_UART, FPGA_UART_BAUD);
    uart_set_fifo_enabled(FPGA_UART, true);
    in_init(PIN_FPGA_UART_TX, false);                 /* UART function once the FPGA is powered */
    gpio_set_function(PIN_FPGA_UART_RX, GPIO_FUNC_UART);
    in_init(PIN_FPGA_IRQ_N, true);

    out_init(PIN_LED_STATUS, false);
    out_init(PIN_LED_LINK, false);
    in_init(PIN_USB_LANE_SEL, false);   /* Hi-Z until the FPGA rails are up (C3) */

    adc_init();
    adc_gpio_init(PIN_USB_CC1_SENSE);
    adc_gpio_init(PIN_USB_CC2_SENSE);
    if (PIN_VBUS_SENSE >= 26) adc_gpio_init(PIN_VBUS_SENSE);
}

/* ---- FPGA-facing outputs (C3): driven only while BOTH FPGA rails are on, so nothing back-powers an
 * unpowered FPGA; the flash lines only inside the AUX-on / CORE-off window (DS981 Table 3-10 hot-socket
 * Hi-Z). Rail state is tracked here because every rail change goes through fpga_rail(). */
static bool fpga_io_live(void)     { return rail_up[0] && rail_up[1]; }
static bool flash_window_open(void) { return rail_up[0] && !rail_up[1]; }

static bool lane_sel_level;
static void lane_sel_apply(void) {
    if (PIN_USB_LANE_SEL < 0) return;
    if (fpga_io_live()) {
        gpio_put((uint)PIN_USB_LANE_SEL, lane_sel_level);
        gpio_set_dir((uint)PIN_USB_LANE_SEL, GPIO_OUT);
    } else {
        in_init(PIN_USB_LANE_SEL, false);
    }
}
void hal_set_lane_sel(bool lane1) {
    lane_sel_level = lane1;
    lane_sel_apply();
}
static void fpga_pre_release(void *ctx) { (void)ctx; lane_sel_apply(); }   /* re-assert */

#define JTAG_OUT_MASK ((1u << PIN_JTAG_TCK) | (1u << PIN_JTAG_TMS) | (1u << PIN_JTAG_TDI))
static void jtag_apply(void) {
    if (jtag_requested && fpga_io_live()) gpio_set_dir_out_masked(JTAG_OUT_MASK);
    else gpio_set_dir_in_masked(JTAG_OUT_MASK);
}
void hal_jtag_oe(bool en) { jtag_requested = en; jtag_apply(); }

static void flash_pins_apply(void) {
    if (flash_requested && flash_window_open()) {
        gpio_put(PIN_FLASH_CS_N, 1);
        gpio_set_dir(PIN_FLASH_CS_N, GPIO_OUT);
        gpio_set_function(PIN_FLASH_SCK, GPIO_FUNC_SPI);
        gpio_set_function(PIN_FLASH_MOSI, GPIO_FUNC_SPI);
        gpio_set_function(PIN_FLASH_MISO, GPIO_FUNC_SPI);
    } else {
        in_init(PIN_FLASH_SCK, false);
        in_init(PIN_FLASH_MOSI, false);
        in_init(PIN_FLASH_MISO, false);
        in_init(PIN_FLASH_CS_N, false);
    }
}

static void uart_tx_apply(void) {
    if (fpga_io_live()) gpio_set_function(PIN_FPGA_UART_TX, GPIO_FUNC_UART);
    else in_init(PIN_FPGA_UART_TX, false);
}

uint32_t hal_vbus_mv(void) {
    if (PIN_VBUS_SENSE < 26) return 0;
    adc_select_input(PIN_VBUS_SENSE - 26);
    uint32_t raw = adc_read();                    /* 12 bit, 3.3 V ref */
    return raw * 3300u / 4096u * 147u / 47u;      /* 100k/47k divider */
}

uint16_t hal_cc_mV(int pin) {
    if (pin < 26 || pin > 29) return 0;
    adc_select_input((uint)(pin - 26));
    return (uint16_t)((uint32_t)adc_read() * 3300u / 4096u);   /* CC <= 2.04 V: no divider */
}

void hal_led(unsigned which, bool on) {
    int pin = which ? PIN_LED_LINK : PIN_LED_STATUS;
    if (pin >= 0) gpio_put((uint)pin, on);
}

void hal_reboot(bool bootsel) {
    if (bootsel) rom_reset_usb_boot_extra(PIN_LED_STATUS, 0, false);   /* LED = BOOTSEL activity */
    watchdog_reboot(0, 0, 10);
    for (;;) tight_loop_contents();
}

reset_reason_t hal_reset_reason(void) {
    if (watchdog_enable_caused_reboot()) return RST_WATCHDOG;   /* timer expired: the loop hung */
    if (watchdog_caused_reboot()) return RST_SOFT;              /* watchdog_reboot(): REBOOT 0 etc. */
    return RST_POWER_ON;
}
void hal_watchdog_start(uint32_t timeout_ms) { watchdog_enable(timeout_ms, true); }
void hal_watchdog_feed(void) { watchdog_update(); }
uint32_t hal_scratch_read(unsigned idx) { return watchdog_hw->scratch[idx]; }
void hal_scratch_write(unsigned idx, uint32_t v) { watchdog_hw->scratch[idx] = v; }

void hal_fpga_uart_set_baud(uint32_t baud) { uart_set_baudrate(FPGA_UART, baud); }


/* ---- SFP ---- */
static int sfp_i2c_read(void *ctx, uint8_t addr7, uint8_t off, uint8_t *buf, size_t len) {
    (void)ctx;
    absolute_time_t t = make_timeout_time_us(I2C_TIMEOUT_US);
    if (i2c_write_blocking_until(SFP_I2C, addr7, &off, 1, true, t) != 1) return -1;
    t = make_timeout_time_us(I2C_TIMEOUT_US);
    return i2c_read_blocking_until(SFP_I2C, addr7, buf, len, false, t) == (int)len ? 0 : -1;
}

static int sfp_i2c_write(void *ctx, uint8_t addr7, uint8_t off, const uint8_t *buf, size_t len) {
    (void)ctx;
    uint8_t tmp[1 + 8];
    if (len > 8) return -1;   /* SFF-8472 writes here are single control bytes */
    tmp[0] = off;
    for (size_t i = 0; i < len; i++) tmp[1 + i] = buf[i];
    absolute_time_t t = make_timeout_time_us(I2C_TIMEOUT_US);
    return i2c_write_blocking_until(SFP_I2C, addr7, tmp, 1 + len, false, t) == (int)(1 + len) ? 0 : -1;
}

static bool sfp_mod_abs(void *ctx)  { (void)ctx; return rd(PIN_SFP_MOD_ABS, true); }
static bool sfp_tx_fault(void *ctx) { (void)ctx; return rd(PIN_SFP_TX_FAULT, false); }
static bool sfp_rx_los(void *ctx)   { (void)ctx; return rd(PIN_SFP_RX_LOS, true); }
/* 4.7k pull-up to 3V3_SFP on the board: disable = Hi-Z (the pull-up asserts TX_DISABLE), enable = drive low. */
static void sfp_tx_dis(void *ctx, bool d) {
    (void)ctx;
    if (PIN_SFP_TX_DISABLE < 0) return;
    if (d) {
        in_init(PIN_SFP_TX_DISABLE, false);
    } else {
        gpio_put((uint)PIN_SFP_TX_DISABLE, 0);
        gpio_set_dir((uint)PIN_SFP_TX_DISABLE, GPIO_OUT);
    }
}
static void sfp_rs(void *ctx, bool rs0, bool rs1) {
    (void)ctx;
    if (PIN_SFP_RS0 >= 0) gpio_put(PIN_SFP_RS0, rs0);
    if (PIN_SFP_RS1 >= 0) gpio_put(PIN_SFP_RS1, rs1);
}
static void sfp_power(void *ctx, bool on) { (void)ctx; if (PIN_PWR_EN_SFP >= 0) gpio_put(PIN_PWR_EN_SFP, on); }

const sfp_mgmt_ops_t hal_sfp_ops = {
    .ctx = NULL, .i2c_read = sfp_i2c_read, .i2c_write = sfp_i2c_write, .mod_abs = sfp_mod_abs,
    .tx_fault = sfp_tx_fault, .rx_los = sfp_rx_los, .set_tx_disable = sfp_tx_dis,
    .set_rate_select = sfp_rs, .set_power = (PIN_PWR_EN_SFP >= 0) ? sfp_power : NULL,
};

/* ---- FPGA power/config ---- */
static void fpga_rail(void *ctx, unsigned rail, bool on) {
    (void)ctx;
    int pin = rail == 0 ? PIN_PWR_EN_AUX : PIN_PWR_EN_CORE;
    if (rail >= HAL_FPGA_RAILS) return;
    if (!on) {                 /* outputs go Hi-Z BEFORE a rail drops (no back-powering) ... */
        rail_up[rail] = false;
        lane_sel_apply(); jtag_apply(); uart_tx_apply(); flash_pins_apply();
    }
    if (pin >= 0) gpio_put((uint)pin, on);
    if (on) {                  /* ... and are driven only after the rails are up */
        rail_up[rail] = true;
        lane_sel_apply(); jtag_apply(); uart_tx_apply(); flash_pins_apply();
    }
}
bool hal_power_good(void *ctx) { (void)ctx; return rd(PIN_PWR_PG, true); }
bool hal_fpga_done(void *ctx)  { (void)ctx; return rd(PIN_FPGA_DONE, false); }
bool hal_fpga_ready(void *ctx) { (void)ctx; return rd(PIN_FPGA_READY, false); }
static void fpga_reconfig_low(void *ctx, bool low) { (void)ctx; od_set(PIN_FPGA_RECONFIG_N, low); }
static void fpga_ready_low(void *ctx, bool low)    { (void)ctx; od_set(PIN_FPGA_READY, low); }

/* Only inside the AUX-on / CORE-off window; otherwise the request is remembered but the pins stay Hi-Z. */
static void fpga_flash_bus(void *ctx, bool own) {
    (void)ctx;
    flash_requested = own;
    flash_pins_apply();
}

const uint16_t hal_fpga_rail_settle_ms[HAL_FPGA_RAILS] = { 5, 5 };

const fpga_ctrl_ops_t hal_fpga_ops = {
    .ctx = NULL, .set_rail = fpga_rail, .power_good = (PIN_PWR_PG >= 0) ? hal_power_good : NULL,
    .reconfig_n_low = fpga_reconfig_low, .ready_low = fpga_ready_low, .done = hal_fpga_done,
    .ready = hal_fpga_ready, .flash_bus = fpga_flash_bus, .pre_release = fpga_pre_release,
};

/* ---- config flash SPI ---- */
static void nor_cs(void *ctx, bool asserted) { (void)ctx; gpio_put(PIN_FLASH_CS_N, !asserted); }
static void nor_xfer(void *ctx, const uint8_t *tx, uint8_t *rx, size_t n) {
    (void)ctx;
    if (tx && rx) spi_write_read_blocking(FLASH_SPI, tx, rx, n);
    else if (tx)  spi_write_blocking(FLASH_SPI, tx, n);
    else if (rx)  spi_read_blocking(FLASH_SPI, 0xFF, rx, n);
}
static void nor_delay(void *ctx, uint32_t us) { (void)ctx; busy_wait_us_32(us); }

const spi_nor_ops_t hal_nor_ops = {
    .ctx = NULL, .cs = nor_cs, .xfer = nor_xfer, .millis = ms_cb, .yield = NULL, .delay_us = nor_delay,
};

/* ---- FPGA UARTBone link ---- */
static void link_write(void *ctx, const uint8_t *buf, size_t len) { (void)ctx; uart_write_blocking(FPGA_UART, buf, len); }
static size_t link_read(void *ctx, uint8_t *buf, size_t len) {
    (void)ctx;
    size_t n = 0;
    while (n < len && uart_is_readable(FPGA_UART)) buf[n++] = (uint8_t)uart_getc(FPGA_UART);
    return n;
}

const fpga_link_ops_t hal_link_ops = {
    .ctx = NULL, .write = link_write, .read = link_read, .millis = ms_cb, .yield = NULL,
};
