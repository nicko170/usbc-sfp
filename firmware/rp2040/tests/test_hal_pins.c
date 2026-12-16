/* Host tests of the RP2040 HAL against a GPIO-recording mock of the pico-sdk (tests/mock_pico/).
 * Reference: C3 (amended 2026-12-16) - UG720 s4.1 / UG984 Table 3-1 / DS981 Table 3-10:
 *   - RECONFIG_N is never driven at power-up (Hi-Z, board pull-up); READY holds configuration off;
 *   - the RP2040 drives the shared config flash only with AUX on and CORE (FPGA VCC) off;
 *   - every RP2040 output facing the FPGA is Hi-Z while the FPGA rails are off (no back-powering);
 *   - SFP_TX_DISABLE (4.7k pull-up to 3V3_SFP on the board) is Hi-Z = laser off until the module is
 *     admitted, then driven low; Hi-Z again on deny, removal, fault.
 * MIT License
 */
#include "board_pins.h"
#include "hal_rp2040.h"
#include "mock_pico.h"
#include "sfp_mgmt.h"
#include "unit.h"
#include "hardware/gpio.h"
#include <string.h>

static bool aux(void)  { return mock_gpio[PIN_PWR_EN_AUX].out; }
static bool core(void) { return mock_gpio[PIN_PWR_EN_CORE].out; }

/* FPGA-facing outputs, by the supply condition under which they may be driven */
static const int LIVE_PINS[]  = { PIN_FPGA_UART_TX, PIN_JTAG_TCK, PIN_JTAG_TMS, PIN_JTAG_TDI, PIN_USB_LANE_SEL };
static const int FLASH_PINS[] = { PIN_FLASH_CS_N, PIN_FLASH_SCK, PIN_FLASH_MOSI };
#define NLIVE  (sizeof LIVE_PINS / sizeof LIVE_PINS[0])
#define NFLASH (sizeof FLASH_PINS / sizeof FLASH_PINS[0])

static int  inv_violations;
static void check_invariants(const char *where) {
    for (size_t i = 0; i < NLIVE; i++)
        if (!mock_hiz(LIVE_PINS[i]) && !(aux() && core())) {
            if (!inv_violations++) fprintf(stderr, "  [%s] GPIO%d driven with rails aux=%d core=%d\n", where, LIVE_PINS[i], aux(), core());
        }
    for (size_t i = 0; i < NFLASH; i++)
        if (!mock_hiz(FLASH_PINS[i]) && !(aux() && !core())) {
            if (!inv_violations++) fprintf(stderr, "  [%s] flash GPIO%d driven with rails aux=%d core=%d\n", where, FLASH_PINS[i], aux(), core());
        }
}

static uint32_t T;
static fpga_ctrl_t F;
static bool pg_ok, configured;

static void tick(void) {
    mock_ms = ++T;
    /* wired-AND PGOOD follows the enables; DONE follows READY release with both rails up */
    mock_gpio[PIN_PWR_PG].in = pg_ok && aux() && core();
    bool ready_released = !mock_gpio[PIN_FPGA_READY].oe;
    configured = aux() && core() && ready_released && !mock_gpio[PIN_FPGA_RECONFIG_N].oe;
    mock_gpio[PIN_FPGA_DONE].in = configured;
    fpga_ctrl_poll(&F, T);
    check_invariants("tick");
}
static void run(uint32_t ms) { while (ms--) tick(); }

static void setup(void) {
    mock_reset();
    T = 0; pg_ok = true; configured = false; inv_violations = 0;
    hal_init();
    gpio_init_mask((1u << PIN_JTAG_TCK) | (1u << PIN_JTAG_TMS) | (1u << PIN_JTAG_TDI));   /* jtag_port_init() */
    fpga_ctrl_init(&F, &hal_fpga_ops, HAL_FPGA_RAILS, hal_fpga_rail_settle_ms, T);
    check_invariants("init");
}

static void test_hal_init_all_hiz(void) {
    mock_reset();
    hal_init();
    for (size_t i = 0; i < NLIVE; i++) CHECK(mock_hiz(LIVE_PINS[i]));
    for (size_t i = 0; i < NFLASH; i++) CHECK(mock_hiz(FLASH_PINS[i]));
    CHECK(mock_hiz(PIN_FLASH_MISO));
    CHECK(mock_hiz(PIN_FPGA_RECONFIG_N));
    CHECK(mock_hiz(PIN_FPGA_READY));
    CHECK(mock_hiz(PIN_SFP_TX_DISABLE));
    CHECK(!mock_gpio[PIN_PWR_EN_AUX].out && !mock_gpio[PIN_PWR_EN_CORE].out && !mock_gpio[PIN_PWR_EN_SFP].out);
    /* the requested lane is remembered but not driven while unpowered */
    hal_set_lane_sel(true);
    CHECK(mock_hiz(PIN_USB_LANE_SEL));
}

