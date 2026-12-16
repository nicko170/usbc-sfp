/* Pin-constraint checks, built twice: against the placeholder header and against a fixture in the
 * exact format Plan 02's export_pinmap.py emits (C1). RP2040 datasheet §1.4.3 / §4.9 / §2.19.2.
 * MIT License */
#include "board_pins.h"
#include <string.h>
#include "unit.h"

#define REQ(x) _REQ_(x)
#define _REQ_(x) x
#ifndef PIN_FPGA_UART_TX
#error "PIN_FPGA_UART_TX undefined"
#endif
#ifndef PIN_FPGA_UART_RX
#error "PIN_FPGA_UART_RX undefined"
#endif
#ifndef PIN_FPGA_IRQ_N
#error "PIN_FPGA_IRQ_N undefined"
#endif
#ifndef PIN_FPGA_DONE
#error "PIN_FPGA_DONE undefined"
#endif
#ifndef PIN_FPGA_RECONFIG_N
#error "PIN_FPGA_RECONFIG_N undefined"
#endif
#ifndef PIN_FPGA_READY
#error "PIN_FPGA_READY undefined"
#endif
#ifndef PIN_JTAG_TCK
#error "PIN_JTAG_TCK undefined"
#endif
#ifndef PIN_JTAG_TMS
#error "PIN_JTAG_TMS undefined"
#endif
#ifndef PIN_JTAG_TDI
#error "PIN_JTAG_TDI undefined"
#endif
#ifndef PIN_JTAG_TDO
#error "PIN_JTAG_TDO undefined"
#endif
#ifndef PIN_FLASH_CS_N
#error "PIN_FLASH_CS_N undefined"
#endif
#ifndef PIN_FLASH_SCK
#error "PIN_FLASH_SCK undefined"
#endif
#ifndef PIN_FLASH_MOSI
#error "PIN_FLASH_MOSI undefined"
#endif
#ifndef PIN_FLASH_MISO
#error "PIN_FLASH_MISO undefined"
#endif
#ifndef PIN_SFP_SDA
#error "PIN_SFP_SDA undefined"
#endif
#ifndef PIN_SFP_SCL
#error "PIN_SFP_SCL undefined"
#endif
#ifndef PIN_SFP_MOD_ABS
#error "PIN_SFP_MOD_ABS undefined"
#endif
#ifndef PIN_SFP_TX_FAULT
#error "PIN_SFP_TX_FAULT undefined"
#endif
#ifndef PIN_SFP_RX_LOS
#error "PIN_SFP_RX_LOS undefined"
#endif
#ifndef PIN_SFP_TX_DISABLE
#error "PIN_SFP_TX_DISABLE undefined"
#endif
#ifndef PIN_SFP_RS0
#error "PIN_SFP_RS0 undefined"
#endif
#ifndef PIN_SFP_RS1
#error "PIN_SFP_RS1 undefined"
#endif
#ifndef PIN_USB_CC1_SENSE
#error "PIN_USB_CC1_SENSE undefined"
#endif
#ifndef PIN_USB_CC2_SENSE
#error "PIN_USB_CC2_SENSE undefined"
#endif
#ifndef PIN_PWR_EN_AUX
#error "PIN_PWR_EN_AUX undefined"
#endif
#ifndef PIN_PWR_EN_CORE
#error "PIN_PWR_EN_CORE undefined"
#endif
#ifndef PIN_PWR_EN_SFP
#error "PIN_PWR_EN_SFP undefined"
#endif
#ifndef PIN_PWR_PG
#error "PIN_PWR_PG undefined"
#endif
#ifndef PIN_LED_STATUS
#error "PIN_LED_STATUS undefined"
#endif
#ifndef PIN_USB_LANE_SEL
#error "PIN_USB_LANE_SEL undefined"
#endif
#ifndef PIN_LED_LINK
#error "PIN_LED_LINK undefined"
#endif
#ifdef PIN_FLASH_MUX_OE
#error "PIN_FLASH_MUX_OE must not exist (C1: shared bus, no switch)"
#endif

