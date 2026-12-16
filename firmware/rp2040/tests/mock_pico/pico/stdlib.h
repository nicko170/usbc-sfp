#ifndef MOCK_PICO_STDLIB_H
#define MOCK_PICO_STDLIB_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "hardware/gpio.h"
typedef uint64_t absolute_time_t;
static inline absolute_time_t get_absolute_time(void) { extern uint32_t mock_ms; return (uint64_t)mock_ms * 1000u; }
static inline uint32_t to_ms_since_boot(absolute_time_t t) { return (uint32_t)(t / 1000u); }
static inline absolute_time_t make_timeout_time_us(uint32_t us) { return get_absolute_time() + us; }
static inline void busy_wait_us_32(uint32_t us) { (void)us; }
static inline void tight_loop_contents(void) {}
#endif
