# OpenSFP-USB rev2 — RP2040 management protocol

This is the contract that `opensfp-ctl` (Plan 04) implements. It is checked against the firmware
headers by `tests/check_proto_doc.py` (ctest `proto_doc`): every command, status code, flag and
struct below must match `src/mgmt_proto.h`, `src/image_header.h` and friends, or the build fails.
All multi-byte integers are little-endian; structs are packed.

## 1. Transport

| item | value |
|---|---|
| USB device | VID/PID `1209:f1a5` (`MGMT_USB_VID` 0x1209, `MGMT_USB_PID` 0xF1A5, pid.codes allocation) |
| manufacturer / product | "OpenSFP" / "OpenSFP-USB Mgmt" |
| serial | RP2040 flash unique ID, 16 hex characters |
| speed | USB 2.0 full speed, on the Type-C D+/D- pair (independent of the FPGA's SuperSpeed NCM device) |
| management interface | interface 5, name "OpenSFP Mgmt", class FF / subclass 0x53 / protocol 0x01 |
| endpoints | bulk OUT 0x07, bulk IN 0x87, 64-byte packets |
| other interfaces | 0 DirtyJTAG (EP 0x01 / 0x82), 1-2 CDC-ACM console, 3-4 CDC-ACM FPGA UART bridge, 6 pico-sdk reset (picotool) |

One request is in flight at a time. A response carries the request's `seq`. A command is answered
exactly once; unknown commands get `MGMT_ST_BAD_CMD`.

Linux udev rule (`host/99-opensfp-mgmt.rules`):

```
SUBSYSTEM=="usb", ATTRS{idVendor}=="1209", ATTRS{idProduct}=="f1a5", MODE="0660", TAG+="uaccess"
```

## 2. Framing

```
off 0   u8  magic0 = 0x53 'S'
off 1   u8  magic1 = 0x46 'F'
off 2   u8  cmd        request: command id; response: cmd | 0x80
off 3   u8  seq        echoed in the response
off 4   u8  status     0 in requests; MGMT_ST_* in responses
off 5   u8  flags      reserved, 0
off 6   u16 len        payload length, <= 1024
off 8   u8  payload[len]
off 8+len u32 crc      CRC-32/ISO-HDLC over bytes [0, 8+len), little-endian
```

CRC-32/ISO-HDLC: polynomial 0x04C11DB7 (reflected 0xEDB88320), init 0xFFFFFFFF, input and output
reflected, xorout 0xFFFFFFFF (Python `binascii.crc32`, check value `crc32("123456789") = 0xCBF43926`).
The receiver is a byte-stream deframer: frames may be split or concatenated arbitrarily; garbage and
corrupt frames are dropped and it resyncs on the next magic; a partial frame idle for 250 ms is discarded.
Errors carry an empty payload.

Golden vector (cmd 0x13, seq 7, payload 00 01 02 .. 09):

```
5346130700000a00000102030405060708098c3efefb
```

## 3. Commands

Protocol version: `MGMT_PROTO_VERSION` = 2 (returned by `INFO`).

| code | name | request payload | response payload |
|---|---|---|---|
| 0x01 | `MGMT_CMD_INFO` | - | `mgmt_info_t` |
| 0x02 | `MGMT_CMD_REBOOT` | `u8 mode` (0 restart, 1 BOOTSEL/UF2) | - |
| 0x10 | `MGMT_CMD_FLASH_ACQUIRE` | optional `u8 flags` (`MGMT_FLASH_F_GOLDEN`) | `mgmt_flash_info_t` |
| 0x11 | `MGMT_CMD_FLASH_RELEASE` | `u8 reconfigure` | - |
| 0x12 | `MGMT_CMD_FLASH_ERASE` | `u32 addr, u32 len` (4 KiB aligned) | - |
| 0x13 | `MGMT_CMD_FLASH_WRITE` | `u32 addr, u8 data[]` | - |
| 0x14 | `MGMT_CMD_FLASH_READ` | `u32 addr, u16 len` (1..1024) | `u8 data[len]` |
| 0x15 | `MGMT_CMD_FLASH_CRC32` | `u32 addr, u32 len` | `u32 crc` |
| 0x16 | `MGMT_CMD_IMAGE_COMMIT` | `u32 addr, u32 len, u32 crc32, u32 version` | - |
| 0x17 | `MGMT_CMD_IMAGE_INFO` | - (needs `FLASH_ACQUIRE`) | `mgmt_image_info_t` |
| 0x20 | `MGMT_CMD_FPGA_STATUS` | - | `mgmt_fpga_status_t` |
| 0x21 | `MGMT_CMD_FPGA_RECONFIG` | - | - |
| 0x22 | `MGMT_CMD_FPGA_POWER` | `u8 on` | - |
| 0x30 | `MGMT_CMD_SFP_STATUS` | - | `mgmt_sfp_status_t` |
| 0x31 | `MGMT_CMD_SFP_READ` | `u8 addr7 (0x50/0x51), u8 offset, u8 len (1..128)` | `u8 data[len]` |
| 0x32 | `MGMT_CMD_SFP_CTRL` | `u8 tx_disable (0xFF keep), u8 rate_policy (0 auto,1 low,2 high, 0xFF keep), u16 budget_mw (0 keep)` | - |
| 0x33 | `MGMT_CMD_POWER_STATUS` | - | `mgmt_power_status_t` |
| 0x40 | `MGMT_CMD_FPGA_REG_READ` | `u32 byte_addr, u8 count (1..32)` | `u32 words[count]` |
| 0x41 | `MGMT_CMD_FPGA_REG_WRITE` | `u32 byte_addr, u32 words[1..32]` | - |

`FPGA_RECONFIG` answers `MGMT_ST_BUSY` while the FPGA is off, powering up or in power fault (and while the flash is held).
`FPGA_REG_*` go over the C2 side channel (LiteX UARTBone) and answer `MGMT_ST_BUSY` while the host has the
FPGA UART bridge port open. `INFO.reserved` bit 0 = safe mode, bit 1 = multiboot flash layout (update @0x000000, golden @0x800000; see 5).

### Status codes

| value | name | meaning |
|---|---|---|
| 0 | `MGMT_ST_OK` | success |
| 1 | `MGMT_ST_BAD_CMD` | unknown command |
| 2 | `MGMT_ST_BAD_LEN` | wrong payload length |
| 3 | `MGMT_ST_BAD_ARG` | argument out of range / misaligned / CRC mismatch on commit |
| 4 | `MGMT_ST_NOT_OWNER` | flash command without `FLASH_ACQUIRE` |
| 5 | `MGMT_ST_IO` | flash I/O error, including a verify-after-write mismatch |
| 6 | `MGMT_ST_TIMEOUT` | FPGA did not answer, flash busy timeout |
| 7 | `MGMT_ST_BUSY` | resource in use, FPGA not powered, or refused in safe mode |
| 8 | `MGMT_ST_UNSUPPORTED` | subsystem not present in this build |
| 9 | `MGMT_ST_NO_DEVICE` | no SFP module / no flash chip answering |
| 10 | `MGMT_ST_PROTECTED` | golden image or header sector write without the proper flag/commit |

### Flags

`mgmt_sfp_status_t.flags`:

| bit value | name |
|---|---|
| 0x01 | `MGMT_SFP_F_INFO` (module EEPROM decoded) |
| 0x02 | `MGMT_SFP_F_DDM` (diagnostics valid) |
| 0x04 | `MGMT_SFP_F_TX_DISABLED` |
| 0x08 | `MGMT_SFP_F_POWER_DENIED` (module declares more than the budget) |
| 0x10 | `MGMT_SFP_F_RX_LOS` |
| 0x20 | `MGMT_SFP_F_TX_FAULT` |
| 0x40 | `MGMT_SFP_F_RATE_HIGH` |
| 0x80 | `MGMT_SFP_F_10G` |

`FLASH_ACQUIRE` flags: `MGMT_FLASH_F_GOLDEN` = 0x01 (allow writing the golden region).

### Enumerations

`mgmt_fpga_status_t.state` (`fpga_state_t`):

| value | name |
|---|---|
| 0 | `FPGA_ST_OFF` |
| 1 | `FPGA_ST_POWERING` |
| 2 | `FPGA_ST_CONFIGURING` |
| 3 | `FPGA_ST_RUNNING` |
| 4 | `FPGA_ST_UNCONFIGURED` |
| 5 | `FPGA_ST_CONFIG_FAILED` |
| 6 | `FPGA_ST_HOLD` |
| 7 | `FPGA_ST_FAULT` |

`mgmt_sfp_status_t.state` (`sfp_state_t`): 0 `SFP_ST_ABSENT`, 1 `SFP_ST_DEBOUNCE`, 2 `SFP_ST_POWERING`,
3 `SFP_ST_IDENTIFY`, 4 `SFP_ST_READY`, 5 `SFP_ST_ERROR`, 6 `SFP_ST_DENIED` (load switch off: the module's power
class, or an unread class with less than level 1 budget, does not fit; the module data stays visible in
`SFP_STATUS` and `POWER_STATUS.sfp_deny` gives the reason).

## 4. Struct layouts

#### mgmt_info_t (36 bytes)

| off | size | field |
|---|---|---|
| 0 | 4 | `magic` |
| 4 | 2 | `fw_version` |
| 6 | 2 | `proto_version` |
| 8 | 2 | `max_payload` |
| 10 | 1 | `djtag_version` |
| 11 | 1 | `reserved` |
| 12 | 24 | `build` |

#### mgmt_flash_info_t (8 bytes)

| off | size | field |
|---|---|---|
| 0 | 3 | `jedec` |
| 3 | 1 | `sr1` |
| 4 | 4 | `size` |

#### mgmt_fpga_status_t (20 bytes)

| off | size | field |
|---|---|---|
| 0 | 1 | `state` |
| 1 | 1 | `done` |
| 2 | 1 | `ready` |
| 3 | 1 | `flash_owned` |
| 4 | 4 | `configs_ok` |
| 8 | 4 | `config_failures` |
| 12 | 4 | `power_faults` |
| 16 | 4 | `last_config_ms` |

#### mgmt_sfp_status_t (92 bytes)

| off | size | field |
|---|---|---|
| 0 | 1 | `state` |
| 1 | 1 | `flags` |
| 2 | 1 | `power_level` |
| 3 | 1 | `connector` |
| 4 | 4 | `temp_mC` |
| 8 | 4 | `vcc_mV` |
| 12 | 4 | `tx_bias_uA` |
| 16 | 4 | `tx_power_nW` |
| 20 | 4 | `rx_power_nW` |
| 24 | 2 | `alarm_flags` |
| 26 | 2 | `warn_flags` |
| 28 | 2 | `wavelength_nm` |
| 30 | 2 | `br_nominal_mbd` |
| 32 | 16 | `vendor` |
| 48 | 16 | `part` |
| 64 | 16 | `serial` |
| 80 | 4 | `rev` |
| 84 | 4 | `insertions` |
| 88 | 4 | `i2c_errors` |

#### mgmt_image_info_t (29 bytes)

| off | size | field |
|---|---|---|
| 0 | 28 | `header` |
| 28 | 1 | `valid` |

#### mgmt_power_status_t (16 bytes)

| off | size | field |
|---|---|---|
| 0 | 2 | `cc1_mV` |
| 2 | 2 | `cc2_mV` |
| 4 | 1 | `advert` |
| 5 | 1 | `orient` |
| 6 | 1 | `sfp_deny` |
| 7 | 1 | `usb_u0` |
| 8 | 2 | `host_budget_mw` |
| 10 | 2 | `sfp_budget_mw` |
| 12 | 2 | `module_max_mw` |
| 14 | 2 | `reserved2` |

#### image_header_t (28 bytes)

| off | size | field |
|---|---|---|
| 0 | 4 | `magic` |
| 4 | 2 | `hdr_version` |
| 6 | 2 | `slot` |
| 8 | 4 | `image_addr` |
| 12 | 4 | `image_len` |
| 16 | 4 | `image_crc32` |
| 20 | 4 | `image_version` |
| 24 | 4 | `hdr_crc32` |


Notes. `mgmt_info_t.build` is NUL padded and not terminated when full. `mgmt_sfp_status_t` strings are
space padded as in SFF-8472. `mgmt_image_info_t.header` is an `image_header_t` read from flash; `valid` is 1
when the magic and header CRC check out.

## 5. Flash update sequence and layout (C5)

Flash: W25Q128JV, 16 MiB, on the FPGA's MSPI bus. The RP2040 owns the bus only with `PWR_EN_AUX` on and
`PWR_EN_CORE` off (FPGA VCC off), so the FPGA's MSPI pins are in the hot-socket high-Z state (DS981 Table
3-10) and cannot fight the RP2040. `FLASH_ACQUIRE` therefore (1) switches the SFP off (load switch open,
`SFP_TX_DISABLE` high-Z), (2) holds READY low, (3) switches CORE off and (4) after `FPGA_HOLD_SETTLE_MS` (20 ms,
VCC discharge) enables the RP2040 SPI pins. The FPGA, its USB link and the SFP link are down for the whole
hold. `FLASH_RELEASE` (or the idle timeout, a power-off, a fault) reverses it: RP2040 pins high-Z, CORE back
on, READY released once PG is debounced; the FPGA then configures from the flash and the SFP is re-admitted
by the normal insertion flow (state "powering" in `FPGA_STATUS`, not an error; `PWR_PG` is low while CORE is
off and is not treated as a fault during the hold). RECONFIG_N is not used by the hold.

