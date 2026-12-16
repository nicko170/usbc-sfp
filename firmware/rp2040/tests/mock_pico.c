/* See mock_pico/mock_pico.h. MIT License */
#include "mock_pico.h"
#include "hardware/gpio.h"
#include "hardware/i2c.h"
#include "hardware/spi.h"
#include "hardware/uart.h"
#include "hardware/watchdog.h"
#include <string.h>

mock_gpio_t mock_gpio[MOCK_NGPIO];
uint32_t mock_ms, mock_spi_baud;
i2c_inst_t mock_i2c0;
spi_inst_t mock_spi1;
uart_inst_t mock_uart0;
watchdog_hw_t mock_watchdog_hw;

void mock_reset(void) {
    memset(mock_gpio, 0, sizeof mock_gpio);
    for (int i = 0; i < MOCK_NGPIO; i++) mock_gpio[i].func = MOCK_FUNC_NULL;
    mock_ms = 0;
}
static void drive(uint pin, bool oe) { mock_gpio[pin].oe = oe; if (oe) mock_gpio[pin].ever_driven = true; }

void gpio_init(uint pin) { mock_gpio[pin].func = MOCK_FUNC_SIO; mock_gpio[pin].oe = false; mock_gpio[pin].out = false; }
void gpio_init_mask(uint32_t m) { for (uint i = 0; i < MOCK_NGPIO; i++) if (m >> i & 1u) gpio_init(i); }
void gpio_put(uint pin, bool v) { mock_gpio[pin].out = v; }
bool gpio_get(uint pin) { return mock_gpio[pin].oe && mock_gpio[pin].func == MOCK_FUNC_SIO ? mock_gpio[pin].out : mock_gpio[pin].in; }
void gpio_set_dir(uint pin, bool out) { drive(pin, out); }
void gpio_set_dir_out_masked(uint32_t m) { for (uint i = 0; i < MOCK_NGPIO; i++) if (m >> i & 1u) drive(i, true); }
void gpio_set_dir_in_masked(uint32_t m) { for (uint i = 0; i < MOCK_NGPIO; i++) if (m >> i & 1u) drive(i, false); }
void gpio_set_function(uint pin, int fn) { mock_gpio[pin].func = fn; }
void gpio_pull_up(uint pin) { mock_gpio[pin].pull_up = true; }
void gpio_disable_pulls(uint pin) { mock_gpio[pin].pull_up = false; }
uint spi_init(spi_inst_t *s, uint baud) { (void)s; mock_spi_baud = baud; return baud; }

bool mock_hiz(int pin) {
    const mock_gpio_t *g = &mock_gpio[pin];
    if (g->func == MOCK_FUNC_SIO) return !g->oe;
    return g->func == MOCK_FUNC_NULL;
}
bool mock_driven_level(int pin, bool level) {
    const mock_gpio_t *g = &mock_gpio[pin];
    return g->func == MOCK_FUNC_SIO && g->oe && g->out == level;
}
