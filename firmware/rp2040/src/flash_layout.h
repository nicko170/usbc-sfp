/* OpenSFP-USB rev2 — config flash layout (contract C5, W25Q128JV 16 MiB on the FPGA MSPI bus).
 * GW5A multi boot (UG720 6.1, docs/MULTIBOOT.md in fpga/rev2) loads 0x000000 first and falls back to
 * the golden bitstream at the fixed address 0x800000 when that load fails:
 *   FLASH_MULTIBOOT=1 (default)
 *     0x000000  update bitstream, slot 0x800000 bytes (the normal write target, no flag needed)
 *     0x800000  golden bitstream, slot 0x7FF000 bytes (written only with MGMT_FLASH_F_GOLDEN)
 *     0xFFF000  header sector (magic "OSFP"): describes the UPDATE image; written only by
 *               flash_update_commit() of an update image; golden commits and golden writes leave it
 *   FLASH_MULTIBOOT=0 (fallback if the hardware fallback check fails)
 *     0x000000  the single image, slot 0xFFF000 bytes: it IS the golden image, so every write needs the flag
 *     0xFFF000  header sector
 * MIT License
 */
#ifndef OPENSFP_FLASH_LAYOUT_H
#define OPENSFP_FLASH_LAYOUT_H

#include <stdbool.h>
#include <stdint.h>

#ifndef FLASH_MULTIBOOT
#define FLASH_MULTIBOOT 1
#endif

typedef struct {
    uint32_t golden_addr, update_addr, golden_size, update_size, header_addr;
    bool     protect_golden;
} flash_layout_t;

extern const flash_layout_t FLASH_LAYOUT;

#endif