Flash SPI clock: `FLASH_SPI_HZ` = 20 MHz is kept with the 100 ohm series resistors (was 33 ohm). Write-path
timing is trivial (RC = 100 ohm x ~20 pF = 2 ns). The read path is the critical one: mode 0, the flash changes
DO after the falling edge (W25Q128JV tCLQV <= 7 ns) and the RP2040 samples on the next rising edge, i.e. half a
period (25 ns). Estimated round trip: SCK pad + RC (~1.4 ns to the 50 % point) + 7 ns + RC (~1.4 ns) + input
pad/synchroniser, about 20 ns with generous 5 ns pad allowances: positive margin, though not large. 10 MHz would
give 50 ns half period if bring-up shows read errors (set `FLASH_SPI_HZ` in `board_pins.h`; throughput is
dominated by page programming, ~0.6 MB/s, so it costs almost nothing). Every write is read back and compared,
so a marginal clock cannot corrupt an image silently. The pad-delay figures are estimates, to be confirmed on
the rev A board.

### Power and configuration sequence (C3, amended 2026-12-16)

Power-up: READY is driven low (open-drain) before the first rail; `PWR_EN_AUX`, then `PWR_EN_CORE`; `PWR_PG`
must be stable for `FPGA_PG_DEBOUNCE_MS` (2 ms, restarted at the CORE enable) plus
`FPGA_READY_RELEASE_DELAY_MS` (1 ms; UG720 section 4.1: supplies stable for 1 ms before configuration), then
READY is released and the FPGA configures. RECONFIG_N is never driven during power-up: the pin is high-Z and the
board pull-up keeps it high (UG720: it must stay high until the voltage is stable and during initialisation).
`FPGA_RECONFIG` (re-configure request while the FPGA is running) pulses RECONFIG_N low for
`FPGA_RECONFIG_PULSE_MS` (1 ms), far above the UG720 Table 4-1 Trecfglw minimum of 25 ns
(`FPGA_RECONFIG_PULSE_MIN_NS`).

