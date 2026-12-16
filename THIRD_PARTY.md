# Third-party components

Pins live in `tools/gateware-pins.txt` and `tools/rp2040-pins.txt` (single source of truth); `third_party/` and `vendor/` are never committed. Licences were read from each checkout's licence file on 2026-12-16.

## Gateware / simulation (cloned by `tools/bootstrap-gateware.sh`)

| Project | Repo | Pinned sha | Licence | Use |
|---|---|---|---|---|
| migen | github.com/m-labs/migen | 4c2ae8dfeea37f235b52acb8166f12acaaae4f7c | BSD-2-Clause (M-Labs) | HDL DSL |
| litex | github.com/enjoy-digital/litex | 0795032fce382837c6c8b27ab08e0ea2bf26ecea | BSD-2-Clause | SoC framework, CSR/UARTBone |
| liteiclink | github.com/enjoy-digital/liteiclink | 9ebb1cd86ded2424fc20dee3ba3c379ee25324ad | BSD-2-Clause | SerDes wrappers |
| liteeth | github.com/enjoy-digital/liteeth | 2530a2e31fcf79269d2abed1b3888d3ab5413b3a | BSD-2-Clause | Ethernet MAC |
| litescope | github.com/enjoy-digital/litescope | 1ed85cb16d9a4c2d1f682d2654a6a4762e2ce308 | BSD-2-Clause | logic analyser |
| litedram | github.com/enjoy-digital/litedram | 17c5b519091b4b13e53b3df00c9be17f70139ecd | BSD-2-Clause | LiteX dependency |
| litex-boards | github.com/litex-hub/litex-boards | 9a5961a645f9933d8e36d4e41c268bbf9f836734 | BSD-2-Clause | LiteX dependency |
| pythondata-cpu-vexriscv | github.com/litex-hub/pythondata-cpu-vexriscv | 642ecfed1c84460555d6d803d660cc60cfc1ecb6 | MIT | LiteX dependency |
| pythondata-software-picolibc | github.com/litex-hub/pythondata-software-picolibc | 6a13ccce7c575b32c102dd9dc52178505b81fe39 | BSD (picolibc, mixed permissive) | LiteX dependency |
| pythondata-software-compiler_rt | github.com/litex-hub/pythondata-software-compiler_rt | 6eb76609c9627bf26635e57c63fb22cda7115887 | Apache-2.0 | LiteX dependency |
| pythondata-misc-tapcfg | github.com/litex-hub/pythondata-misc-tapcfg | a12c3f592c99f9c082fdc68c065b81cbd6e6b238 | LGPL-2.1 | Verilator TAP sim only; not linked into any shipped artefact |
| usb3_pipe | github.com/enjoy-digital/usb3_pipe | 5cda2fb7c8f40711869741601528d8e1480ea696 | BSD-2-Clause | USB3 device core, NCM function |
| amaranth | github.com/amaranth-lang/amaranth | 90449f1e6d5abdfb8cac7519ac7b34d83a9f42b7 | BSD-2-Clause | tooling |
| cocotb | github.com/cocotb/cocotb | ae151b30bcd782ad866c93d8cd36ca2220617d02 | BSD-3-Clause | testbenches |
| mecatica-usb | github.com/till-s/mecatica-usb | 5281238d2d7adad0be70dbd3329c3ebedc5053d4 | **EUPL-1.2** | reference reading only (`ref` mode): no code copied or linked |

## RP2040 firmware (cloned by `tools/bootstrap-rp2040.sh`)

| Project | Repo | Pinned sha | Licence |
|---|---|---|---|
| pico-sdk 2.3.1 | github.com/raspberrypi/pico-sdk | 079c6f39023649b154152db30f1d781e884879bc | BSD-3-Clause |
| TinyUSB (pico-sdk submodule) | github.com/hathach/tinyusb | 86ad6e56c1700e85f1c5678607a762cfe3aa2f47 | MIT |
| picotool 2.3.1 | github.com/raspberrypi/picotool | 2041936441b48a3cc53ae3da9e805229fe8f4e18 | BSD-3-Clause |

## Host software (`software/opensfp-ctl`, Cargo.lock)

| Crate | Version | Licence |
|---|---|---|
| nusb | 0.1.14 | MIT OR Apache-2.0 |
| futures-lite | 2.x (see Cargo.lock) | Apache-2.0 OR MIT |

nusb's own transitive dependencies are recorded in `software/opensfp-ctl/Cargo.lock`; audit them with `cargo tree` before a release.

## Not redistributed

- Gowin EDA 1.9.12.04 and its licence: proprietary, installed at `/opt/gowin/current`, never enters the repo.
- Gowin and vendor datasheets/PDFs under `vendor/`: not redistributable, gitignored.
