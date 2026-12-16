#ifndef MOCK_HW_I2C_H
#define MOCK_HW_I2C_H
#include "pico/stdlib.h"
typedef struct { int dummy; } i2c_inst_t;
extern i2c_inst_t mock_i2c0;
#define i2c0 (&mock_i2c0)
static inline uint i2c_init(i2c_inst_t *i, uint b) { (void)i; return b; }
static inline int i2c_write_blocking_until(i2c_inst_t *i, uint8_t a, const uint8_t *s, size_t n, bool nostop, absolute_time_t t) { (void)i;(void)a;(void)s;(void)nostop;(void)t; return (int)n; }
static inline int i2c_read_blocking_until(i2c_inst_t *i, uint8_t a, uint8_t *d, size_t n, bool nostop, absolute_time_t t) { (void)i;(void)a;(void)d;(void)nostop;(void)t; return (int)n; }
#endif