Unpowered FPGA: whenever the FPGA rails are not both on, every RP2040 output facing the FPGA (FPGA UART TX,
JTAG TCK/TMS/TDI, `USB_LANE_SEL`, flash SCK/MOSI/CS) is high-Z, so nothing back-powers the FPGA; the flash
lines are driven only inside the AUX-on / CORE-off flash window.


GW5A multi boot (Gowin UG720 6.1; `fpga/rev2/docs/MULTIBOOT.md`) loads the bitstream at 0x000000 and, if that
load fails (CRC/ID error, blank or partial image), falls back to the golden bitstream at the fixed address
0x800000. The layout follows that order (contract C5):

| region | `FLASH_MULTIBOOT=1` (default) | `FLASH_MULTIBOOT=0` (single image) |
|---|---|---|
| update image | 0x000000, slot 0x800000 bytes; no flag needed | 0x000000, slot 0xFFF000 bytes (it is also the golden image) |
| golden image | 0x800000, slot 0x7FF000 bytes; protected, needs `MGMT_FLASH_F_GOLDEN` | (same image), also protected |
| header sector | 0xFFF000 (describes the update image) | 0xFFF000 |

`FLASH_MULTIBOOT` defaults to 1: the gateware builds its bitstreams with `-multi_boot 1` and provides both
images (`fpga/rev2/tools/mkimage.py`). The GW5A fallback itself is documented by Gowin but not yet proven on
a board (rev A bring-up check, `docs/BRINGUP.md`); `FLASH_MULTIBOOT=0` is the build-time fallback if that
check fails. Both layouts keep the RP2040/JTAG recovery path (below).

