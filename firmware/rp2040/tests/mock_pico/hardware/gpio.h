#ifndef MOCK_HW_GPIO_H
#define MOCK_HW_GPIO_H
#include "mock_pico.h"
typedef unsigned int uint;
#define GPIO_OUT 1
#define GPIO_IN  0
#define GPIO_FUNC_SPI  MOCK_FUNC_SPI
#define GPIO_FUNC_UART MOCK_FUNC_UART
#define GPIO_FUNC_I2C  MOCK_FUNC_I2C
#define GPIO_FUNC_SIO  MOCK_FUNC_SIO
#define GPIO_SLEW_RATE_FAST 1
void gpio_init(uint pin);
void gpio_init_mask(uint32_t mask);
void gpio_put(uint pin, bool v);
bool gpio_get(uint pin);
void gpio_set_dir(uint pin, bool out);
void gpio_set_dir_out_masked(uint32_t mask);
void gpio_set_dir_in_masked(uint32_t mask);
void gpio_set_function(uint pin, int fn);
void gpio_pull_up(uint pin);
void gpio_disable_pulls(uint pin);
#endif
