# OpenSFP-USB rev2

Open-hardware USB-C to SFP+ network adapter: a Gowin GW5AT-15 FPGA terminates USB 3 on its own SerDes lanes and drives an SFP+ cage at 10.3125 Gbps, with an RP2040 as management MCU (JTAG probe, config-flash updater, SFP I2C, console).

**Status (2026-12-16): design and software phase. No board has been ordered or built.** Nothing below is measured on hardware. Rev A is intended as the test platform.

## What it is

- Host sees a standard USB CDC-NCM network adapter (driverless on Linux, Windows 10/11, macOS; Linux is the only one checked in simulation so far, and not yet).
- SFP+ side: 10GBASE-R, plus 1000BASE-X for 1G optics.
- Supported modules: SFF-8472 power class up to 1.5 W (SR/LR optics, passive DAC, 1G SX/LX). Others are refused and `opensfp-ctl` says why.
- Bus powered; default budget 4.5 W (900 mA at 5 V) unless the host advertises more.
- Everything in the FPGA image is open source except vendor-generated SerDes/PLL configuration values. The build uses the closed Gowin EDA tool (free licence, node-locked); no encrypted Gowin IP is used.

## Throughput (honest numbers)

| | USB link | SFP+ link | Expected real throughput | Source |
|---|---|---|---|---|
| **Rev A (GW5AT-15)** | USB 3.2 Gen 1 (5 Gbps) | 10G | **about 3.2 Gbps** | design spec section 2; unmeasured |
| Gen 2 | USB 3.2 Gen 2 | 10G | not on rev A: the datapath does not fit GW5AT-15 | spec section 2: synthesis of Gen 2 needs 46,895 to 55,664 LUT vs 15,120 available |
| Scale-up board (GW5AST-138) | Gen 2 | 10G | target only, not designed | spec section 2 |

The FPGA fit is the main open gate: the Gen 1 datapath synthesised at 20,394 LUT / 46 BSRAM before area reduction, against 15,120 LUT / 35 BSRAM on the device. The target is at most 13,500 LUT and 35 BSRAM with timing met. See `docs/ARCHITECTURE.md` for gate status.

## Repository

| Path | Contents |
|---|---|
| `hardware/rev2/` | KiCad project, verified symbol/footprint library, fab outputs (Plan 02) |
| `fpga/rev2/`, `fpga/gowin_serdes/` | gateware and the TOML-to-CSR SerDes flow (Plan 01) |
| `firmware/rp2040/` | RP2040 management firmware, host unit tests (Plan 03) |
| `software/opensfp-ctl/` | Rust host CLI |
| `sim/` | USB/IP server and gateware-in-the-loop harness for the real Linux `cdc_ncm` driver |
| `docs/` | `ARCHITECTURE.md`, `BRINGUP.md`, `REV1_POSTMORTEM.md`, owner action list |
| `docs/superpowers/` | spec and implementation plans |
| `tools/` | bootstrap scripts, CI, stock/pricing tools, bring-up scripts |

rev1 (FX20 + ECP5 + TLK10232) was abandoned as unorderable; it is kept only at git tag `rev1-final`. See `docs/REV1_POSTMORTEM.md`.

## Build and test

```
make bootstrap     # clone pinned third-party sources, create .venv, install RP2040 toolchain
make test          # no root, no hardware: prints one [tag] PASS/FAIL/SKIP line per subsystem
CI_STRICT=1 bash tools/ci.sh   # fail on any SKIP (a SKIP means "not verified")
sudo make kernel-test          # needs root and the vhci-hcd kernel module
make all           # test + Gowin bitstream + UF2 + fab outputs + release CLI (needs licence)
```

A subsystem missing from the tree prints `SKIP` and is never counted as a pass.

## Host CLI

```
opensfp-ctl status            # firmware/FPGA/SFP state, ctrl_id, update image state
opensfp-ctl sfp info|ddm|tx on|tx off
opensfp-ctl fpga status|reconfig|power on|power off
opensfp-ctl stats             # FPGA usb_*/eth_* counters
opensfp-ctl reg read|write <name|addr> ...
opensfp-ctl flash write <file.fs|file.bin> [--golden] ; flash verify
```

Add `--json` for machine output, `--serial S` with several boards attached, `--mock` for a firmware emulation. On Linux install the udev rule: `sudo cp software/opensfp-ctl/udev/99-opensfp.rules /etc/udev/rules.d/`.

## USB identities

`1209:F1BE` (NCM, "fibre") and `1209:F1A5` (management, "flash") are requested from pid.codes in [pidcodes#1467](https://github.com/pidcodes/pidcodes.github.com/pull/1467) (pending review).

## Licences

Hardware CERN-OHL-S-2.0. Gateware, firmware, software and scripts MIT. Third-party code keeps its own licence: `THIRD_PARTY.md`.