Header (`image_header_t`, 28 bytes): `magic` 0x5046534F ("OSFP" little-endian), `hdr_version` 1, `slot`
(0 golden / single image, 1 update image of a multiboot layout), `image_addr`, `image_len`, `image_crc32` (CRC-32/ISO-HDLC of the image),
`image_version`, `hdr_crc32` (over the preceding 24 bytes). A blank or corrupt header sector means no
valid header. The header always describes the image the FPGA loads first: the update image. In the multiboot
layout `IMAGE_COMMIT` of the golden image only verifies its CRC and leaves the header sector untouched, and
erasing or writing the golden slot does not drop the update image's header.

Sequence (what `opensfp_mgmt.py flash-write` does):

1. `INFO` (bit 1 of `reserved` selects the layout: update @0x000000 and golden @0x800000, or the single image @0), `FLASH_ACQUIRE [flags]`.
2. `FLASH_ERASE` the image range, rounded up to 4 KiB. The first erase or write that touches the update image
   also erases the header sector (if it holds a valid header), so an interrupted update never leaves a valid
   header pointing at a half-written image.
3. `FLASH_WRITE` in chunks of at most 1020 data bytes. Every write is read back and compared;
   a mismatch returns `MGMT_ST_IO`.
4. `FLASH_CRC32` over the image and compare with the host's CRC.
5. `IMAGE_COMMIT addr len crc version`: the firmware recomputes the CRC over flash and, only on a match,
   erases the header sector and writes and verifies the header. A mismatch returns `MGMT_ST_BAD_ARG` and
   leaves the header untouched.