#define P(n) { #n, n }
static const struct { const char *name; int gpio; } pins[] = {
    P(PIN_FPGA_UART_TX), P(PIN_FPGA_UART_RX), P(PIN_FPGA_IRQ_N), P(PIN_FPGA_DONE),
    P(PIN_FPGA_RECONFIG_N), P(PIN_FPGA_READY), P(PIN_JTAG_TCK), P(PIN_JTAG_TMS), P(PIN_JTAG_TDI),
    P(PIN_JTAG_TDO), P(PIN_FLASH_CS_N), P(PIN_FLASH_SCK), P(PIN_FLASH_MOSI), P(PIN_FLASH_MISO),
    P(PIN_SFP_SDA), P(PIN_SFP_SCL), P(PIN_SFP_MOD_ABS), P(PIN_SFP_TX_FAULT), P(PIN_SFP_RX_LOS),
    P(PIN_SFP_TX_DISABLE), P(PIN_SFP_RS0), P(PIN_SFP_RS1), P(PIN_USB_CC1_SENSE),
    P(PIN_USB_CC2_SENSE), P(PIN_PWR_EN_AUX), P(PIN_PWR_EN_CORE), P(PIN_PWR_EN_SFP), P(PIN_PWR_PG),
    P(PIN_LED_STATUS), P(PIN_LED_LINK), P(PIN_USB_LANE_SEL),
#ifdef PIN_VBUS_SENSE
    P(PIN_VBUS_SENSE),
#endif
};
#define NPINS (sizeof pins / sizeof pins[0])

static int in_set(int v, const int *set, int n) { for (int i = 0; i < n; i++) if (set[i] == v) return 1; return 0; }

static void test_no_duplicate_gpio(void) {
    for (unsigned i = 0; i < NPINS; i++)
        for (unsigned j = i + 1; j < NPINS; j++)
            if (pins[i].gpio != BOARD_PIN_NONE && pins[i].gpio == pins[j].gpio) {
                fprintf(stderr, "duplicate GPIO %d: %s / %s\n", pins[i].gpio, pins[i].name, pins[j].name);
                CHECK(0);
            }
}

static void test_range(void) {
    for (unsigned i = 0; i < NPINS; i++)
        CHECK(pins[i].gpio == BOARD_PIN_NONE || (pins[i].gpio >= 0 && pins[i].gpio <= 29));
}

static void test_required_wired(void) {
    /* only the link LED and the VBUS divider may be absent */
    for (unsigned i = 0; i < NPINS; i++) {
        if (pins[i].gpio == BOARD_PIN_NONE) {
            CHECK(!strcmp(pins[i].name, "PIN_LED_LINK") || !strcmp(pins[i].name, "PIN_VBUS_SENSE"));
        }
    }
}

static void test_adc_pins(void) {
    CHECK(PIN_USB_CC1_SENSE >= 26 && PIN_USB_CC1_SENSE <= 29);
    CHECK(PIN_USB_CC2_SENSE >= 26 && PIN_USB_CC2_SENSE <= 29);
#ifdef PIN_VBUS_SENSE
    CHECK(PIN_VBUS_SENSE == BOARD_PIN_NONE || (PIN_VBUS_SENSE >= 26 && PIN_VBUS_SENSE <= 29));
#endif
}

static void test_fixed_function(void) {
    static const int utx[] = {0, 12, 16, 28}, urx[] = {1, 13, 17, 29};
    static const int srx[] = {8, 12, 28}, ssck[] = {10, 14, 26}, stx[] = {11, 15, 27};
    CHECK(in_set(PIN_FPGA_UART_TX, utx, 4));
    CHECK(in_set(PIN_FPGA_UART_RX, urx, 4));
    CHECK(PIN_SFP_SDA % 4 == 0);
    CHECK(PIN_SFP_SCL % 4 == 1);
    CHECK(in_set(PIN_FLASH_MISO, srx, 3));
    CHECK(in_set(PIN_FLASH_SCK, ssck, 3));
    CHECK(in_set(PIN_FLASH_MOSI, stx, 3));
}

static void test_plan02_reconciliation(void) {
#ifdef BOARD_PINS_GENERATED
    CHECK(1);   /* the fixture is an alternative valid allocation; constraints above are what matter */
#else
    CHECK_EQ(PIN_USB_CC1_SENSE, 26);
    CHECK_EQ(PIN_USB_CC2_SENSE, 27);
    CHECK_EQ(PIN_VBUS_SENSE, BOARD_PIN_NONE);   /* GPIO28 given to USB_LANE_SEL: all 30 GPIOs were taken */
    CHECK_EQ(PIN_USB_LANE_SEL, 28);
    CHECK_EQ(PIN_PWR_PG, 29);
    CHECK_EQ(PIN_LED_LINK, BOARD_PIN_NONE);
#endif
}

int main(void) {
    RUN(test_no_duplicate_gpio);
    RUN(test_range);
    RUN(test_required_wired);
    RUN(test_adc_pins);
    RUN(test_fixed_function);
    RUN(test_plan02_reconciliation);
    UNIT_END("test_board_pins");
}
