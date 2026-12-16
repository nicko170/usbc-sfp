#ifndef MOCK_HW_SPI_H
#define MOCK_HW_SPI_H
#include "hardware/gpio.h"
typedef struct { int dummy; } spi_inst_t;
extern spi_inst_t mock_spi1;
#define spi1 (&mock_spi1)
#define SPI_CPOL_0 0
#define SPI_CPHA_0 0
#define SPI_MSB_FIRST 0
uint spi_init(spi_inst_t *s, uint baud);
static inline void spi_set_format(spi_inst_t *s, uint bits, int cpol, int cpha, int order) { (void)s;(void)bits;(void)cpol;(void)cpha;(void)order; }
static inline int spi_write_read_blocking(spi_inst_t *s, const uint8_t *t, uint8_t *r, size_t n) { (void)s;(void)t;(void)r; return (int)n; }
static inline int spi_write_blocking(spi_inst_t *s, const uint8_t *t, size_t n) { (void)s;(void)t; return (int)n; }
static inline int spi_read_blocking(spi_inst_t *s, uint8_t v, uint8_t *r, size_t n) { (void)s;(void)v;(void)r; return (int)n; }
#endif
