# OpenSFP-USB — Infineon EZ-USB FX20 (CYUSB4024-FCAXI) ARM Cortex-M4F Firmware Makefile

ARM_CC      = arm-none-eabi-gcc
ARM_OBJCOPY = arm-none-eabi-objcopy
ARM_SIZE    = arm-none-eabi-size
HOST_CC     = gcc

BUILD       = build
COMMON_SRCS = src/cdc_ncm.c src/sfp_ddm.c src/tlk10232.c src/usb_descriptors.c
ARM_SRCS    = $(COMMON_SRCS) src/main.c

ARM_CFLAGS  = -mcpu=cortex-m4 -mthumb -mfpu=fpv4-sp-d16 -mfloat-abi=hard \
              -O2 -Wall -Wextra -Werror -ffunction-sections -fdata-sections \
              -nostdlib -Iinclude
ARM_LDFLAGS = -T linker/cyusb4024.ld -Wl,--gc-sections -lgcc -lc -lnosys

HOST_CFLAGS = -O2 -Wall -Wextra -Werror -Iinclude

.PHONY: all arm test clean

all: arm test

$(BUILD):
	mkdir -p $(BUILD)

arm: $(BUILD)
	@echo "=== [FIRMWARE ARM] Cross-Compiling CYUSB4024 Cortex-M4F Bare-Metal ELF & BIN ==="
	$(ARM_CC) $(ARM_CFLAGS) $(ARM_SRCS) -o $(BUILD)/opensfp_fx20.elf $(ARM_LDFLAGS)
	$(ARM_OBJCOPY) -O binary $(BUILD)/opensfp_fx20.elf $(BUILD)/opensfp_fx20.bin
	$(ARM_SIZE) $(BUILD)/opensfp_fx20.elf

test: $(BUILD)
	@echo "=== [FIRMWARE TEST] Compiling & Running Host Unit Tests ==="
	$(HOST_CC) $(HOST_CFLAGS) $(COMMON_SRCS) tests/test_firmware.c -o $(BUILD)/test_firmware
	./$(BUILD)/test_firmware

clean:
	rm -rf $(BUILD)/*.elf $(BUILD)/*.bin $(BUILD)/test_firmware