6. `FLASH_RELEASE reconfigure=1`: the FPGA boots from the new image.

`--golden` (host) = acquire with `MGMT_FLASH_F_GOLDEN`, target address 0x800000 (multiboot) or 0x000000 (single
image). An erase, write or `IMAGE_COMMIT` overlapping the golden region without the flag returns
`MGMT_ST_PROTECTED`: with multiboot that is [0x800000, 0xFFF000), so a normal update (which targets
[0, 0x800000)) can never reach the golden image, even with a wild address; in the single-image layout it is the
whole image area [0, 0xFFF000), so every update of the single image must be acquired with
`MGMT_FLASH_F_GOLDEN` (the CLI and host tool do this automatically and print a warning). The header sector
0xFFF000 is writable only through `IMAGE_COMMIT` in both layouts.

No-brick guarantee (multiboot): an update only erases and writes [0, 0x800000) and drops the header first. If
it is interrupted (USB pull, power loss, host crash; the 30 s hold timeout releases the FPGA) the update slot
is partial, the FPGA's load of 0x000000 fails its CRC and it loads the untouched golden image at 0x800000.
The golden image is rewritten only by an explicit `--golden` update.

Recovery if the fallback does not work (single-image layout risk, or an unproven/damaged golden image): there
is no usable bitstream in flash. Recovery is over the RP2040 JTAG path, which works with no bitstream:
`openFPGALoader -c dirtyJtag --vid 0x1209 --pid 0xf1a5 design.fs` loads the FPGA SRAM (add `-f` to write
the config flash through the SPI-over-JTAG bridge once the FPGA is running a bridge design), then repeat the
update. The RP2040 can also rewrite the flash itself while the FPGA is unconfigured (the flash window runs with
the FPGA core rails off, C3), so `flash write --golden` works on a board that does not boot. If the RP2040 firmware
itself is damaged, use BOOTSEL (section 7) and copy a UF2.

