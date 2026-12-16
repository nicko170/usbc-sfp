/* Host mock of the few pico-sdk calls the RP2040 HAL uses: records the electrical state of every GPIO so
 * tests can assert "Hi-Z" (SIO function, input) vs "driven". MIT License */
#ifndef MOCK_PICO_H
#define MOCK_PICO_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define MOCK_NGPIO 30
#define MOCK_FUNC_SPI  1
#define MOCK_FUNC_UART 2
#define MOCK_FUNC_I2C  3
#define MOCK_FUNC_SIO  5
#define MOCK_FUNC_NULL 31

typedef struct {
    int  func;           /* GPIO_FUNC_* */
    bool oe;             /* SIO output enable */
    bool out;            /* SIO output level */
    bool in;             /* level forced by the test when the pin is an input */
    bool pull_up;
    bool ever_driven;    /* SIO output enabled at any time since the last mock_reset */
} mock_gpio_t;

extern mock_gpio_t mock_gpio[MOCK_NGPIO];
extern uint32_t    mock_ms;
extern uint32_t    mock_spi_baud;
void mock_reset(void);
/* true when the RP2040 is not driving the pad (input / not-yet-assigned function). Peripheral functions
 * (UART TX, SPI SCK/MOSI, I2C) count as driven. */
bool mock_hiz(int pin);
/* true when the pin is driven to this level through SIO */
bool mock_driven_level(int pin, bool level);
#endif
