/* OpenSFP-USB — Infineon EZ-USB FX20 (CYUSB4024-FCAXI) Linker Script
 * ARM Cortex-M4F Core:
 *   512 KB Internal Flash   @ 0x10000000
 *   128 KB System SRAM      @ 0x08000000
 *     1 MB HB-DMA SRAM      @ 0x1C000000 (CDC-NCM NTB-16 Zero-Copy Ring Buffers)
 * MIT License
 */

ENTRY(Reset_Handler)

MEMORY
{
    FLASH   (rx)  : ORIGIN = 0x10000000, LENGTH = 512K
    SRAM    (rwx) : ORIGIN = 0x08000000, LENGTH = 128K
    HBDMA   (rw)  : ORIGIN = 0x1C000000, LENGTH = 1024K
}

_estack = ORIGIN(SRAM) + LENGTH(SRAM);

SECTIONS
{
    .isr_vector :
    {
        . = ALIGN(4);
        KEEP(*(.isr_vector))
        . = ALIGN(4);
    } > FLASH

    .text :
    {
        . = ALIGN(4);
        *(.text*)
        *(.rodata*)
        . = ALIGN(4);
        _etext = .;
    } > FLASH

    _sidata = LOADADDR(.data);

    .data :
    {
        . = ALIGN(4);
        _sdata = .;
        *(.data*)
        . = ALIGN(4);
        _edata = .;
    } > SRAM AT > FLASH

    .bss :
    {
        . = ALIGN(4);
        _sbss = .;
        *(.bss*)
        *(COMMON)
        . = ALIGN(4);
        _ebss = .;
    } > SRAM

    .hbdma (NOLOAD) :
    {
        . = ALIGN(64);
        _shbdma = .;
        *(.hbdma*)
        . = ALIGN(64);
        _ehbdma = .;
    } > HBDMA
}
