#ifndef MOCK_HW_WATCHDOG_H
#define MOCK_HW_WATCHDOG_H
#include <stdbool.h>
#include <stdint.h>
typedef struct { uint32_t scratch[4]; } watchdog_hw_t;
extern watchdog_hw_t mock_watchdog_hw;
#define watchdog_hw (&mock_watchdog_hw)
static inline bool watchdog_enable_caused_reboot(void) { return false; }
static inline bool watchdog_caused_reboot(void) { return false; }
static inline void watchdog_enable(uint32_t ms, bool pause) { (void)ms;(void)pause; }
static inline void watchdog_update(void) {}
static inline void watchdog_reboot(uint32_t a, uint32_t b, uint32_t c) { (void)a;(void)b;(void)c; }
#endif
