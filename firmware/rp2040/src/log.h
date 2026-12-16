/* OpenSFP-USB rev2 — tiny log ring buffer, drained to the CDC console when connected.
 * MIT License
 */
#ifndef OPENSFP_LOG_H
#define OPENSFP_LOG_H

#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>

#define LOG_RING_SIZE 2048u   /* power of two */

void   log_init(uint32_t (*millis)(void));
void   log_printf(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
/* Copy up to cap unread bytes out of the ring; returns count (0 when drained). */
size_t log_drain(char *dst, size_t cap);
/* Re-arm everything still in the ring for draining (e.g. when a terminal connects). */
void   log_replay(void);
uint32_t log_dropped(void);

#define LOGI(...) log_printf(__VA_ARGS__)
#define LOGW(...) log_printf("warn: " __VA_ARGS__)   /* format must be a string literal */

#endif
