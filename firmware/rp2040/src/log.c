/* OpenSFP-USB rev2 — log ring buffer. Single-producer/single-consumer, main-loop context only.
 * MIT License
 */
#include "log.h"
#include <stdio.h>

static char     ring[LOG_RING_SIZE];
static uint32_t head, tail, oldest, dropped;   /* free-running indices */
static uint32_t (*clock_ms)(void);

void log_init(uint32_t (*millis)(void)) {
    clock_ms = millis;
    head = tail = oldest = dropped = 0;
}

static void put(char c) {
    ring[head++ & (LOG_RING_SIZE - 1u)] = c;
    if (head - oldest > LOG_RING_SIZE) oldest = head - LOG_RING_SIZE;
    if (head - tail > LOG_RING_SIZE) { tail = head - LOG_RING_SIZE; dropped++; }
}

void log_printf(const char *fmt, ...) {
    char line[160];
    uint32_t t = clock_ms ? clock_ms() : 0;
    int k = snprintf(line, sizeof(line), "[%5lu.%03lu] ", (unsigned long)(t / 1000u),
                     (unsigned long)(t % 1000u));
    va_list ap;
    va_start(ap, fmt);
    int m = vsnprintf(line + k, sizeof(line) - (size_t)k - 2u, fmt, ap);
    va_end(ap);
    if (m < 0) m = 0;
    size_t len = (size_t)k + (size_t)m;
    if (len > sizeof(line) - 3u) len = sizeof(line) - 3u;
    line[len++] = '\r';
    line[len++] = '\n';
    for (size_t i = 0; i < len; i++) put(line[i]);
}

size_t log_drain(char *dst, size_t cap) {
    size_t n = 0;
    while (n < cap && tail != head) dst[n++] = ring[tail++ & (LOG_RING_SIZE - 1u)];
    return n;
}

void log_replay(void) { tail = oldest; }

uint32_t log_dropped(void) { return dropped; }
