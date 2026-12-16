# Config flash layout and multi boot (C5) — verdict

Source: Gowin UG720 (Arora V configuration) §6.1 "Multi Boot Process", §3 MSPI; SUG1220 Tcl options
`-multi_boot`, `-multiboot_address_width`, `-multiboot_spi_flash_address`.

**Verdict: GW5A multi boot is supported in MSPI mode, with a fixed fallback order:** at power-up
(and on RECONFIG_N / Reconfig) the FPGA loads the bitstream at **0x000000**; if that load fails
(CRC/ID error, blank or partial image) it loads the **golden bitstream at 0x800000**. If the golden
load fails too, DONE and READY stay low.

Layout (W25Q128JV, 16 MB):

| Address | Content | Written by |
|---|---|---|
| 0x000000 | update (primary) bitstream, up to 8 MB | RP2040 updater |
| 0x800000 | golden bitstream, up to 8 MB − 4 KB | `--golden` only |
| 0xFFF000 | header sector: the firmware `image_header_t` (28 bytes, LE: `"OSFP"`, u16 hdr_version 1, u16 slot, u32 addr, u32 length, u32 CRC32 (zlib) of the update image, u32 version, u32 header CRC32), describing the update image | RP2040 updater, after the update image (never for the golden image) |

CONTRACT-CHANGE C5: the golden image moves to 0x800000 and the update image to 0x000000 (the C5
draft had them the other way round). With Gowin's order this is the only arrangement where a failed
or interrupted update falls back to a known-good image without RP2040 help.

Bitstream options (ncm_bridge.py): `-multi_boot 1`, `-multiboot_address_width 24`,
`-multiboot_spi_flash_address 0x000000` (the next RECONFIG_N reloads slot 0: after the RP2040 writes
a new update and pulses RECONFIG_N, the new image is loaded; from the golden image the same).

Tooling: `tools/mkimage.py build --bitstream X.fs|X.bin --slot golden|update --version N -o img.bin`
writes a container (4 KB header sector + bitstream); `mkimage.py header img.bin` checks it.
Hardware check pending boards (rev A bring-up: write a corrupt update, confirm golden boot).
