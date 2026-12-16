# OpenSFP-USB rev2 — RP2040 management MCU firmware (pico-sdk + TinyUSB).
#
#   source /opt/pico/env.sh            # from tools/bootstrap-rp2040.sh (PICO_SDK_PATH, picotool_DIR)
#   cmake -S firmware/rp2040 -B firmware/rp2040/build -G Ninja && cmake --build firmware/rp2040/build
#   -> firmware/rp2040/build/opensfp_mgmt.uf2
#
# Host unit tests are a separate (non-SDK) project: firmware/rp2040/tests (see Makefile `test`).
# MIT License
cmake_minimum_required(VERSION 3.13)

# Board: the Pico definition matches the reference RP2040 circuit (12 MHz crystal, W25Q-family
# QSPI boot flash). Override the flash size for a W25Q128: -DPICO_FLASH_SIZE_BYTES=16777216.
set(PICO_BOARD pico CACHE STRING "pico-sdk board definition")
set(PICO_PLATFORM rp2040 CACHE STRING "")

include(${CMAKE_CURRENT_LIST_DIR}/pico_sdk_import.cmake)
project(opensfp_mgmt C CXX ASM)
set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
pico_sdk_init()

set(DJTAG_PROTO_VERSION 3 CACHE STRING "DirtyJTAG protocol advertised to openFPGALoader (2 or 3)")
set(MGMT_USB_PID 0xF1A5 CACHE STRING "USB PID (pid.codes VID 0x1209); pid.codes allocation, C6")
set(PICO_FLASH_SIZE_BYTES 16777216 CACHE STRING "RP2040 boot flash size (W25Q128JVSIQ = 16 MiB)")

execute_process(COMMAND git describe --always --dirty --abbrev=10
                WORKING_DIRECTORY ${CMAKE_CURRENT_LIST_DIR}
                OUTPUT_VARIABLE MGMT_BUILD_ID OUTPUT_STRIP_TRAILING_WHITESPACE ERROR_QUIET)
if(NOT MGMT_BUILD_ID)
    set(MGMT_BUILD_ID "unknown")
endif()

set(PORTABLE_SOURCES
    src/console.c src/crc32.c src/djtag.c src/flash_update.c src/fpga_ctrl.c src/fpga_heartbeat.c src/fpga_link.c
    src/frame.c src/jtag_core.c src/led_policy.c src/log.c src/mgmt_if.c src/sfp_ddm.c src/recovery.c src/sfp_mgmt.c src/spi_nor.c src/usbc_power.c src/image_header.c)
set(TARGET_SOURCES src/main.c src/hal_rp2040.c src/usb_descriptors.c)

add_executable(opensfp_mgmt ${PORTABLE_SOURCES} ${TARGET_SOURCES})
# C4: Plan 01's generated CSR header, if present (or an override for testing: EXTRA_CSR_DIR=...).
set(EXTRA_CSR_DIR "" CACHE PATH "extra directory containing csr.h (tests: tests/fixtures)")
set(GEN_CSR_DIR ${CMAKE_CURRENT_LIST_DIR}/../../fpga/rev2/generated)
set(CSR_INCLUDES "")
if(EXTRA_CSR_DIR)
    list(APPEND CSR_INCLUDES ${EXTRA_CSR_DIR})
elseif(EXISTS ${GEN_CSR_DIR}/csr.h)
    list(APPEND CSR_INCLUDES ${GEN_CSR_DIR})
endif()
message(STATUS "csr.h include dirs: [${CSR_INCLUDES}] (empty = fallback ctrl_id @ 0x0, no serial hand-off)")
target_include_directories(opensfp_mgmt PRIVATE src include src/port/rp2040 ${CSR_INCLUDES})
target_compile_definitions(opensfp_mgmt PRIVATE
    DJTAG_PROTO_VERSION=${DJTAG_PROTO_VERSION}
    MGMT_USB_PID=${MGMT_USB_PID}
    MGMT_BUILD_ID="${MGMT_BUILD_ID}"
    PICO_FLASH_SIZE_BYTES=${PICO_FLASH_SIZE_BYTES}
    # pico-sdk runtime reset interface (picotool reboot -f / load -f with --vid/--pid)
    PICO_ENABLE_USB_RESET_VIA_VENDOR_INTERFACE=1
    PICO_USB_RESET_INCLUDE_DEFAULT_APP_DRIVER_CB=1
    PICO_USB_RESET_SUPPORT_MS_OS_20_DESCRIPTOR=0   # ours (usb_descriptors.c) covers all interfaces
    PICO_ENABLE_USB_RESET_VIA_BAUD_RATE=0           # main.c implements the 1200-baud touch itself
    PICO_USB_RESET_BOOTSEL_ACTIVITY_LED=25
)
set_source_files_properties(${PORTABLE_SOURCES} ${TARGET_SOURCES} PROPERTIES
    COMPILE_OPTIONS "-Wall;-Wextra;-Werror;-Wno-unused-parameter")

target_link_libraries(opensfp_mgmt PRIVATE
    pico_stdlib pico_unique_id pico_usb_reset tinyusb_device
    hardware_adc hardware_i2c hardware_spi hardware_uart hardware_watchdog)

pico_set_program_name(opensfp_mgmt "opensfp_mgmt")
pico_set_program_description(opensfp_mgmt "OpenSFP-USB rev2 RP2040 management: DirtyJTAG + CDC + mgmt")
pico_set_program_version(opensfp_mgmt "${MGMT_BUILD_ID}")
pico_enable_stdio_usb(opensfp_mgmt 0)
pico_enable_stdio_uart(opensfp_mgmt 0)
pico_add_extra_outputs(opensfp_mgmt)
