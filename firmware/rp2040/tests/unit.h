/* Minimal unit-test helpers for the host-side tests (no external dependencies).
 * MIT License
 */
#ifndef OPENSFP_UNIT_H
#define OPENSFP_UNIT_H

#include <stdio.h>

static int unit_failures, unit_checks;

#define CHECK(c) do { unit_checks++; if (!(c)) { unit_failures++; \
    fprintf(stderr, "%s:%d: CHECK failed: %s\n", __FILE__, __LINE__, #c); } } while (0)

#define CHECK_EQ(a, b) do { long long _a = (long long)(a), _b = (long long)(b); unit_checks++; \
    if (_a != _b) { unit_failures++; fprintf(stderr, "%s:%d: CHECK_EQ failed: %s == %s (%lld != %lld)\n", \
    __FILE__, __LINE__, #a, #b, _a, _b); } } while (0)

#define RUN(t) do { int _f0 = unit_failures; t(); \
    printf("  [%s] %s\n", unit_failures == _f0 ? "PASS" : "FAIL", #t); } while (0)

#define UNIT_END(name) do { printf("%s: %d checks, %d failures\n", name, unit_checks, unit_failures); \
    return unit_failures ? 1 : 0; } while (0)

#endif
