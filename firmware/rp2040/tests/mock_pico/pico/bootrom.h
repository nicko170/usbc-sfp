#ifndef MOCK_PICO_BOOTROM_H
#define MOCK_PICO_BOOTROM_H
#include <stdbool.h>
#include <stdint.h>
static inline void rom_reset_usb_boot_extra(int gpio, uint32_t d, bool a) { (void)gpio;(void)d;(void)a; }
#endif
