# Host-side unit tests for the RP2040 management firmware (plain gcc, no pico-sdk).
#   cmake -S firmware/rp2040/tests -B firmware/rp2040/tests/build && cmake --build ... && ctest
# MIT License
cmake_minimum_required(VERSION 3.13)
project(opensfp_mgmt_tests C)
set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
enable_testing()

set(SRC ${CMAKE_CURRENT_LIST_DIR}/../src)
add_compile_options(-Wall -Wextra -Werror -Wno-unused-parameter -g -O1
                    -fsanitize=address,undefined -fno-sanitize-recover=all)
add_link_options(-fsanitize=address,undefined)
include_directories(${SRC} ${CMAKE_CURRENT_LIST_DIR}/../include ${CMAKE_CURRENT_LIST_DIR}
                    ${CMAKE_CURRENT_LIST_DIR}/port)   # port/jtag_port.h -> TAP simulator

add_executable(test_sfp_ddm test_sfp_ddm.c ${SRC}/sfp_ddm.c)
target_link_libraries(test_sfp_ddm m)

add_executable(test_jtag test_jtag.c tap_sim.c ${SRC}/jtag_core.c ${SRC}/djtag.c)

add_executable(test_flash_update test_flash_update.c nor_sim.c
               ${SRC}/crc32.c ${SRC}/frame.c ${SRC}/spi_nor.c ${SRC}/flash_update.c ${SRC}/image_header.c ${SRC}/mgmt_if.c
               ${SRC}/fpga_ctrl.c ${SRC}/fpga_link.c ${SRC}/sfp_mgmt.c ${SRC}/sfp_ddm.c)

add_executable(test_mgmt test_mgmt.c
               ${SRC}/sfp_mgmt.c ${SRC}/sfp_ddm.c ${SRC}/fpga_ctrl.c ${SRC}/fpga_link.c ${SRC}/console.c
               ${SRC}/log.c ${SRC}/mgmt_if.c ${SRC}/frame.c ${SRC}/crc32.c ${SRC}/flash_update.c ${SRC}/image_header.c
               ${SRC}/spi_nor.c ${SRC}/jtag_core.c ${SRC}/djtag.c tap_sim.c)

# HAL against a GPIO-recording mock of the pico-sdk (C3 pin-state tests)
add_executable(test_hal_pins test_hal_pins.c mock_pico.c ${SRC}/hal_rp2040.c ${SRC}/fpga_ctrl.c ${SRC}/sfp_mgmt.c ${SRC}/sfp_ddm.c)
target_include_directories(test_hal_pins BEFORE PRIVATE ${CMAKE_CURRENT_LIST_DIR}/mock_pico)

add_executable(test_board_pins_placeholder test_board_pins.c)
target_compile_definitions(test_board_pins_placeholder PRIVATE BOARD_PINS_FORCE_PLACEHOLDER=1)
add_executable(test_board_pins_generated test_board_pins.c)
target_include_directories(test_board_pins_generated BEFORE PRIVATE ${CMAKE_CURRENT_LIST_DIR}/fixtures)

set(POLICY_SRC ${SRC}/usbc_power.c ${SRC}/sfp_mgmt.c ${SRC}/sfp_ddm.c ${SRC}/mgmt_if.c ${SRC}/frame.c
               ${SRC}/crc32.c ${SRC}/flash_update.c ${SRC}/image_header.c ${SRC}/spi_nor.c ${SRC}/fpga_ctrl.c ${SRC}/fpga_link.c)
add_executable(test_power_policy test_power_policy.c ${POLICY_SRC})
add_executable(test_power_policy_base4000 test_power_policy.c ${SRC}/usbc_power.c)
target_compile_definitions(test_power_policy_base4000 PRIVATE BASE_OVERRIDE_TEST=1 USBC_BOARD_BASE_MW=4000)
target_include_directories(test_power_policy_base4000 PRIVATE ${SRC})