A flash command arriving after the RP2040 lost the bus (FPGA power off, `FPGA_RECONFIG`, a power fault, or
the console `fpga power off|reconfig` commands) returns `MGMT_ST_NOT_OWNER`: ownership is dropped whenever the
bus is handed back.

Hold idle timeout: `FLASH_HOLD_IDLE_TIMEOUT_MS` = 30000. If the host sends no management frame for 30 s
while the flash is acquired (USB unplugged mid-update), the firmware releases the FPGA with reconfigure
(no header is written, and the old header was already erased by the first erase/write, so `IMAGE_INFO`
reports no valid header; with multiboot the FPGA falls back to the golden image).

## 6. Deny reasons and LED meaning

`sfp_deny_t` (`mgmt_power_status_t.sfp_deny`):

| value | name | meaning |
|---|---|---|
| 0 | `SFP_DENY_NONE` | TX allowed |
| 1 | `SFP_DENY_MODULE_POWER` | module declares more than the static 1500 mW budget |
| 2 | `SFP_DENY_HOST_POWER` | module declares more than the USB-C derived budget |
| 3 | `SFP_DENY_MODULE_UNREADABLE` | EEPROM unreadable or bad checksum after retries |
| 4 | `SFP_DENY_RAILS_DOWN` | FPGA rails not good, cage power held off |

`mgmt_power_status_t.advert` (`usbc_advert_t`) and `.orient` (`usbc_orient_t`):

| field | value | name | meaning |
|---|---|---|---|
| advert | 0 | `USBC_ADV_NONE` | no Rp / unreadable, treated as default power |
| advert | 1 | `USBC_ADV_DEFAULT` | USB default current |
| advert | 2 | `USBC_ADV_1A5` | 1.5 A |
| advert | 3 | `USBC_ADV_3A0` | 3.0 A |
| orient | 0 | `USBC_ORIENT_UNKNOWN` | not attached / undefined |
| orient | 1 | `USBC_ORIENT_CC1` | active CC1 (lane 0) |
| orient | 2 | `USBC_ORIENT_CC2` | active CC2 (lane 1) |
| orient | 3 | `USBC_ORIENT_ACCESSORY` | Rp on both CC pins |

