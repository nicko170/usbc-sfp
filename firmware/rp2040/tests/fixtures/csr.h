/* Fixture in the format LiteX's csr.h generator emits (CSR_<BLOCK>_<REG>_ADDR, byte addresses that
 * include CSR_BASE). Stands in for fpga/rev2/generated/csr.h until Plan 01 produces it. Only the
 * registers the RP2040 firmware consumes (C4) are listed. */
#ifndef __GENERATED_CSR_H
#define __GENERATED_CSR_H
#define CSR_BASE 0xf0000000L
#define CSR_CTRL_BASE (CSR_BASE + 0x0L)
#define CSR_CTRL_ID_ADDR (CSR_BASE + 0x0L)
#define CSR_CTRL_SCRATCH_ADDR (CSR_BASE + 0x4L)
#define CSR_USB_SERIAL0_ADDR (CSR_BASE + 0x1000L)
#define CSR_USB_SERIAL1_ADDR (CSR_BASE + 0x1004L)
#define CSR_USB_STATUS_ADDR (CSR_BASE + 0x1008L)
#define CSR_USB_STATUS_U0_OFFSET 0
#define CSR_USB_STATUS_LANE_OFFSET 1
#define CSR_USB_STATUS_GEN_OFFSET 2
#endif
