#ifndef MOCK_HW_UART_H
#define MOCK_HW_UART_H
#include "hardware/gpio.h"
typedef struct { int dummy; } uart_inst_t;
extern uart_inst_t mock_uart0;
#define uart0 (&mock_uart0)
static inline uint uart_init(uart_inst_t *u, uint b) { (void)u; return b; }
static inline uint uart_set_baudrate(uart_inst_t *u, uint b) { (void)u; return b; }
static inline void uart_set_fifo_enabled(uart_inst_t *u, bool e) { (void)u;(void)e; }
static inline void uart_write_blocking(uart_inst_t *u, const uint8_t *s, size_t n) { (void)u;(void)s;(void)n; }
static inline bool uart_is_readable(uart_inst_t *u) { (void)u; return false; }
static inline uint8_t uart_getc(uart_inst_t *u) { (void)u; return 0; }
#endif