Budgets: host 1.5 A 7500 mW, 3.0 A 15000 mW; SFP budget = min(1500, host - 2500). A Default or no-Rp
advert is 4500 mW only while the FPGA reports a SuperSpeed U0 link (C4 `usb_status.u0`, read by the heartbeat;
`mgmt_power_status_t.usb_u0`), otherwise 2500 mW, which leaves an SFP budget of 0: the SFP stays off. Link
loss lowers the budget again and re-evaluates the SFP. Without a `usb_status` CSR in the build's `csr.h` the
link is never reported up.

SFP power policy: the cage load switch is closed only for a module that fits the budget, or whose class is
not yet known while the budget covers SFF-8431 level 1 (1000 mW, the inrush state). The class is read from A0h
unpowered when the module allows it, else with the cage powered at level 1 for the read only; a module that
does not fit is powered off again (state `SFP_ST_DENIED`). Any budget change re-evaluates: over budget
powers the cage off, a denied module that fits again is powered and re-identified.
`USB_LANE_SEL` (RP2040 to FPGA) = 0 for CC1 orientation, 1 for CC2.

LEDs (square waves are on at the start of each period):

| LED | state | pattern |
|---|---|---|
| status | FAULT | 8 Hz |
| status | HOLD (flash update) | 4 Hz |
| status | CONFIG_FAILED | 2 Hz |
| status | RUNNING | solid; double blink every 1 s if the FPGA `ctrl_id` is wrong |
| status | OFF | 50 ms blip every 2 s |
| status | powering / configuring / unconfigured | 1 Hz |
| status | safe mode | 2.5 Hz |
| link (not fitted on rev A) | READY | solid, or 1 Hz with RX_LOS |
| link | `SFP_DENY_HOST_POWER` | triple blink every 2 s |
| link | other deny, or SFP error | 8 Hz |

## 7. Recovery paths

Watchdog: `WATCHDOG_TIMEOUT_MS` = 2000, fed by the main loop and every long-operation yield. After
`SAFE_MODE_WD_RESETS` = 3 watchdog resets within `SAFE_MODE_WINDOW_S` = 60 the firmware boots into safe mode:
USB (management, console, DirtyJTAG) stays up, FPGA and SFP power stay off, and `FLASH_ACQUIRE`,
`FPGA_RECONFIG`, `FPGA_POWER on` and `SFP_CTRL` answer `MGMT_ST_BUSY` (the console refuses the same). Leave
safe mode with `REBOOT 0` (or a power cycle).

Recovering a bricked single-image board: see the "Single-image layout risk" paragraph in section 5
(JTAG SRAM load with openFPGALoader through the DirtyJTAG interface, then reflash).

Ways into the UF2 bootloader (BOOTSEL), five paths:

1. the BOOTSEL button on the board (ROM, works even with dead firmware);
2. `MGMT_CMD_REBOOT` with `mode = 1` (console command `bootsel`);
3. a 1200 baud line-coding touch on the console CDC port;
4. DirtyJTAG `DJ_CMD_GOTOBOOTLOADER` (0x08);
5. the pico-sdk reset interface: `picotool reboot -f -u --vid 0x1209 --pid 0xf1a5`.

## 8. Using the other interfaces

JTAG / FPGA programming goes through openFPGALoader against the DirtyJTAG interface:

```
openFPGALoader -c dirtyJtag --vid 0x1209 --pid 0xf1a5 --detect
```

The FPGA register bus (C2) is bridged 1:1 to the second CDC-ACM port while the host holds DTR:

```
litex_server --uart --uart-port /dev/ttyACMx --uart-baudrate 3000000
```

## 9. Versioning

`MGMT_PROTO_VERSION` is bumped on every incompatible change (command semantics, struct layout, framing).
Version 2 added `POWER_STATUS`, `IMAGE_COMMIT`, `IMAGE_INFO`, the `FLASH_ACQUIRE` flags byte and
changed flash write semantics (verify-after-write, protected regions). New optional commands may be
added without a bump; hosts must treat `MGMT_ST_BAD_CMD` as "not supported". Hosts compare
`INFO.proto_version` to the version they were built for and refuse to continue on a mismatch.