set(LAYOUT_SRC ${SRC}/crc32.c ${SRC}/spi_nor.c ${SRC}/flash_update.c ${SRC}/image_header.c)
add_executable(test_flash_layout_mb1 test_flash_layout.c nor_sim.c ${LAYOUT_SRC})
target_compile_definitions(test_flash_layout_mb1 PRIVATE FLASH_MULTIBOOT=1)
add_executable(test_flash_layout_mb0 test_flash_layout.c nor_sim.c ${LAYOUT_SRC})
target_compile_definitions(test_flash_layout_mb0 PRIVATE FLASH_MULTIBOOT=0)

add_executable(test_heartbeat test_heartbeat.c uartbone_sim.c
               ${SRC}/fpga_heartbeat.c ${SRC}/fpga_link.c ${SRC}/log.c)
target_include_directories(test_heartbeat PRIVATE ${CMAKE_CURRENT_LIST_DIR}/fixtures)
add_executable(test_heartbeat_nocsr test_heartbeat_nocsr.c uartbone_sim.c
               ${SRC}/fpga_heartbeat.c ${SRC}/fpga_link.c ${SRC}/log.c)

add_executable(test_led_recovery test_led_recovery.c ${SRC}/led_policy.c ${SRC}/recovery.c
               ${SRC}/console.c ${SRC}/mgmt_if.c ${SRC}/sfp_mgmt.c ${SRC}/sfp_ddm.c ${SRC}/fpga_ctrl.c
               ${SRC}/fpga_link.c ${SRC}/log.c ${SRC}/frame.c ${SRC}/crc32.c ${SRC}/flash_update.c
               ${SRC}/image_header.c ${SRC}/spi_nor.c ${SRC}/jtag_core.c ${SRC}/djtag.c tap_sim.c)

foreach(t test_led_recovery test_heartbeat test_heartbeat_nocsr test_flash_layout_mb1 test_flash_layout_mb0 test_power_policy test_power_policy_base4000 test_board_pins_placeholder test_board_pins_generated test_sfp_ddm test_jtag test_flash_update test_mgmt test_hal_pins)
    add_test(NAME ${t} COMMAND ${t})
endforeach()

# DirtyJTAG against the real openFPGALoader (libusb LD_PRELOAD shim, see ofl_shim/)
find_path(LIBUSB_INCLUDE_DIR libusb.h PATH_SUFFIXES libusb-1.0)
add_library(ofl_djtag_shim SHARED ofl_shim/libusb_shim.c tap_sim.c ${SRC}/djtag.c ${SRC}/jtag_core.c)
set_target_properties(ofl_djtag_shim PROPERTIES COMPILE_OPTIONS "-Wall;-Wextra;-Werror;-Wno-unused-parameter;-g;-O1;-fPIC"
                      LINK_OPTIONS "" POSITION_INDEPENDENT_CODE ON)
target_compile_definitions(ofl_djtag_shim PRIVATE OFL_SHIM=1)
target_include_directories(ofl_djtag_shim PRIVATE ${LIBUSB_INCLUDE_DIR})
add_test(NAME openfpgaloader_detect COMMAND bash ${CMAKE_CURRENT_LIST_DIR}/test_openfpgaloader.sh $<TARGET_FILE:ofl_djtag_shim>)
set_tests_properties(openfpgaloader_detect PROPERTIES SKIP_RETURN_CODE 77 TIMEOUT 120)

find_package(Python3 COMPONENTS Interpreter)
if(Python3_FOUND)
    add_test(NAME proto_doc COMMAND ${Python3_EXECUTABLE} -I ${CMAKE_CURRENT_LIST_DIR}/check_proto_doc.py)
    add_test(NAME identity COMMAND ${Python3_EXECUTABLE} -I ${CMAKE_CURRENT_LIST_DIR}/test_identity.py)
    add_test(NAME host_tool_selftest
             COMMAND ${Python3_EXECUTABLE} -I ${CMAKE_CURRENT_LIST_DIR}/../host/opensfp_mgmt.py selftest)
endif()
