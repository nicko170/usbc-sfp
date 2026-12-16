/* OpenSFP-USB rev2 — config flash layout (contract C5, W25Q128JV 16 MiB on the FPGA MSPI bus).
 *   0x000000  golden bitstream (written only with MGMT_FLASH_F_GOLDEN; in the single-image layout this
 *             is also the only image, so every update needs the flag and a failed one needs JTAG recovery)
 *   0x800000  update bitstream (FLASH_MULTIBOOT=1), else a single image at 0x000000
 *   0xFFF000  image header sector (magic "OSFP"), written only by flash_update_commit()
 * FLASH_MULTIBOOT stays 0 until Plan 01's "multiboot" task confirms GW5A multiboot; flip the
 * CMake default then.
 * MIT License
 */
#ifndef OPENSFP_FLASH_LAYOUT_H
#define OPENSFP_FLASH_LAYOUT_H

#include <stdbool.h>
#include <stdint.h>

#ifndef FLASH_MULTIBOOT
#define FLASH_MULTIBOOT 0
#endif

typedef struct {
    uint32_t golden_addr, update_addr, slot_size, header_addr;
    bool     protect_golden;
} flash_layout_t;

extern const flash_layout_t FLASH_LAYOUT;

#endif