static void test_powerup_reconfig_n_hiz_ready_held(void) {
    setup();
    hal_set_lane_sel(true);
    fpga_ctrl_power(&F, true);
    CHECK(mock_driven_level(PIN_FPGA_READY, false));          /* READY held low before any rail */
    CHECK(!aux());
    uint32_t t_release = 0;
    bool done_seen = false;
    for (int i = 0; i < 100; i++) {
        bool was_held = mock_gpio[PIN_FPGA_READY].oe;
        tick();
        CHECK(!mock_gpio[PIN_FPGA_RECONFIG_N].oe);            /* RECONFIG_N never driven, ever */
        if (was_held && !mock_gpio[PIN_FPGA_READY].oe && !t_release) t_release = T;
        if (mock_gpio[PIN_FPGA_DONE].in) done_seen = true;
    }
    CHECK(!mock_gpio[PIN_FPGA_RECONFIG_N].ever_driven);
    CHECK(t_release > 0 && done_seen);
    CHECK_EQ(F.state, FPGA_ST_RUNNING);
    /* both rails up: UART TX is the UART function, lane select is driven to the requested level */
    CHECK_EQ(mock_gpio[PIN_FPGA_UART_TX].func, MOCK_FUNC_UART);
    CHECK(mock_driven_level(PIN_USB_LANE_SEL, true));
    CHECK_EQ(inv_violations, 0);
}

static void test_reconfigure_pulses_only_reconfig_n(void) {
    setup();
    fpga_ctrl_power(&F, true);
    run(60);
    CHECK(!mock_gpio[PIN_FPGA_RECONFIG_N].ever_driven);
    CHECK(fpga_ctrl_reconfigure(&F));
    CHECK(mock_driven_level(PIN_FPGA_RECONFIG_N, false));
    run(FPGA_RECONFIG_PULSE_MS + 2);
    CHECK(mock_hiz(PIN_FPGA_RECONFIG_N));
    CHECK_EQ(inv_violations, 0);
}

static void test_flash_bus_only_with_aux_on_core_off(void) {
    setup();
    hal_set_lane_sel(true);
    fpga_ctrl_power(&F, true);
    run(60);
    hal_jtag_oe(true);                                        /* DirtyJTAG session open */
    CHECK(!mock_hiz(PIN_JTAG_TCK) && !mock_hiz(PIN_JTAG_TMS) && !mock_hiz(PIN_JTAG_TDI));
    CHECK(!fpga_ctrl_hold(&F));
    CHECK(!core() && aux());
    CHECK(mock_hiz(PIN_FLASH_SCK));                           /* not before the settle time */
    run(FPGA_HOLD_SETTLE_MS + 2);
    CHECK(fpga_ctrl_flash_owned(&F));
    for (size_t i = 0; i < NFLASH; i++) CHECK(!mock_hiz(FLASH_PINS[i]));   /* flash window: driven */
    for (size_t i = 0; i < NLIVE; i++) CHECK(mock_hiz(LIVE_PINS[i]));      /* ... everything else Hi-Z */
    CHECK(mock_driven_level(PIN_FPGA_READY, false));
    CHECK(!mock_gpio[PIN_FPGA_RECONFIG_N].ever_driven);
    run(200);
    CHECK_EQ(F.state, FPGA_ST_HOLD);
    fpga_ctrl_release(&F, true);
    for (size_t i = 0; i < NFLASH; i++) CHECK(mock_hiz(FLASH_PINS[i]));
    run(60);
    CHECK_EQ(F.state, FPGA_ST_RUNNING);
    CHECK(!mock_gpio[PIN_FPGA_RECONFIG_N].ever_driven);
    CHECK(!mock_hiz(PIN_JTAG_TCK));                           /* open JTAG session resumes with the rails */
    CHECK(mock_driven_level(PIN_USB_LANE_SEL, true));
    CHECK_EQ(inv_violations, 0);
}

