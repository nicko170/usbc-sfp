/* CRC-32/ISO-HDLC (IEEE 802.3, zlib, Python binascii.crc32): poly 0x04C11DB7 reflected,
 * init 0xFFFFFFFF, xorout 0xFFFFFFFF. check("123456789") = 0xCBF43926.
 * MIT License
 */
#ifndef OPENSFP_CRC32_H
#define OPENSFP_CRC32_H

#include <stddef.h>
#include <stdint.h>

/* Incremental use: crc = crc32_update(0, a, na); crc = crc32_update(crc, b, nb); */
uint32_t crc32_update(uint32_t crc, const void *data, size_t len);

static inline uint32_t crc32_calc(const void *data, size_t len) { return crc32_update(0, data, len); }

#endif