static void test_flash_bus_refused_without_window(void) {
    /* the HAL itself refuses the flash bus unless AUX is on and CORE is off (belt and braces) */
    setup();
    hal_fpga_ops.flash_bus(NULL, true);                       /* both rails off */
    for (size_t i = 0; i < NFLASH; i++) CHECK(mock_hiz(FLASH_PINS[i]));
    hal_fpga_ops.set_rail(NULL, 0, true);
    hal_fpga_ops.set_rail(NULL, 1, true);
    hal_fpga_ops.flash_bus(NULL, true);                       /* both rails on: FPGA VCC up, not hot-socket */
    for (size_t i = 0; i < NFLASH; i++) CHECK(mock_hiz(FLASH_PINS[i]));
    hal_fpga_ops.set_rail(NULL, 1, false);
    hal_fpga_ops.flash_bus(NULL, true);                       /* AUX only: allowed */
    for (size_t i = 0; i < NFLASH; i++) CHECK(!mock_hiz(FLASH_PINS[i]));
    hal_fpga_ops.set_rail(NULL, 0, false);                    /* AUX drops while we own the bus */
    for (size_t i = 0; i < NFLASH; i++) CHECK(mock_hiz(FLASH_PINS[i]));
    check_invariants("refused");
    CHECK_EQ(inv_violations, 0);
}

static void test_outputs_hiz_when_rails_off(void) {
    /* power off, PG fault, and CORE-only drop all leave every FPGA-facing output Hi-Z */
    for (int how = 0; how < 3; how++) {
        setup();
        hal_set_lane_sel(true);
        fpga_ctrl_power(&F, true);
        run(60);
        hal_jtag_oe(true);
        CHECK(!mock_hiz(PIN_FPGA_UART_TX) && !mock_hiz(PIN_USB_LANE_SEL) && !mock_hiz(PIN_JTAG_TMS));
        if (how == 0) fpga_ctrl_power(&F, false);
        if (how == 1) { pg_ok = false; run(FPGA_PG_DEBOUNCE_MS + 2); CHECK_EQ(F.state, FPGA_ST_FAULT); }
        if (how == 2) { fpga_ctrl_hold(&F); run(FPGA_HOLD_SETTLE_MS + 2); }
        for (size_t i = 0; i < NLIVE; i++) CHECK(mock_hiz(LIVE_PINS[i]));
        if (how != 2) for (size_t i = 0; i < NFLASH; i++) CHECK(mock_hiz(FLASH_PINS[i]));
        CHECK_EQ(inv_violations, 0);
        if (how != 2) { CHECK(!aux() && !core()); hal_jtag_oe(true); CHECK(mock_hiz(PIN_JTAG_TCK)); }   /* enable refused */
    }
}

/* ------------------------------------------------------------------ SFP_TX_DISABLE */
static struct { bool present; uint8_t a0[256]; } cage;
static void put16(uint8_t *p, uint16_t v) { p[0] = (uint8_t)(v >> 8); p[1] = (uint8_t)v; }
static void cage_module(void) {
    memset(cage.a0, 0, sizeof cage.a0);
    uint8_t *a0 = cage.a0;
    a0[0] = 0x03; a0[2] = 0x07; a0[3] = 0x10; a0[12] = 0x67;
    memcpy(&a0[20], "ACME OPTICS     ", 16);
    memcpy(&a0[40], "SFP-10G-SR      ", 16);
    memcpy(&a0[68], "SN0001          ", 16);
    put16(&a0[60], 850);
    a0[64] = 0x00;
    uint8_t s = 0;
    for (int i = 0; i < 63; i++) s = (uint8_t)(s + a0[i]);
    a0[63] = s;
    s = 0;
    for (int i = 64; i < 95; i++) s = (uint8_t)(s + a0[i]);
    a0[95] = s;
}
static int c_read(void *c, uint8_t a, uint8_t off, uint8_t *buf, size_t len) {
    (void)c;
    if (!cage.present || !mock_gpio[PIN_PWR_EN_SFP].out || a != 0x50 || off + len > 256) return -1;
    memcpy(buf, cage.a0 + off, len);
    return 0;
}
static int c_write(void *c, uint8_t a, uint8_t off, const uint8_t *b, size_t n) { (void)c;(void)a;(void)off;(void)b;(void)n; return 0; }
static bool c_abs(void *c) { (void)c; return !cage.present; }

static sfp_mgmt_t S;
static void srun(uint32_t ms) { while (ms--) { mock_ms = ++T; sfp_mgmt_poll(&S, T); } }
static bool laser_off(void)    { return mock_hiz(PIN_SFP_TX_DISABLE); }
static bool laser_on(void)     { return mock_driven_level(PIN_SFP_TX_DISABLE, false); }

static void sfp_setup(void) {
    mock_reset();
    T = 0; memset(&cage, 0, sizeof cage); cage_module();
    hal_init();
    sfp_mgmt_ops_t ops = hal_sfp_ops;
    ops.i2c_read = c_read; ops.i2c_write = c_write; ops.mod_abs = c_abs;
    sfp_mgmt_init(&S, &ops, T);
}

static void test_tx_disable_hiz_until_admitted(void) {
    sfp_setup();
    CHECK(laser_off());                                       /* never driven high: the 4.7k pull-up holds it */
    CHECK(!mock_driven_level(PIN_SFP_TX_DISABLE, true));
    srun(50);
    CHECK(laser_off());                                       /* nothing inserted */
    cage.present = true;
    srun(100);
    CHECK(laser_off());                                       /* debouncing / identifying: still Hi-Z */
    srun(2000);
    CHECK_EQ(S.state, SFP_ST_READY);
    CHECK(laser_on());                                        /* admitted: driven low */
    CHECK(!mock_driven_level(PIN_SFP_TX_DISABLE, true));
}

static void test_tx_disable_hiz_on_removal_deny_fault(void) {
    /* removal */
    sfp_setup(); cage.present = true; srun(2500);
    CHECK(laser_on());
    cage.present = false; srun(5);
    CHECK(laser_off());
    cage.present = true; srun(2500);
    CHECK(laser_on());                                        /* re-admitted */
    /* host request */
    sfp_mgmt_set_tx_disable(&S, true);  CHECK(laser_off());
    sfp_mgmt_set_tx_disable(&S, false); CHECK(laser_on());
    /* deny: the host power budget drops below the module's class */
    sfp_mgmt_set_host_budget(&S, 100); srun(5);
    CHECK(laser_off());
    CHECK(!mock_gpio[PIN_PWR_EN_SFP].out);
    /* rails drop (FPGA hold / fault) */
    sfp_setup(); cage.present = true; srun(2500);
    CHECK(laser_on());
    sfp_mgmt_set_rails_good(&S, false); srun(3);
    CHECK(laser_off());
    /* TX fault: retries pulse high (Hi-Z + pull-up) then give up and latch off */
    sfp_setup(); cage.present = true; srun(2500);
    CHECK(laser_on());
    mock_gpio[PIN_SFP_TX_FAULT].in = true;
    bool saw_pulse = false;
    for (int i = 0; i < 6000; i++) { srun(1); if (laser_off()) saw_pulse = true; }
    CHECK(saw_pulse);
    CHECK(S.user_tx_disable);
    CHECK(laser_off());
}

/* ------------------------------------------------------------------ flash SPI clock */
static void test_flash_spi_clock_vs_series_resistance(void) {
    mock_reset();
    hal_init();
    CHECK_EQ(mock_spi_baud, FLASH_SPI_HZ);
    CHECK_EQ(FLASH_SPI_HZ, 20000000u);
    /* Read path, SPI mode 0: DO changes after the falling edge, the RP2040 samples on the rising edge,
     * so half a period must cover SCK out + flash tCLQV + DO back + input delay.
     * W25Q128JV tCLQV <= 7 ns (3.3 V, 30 pF); series R 100 ohm each way into ~20 pF (traces + pins);
     * 50 % delay = 0.69 RC. Pad / synchroniser allowances are estimates (5 ns each). */
    const double R = 100.0, C = 20e-12, tclqv = 7e-9, pad_out = 5e-9, pad_in = 5e-9;
    double rc = 0.69 * R * C;
    double rt = pad_out + rc + tclqv + rc + pad_in;
    double half = 0.5 / FLASH_SPI_HZ;
    CHECK(rt < half);
    CHECK(half - rt > 3e-9);                                  /* some margin left */
    /* the old 33 ohm design had more margin: 100 ohm costs only ~2 ns, so 20 MHz stays plausible */
    double rt33 = pad_out + 0.69 * 33.0 * C + tclqv + 0.69 * 33.0 * C + pad_in;
    CHECK(rt - rt33 < 3e-9);
}

int main(void) {
    printf("=== HAL pin states (pico-sdk mock) ===\n");
    RUN(test_hal_init_all_hiz);
    RUN(test_powerup_reconfig_n_hiz_ready_held);
    RUN(test_reconfigure_pulses_only_reconfig_n);
    RUN(test_flash_bus_only_with_aux_on_core_off);
    RUN(test_flash_bus_refused_without_window);
    RUN(test_outputs_hiz_when_rails_off);
    RUN(test_tx_disable_hiz_until_admitted);
    RUN(test_tx_disable_hiz_on_removal_deny_fault);
    RUN(test_flash_spi_clock_vs_series_resistance);
    UNIT_END("test_hal_pins");
}
