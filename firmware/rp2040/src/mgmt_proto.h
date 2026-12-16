/* OpenSFP-USB rev2 — management protocol (vendor bulk interface "OpenSFP Mgmt").
 * Framing: frame.h. All payload integers little-endian, structs packed. host/opensfp_mgmt.py
 * mirrors this file; bump MGMT_PROTO_VERSION on any incompatible change.
 * MIT License
 */
#ifndef OPENSFP_MGMT_PROTO_H
#define OPENSFP_MGMT_PROTO_H

#include <stdint.h>

#define MGMT_PROTO_VERSION      2u
#define MGMT_INFO_MAGIC         0x4D46534Fu   /* "OSFM" */

/* commands (request payload -> response payload) */
#define MGMT_CMD_INFO           0x01u  /* -> mgmt_info_t */
#define MGMT_CMD_REBOOT         0x02u  /* u8 mode (0 = restart, 1 = BOOTSEL/UF2) -> - */
#define MGMT_CMD_FLASH_ACQUIRE  0x10u  /* [u8 flags] -> mgmt_flash_info_t (FPGA held in reconfiguration) */
#define MGMT_CMD_FLASH_RELEASE  0x11u  /* u8 reconfigure -> - */
#define MGMT_CMD_FLASH_ERASE    0x12u  /* u32 addr, u32 len (4 KiB aligned) -> - */
#define MGMT_CMD_FLASH_WRITE    0x13u  /* u32 addr, u8 data[] -> - */
#define MGMT_CMD_FLASH_READ     0x14u  /* u32 addr, u16 len -> u8 data[len] */
#define MGMT_CMD_FLASH_CRC32    0x15u  /* u32 addr, u32 len -> u32 crc (CRC-32/ISO-HDLC) */
#define MGMT_CMD_IMAGE_COMMIT   0x16u  /* u32 addr, u32 len, u32 crc32, u32 version -> - (verifies, writes OSFP header) */
#define MGMT_CMD_IMAGE_INFO     0x17u  /* - -> mgmt_image_info_t (header read from flash; needs FLASH_ACQUIRE) */
#define MGMT_CMD_FPGA_STATUS    0x20u  /* - -> mgmt_fpga_status_t */
#define MGMT_CMD_FPGA_RECONFIG  0x21u  /* - -> - */
#define MGMT_CMD_FPGA_POWER     0x22u  /* u8 on -> - */
#define MGMT_CMD_SFP_STATUS     0x30u  /* - -> mgmt_sfp_status_t */
#define MGMT_CMD_SFP_READ       0x31u  /* u8 addr7, u8 offset, u8 len -> u8 data[len] */
#define MGMT_CMD_SFP_CTRL       0x32u  /* u8 tx_disable, u8 rate_policy (0xFF = keep), u16 budget_mw (0 = keep) */
#define MGMT_CMD_POWER_STATUS   0x33u  /* - -> mgmt_power_status_t */
#define MGMT_CMD_FPGA_REG_READ  0x40u  /* u32 byte_addr, u8 count (1..32) -> u32 words[count] */
#define MGMT_CMD_FPGA_REG_WRITE 0x41u  /* u32 byte_addr, u32 words[1..32] -> - */

#define MGMT_FLASH_F_GOLDEN     0x01u  /* FLASH_ACQUIRE flag: allow writing the golden region */

/* response status */
#define MGMT_ST_OK              0u
#define MGMT_ST_BAD_CMD         1u
#define MGMT_ST_BAD_LEN         2u
#define MGMT_ST_BAD_ARG         3u
#define MGMT_ST_NOT_OWNER       4u   /* flash command without FLASH_ACQUIRE */
#define MGMT_ST_IO              5u
#define MGMT_ST_TIMEOUT         6u
#define MGMT_ST_BUSY            7u
#define MGMT_ST_UNSUPPORTED     8u
#define MGMT_ST_NO_DEVICE       9u
#define MGMT_ST_PROTECTED       10u

#pragma pack(push, 1)
typedef struct {
    uint32_t magic;            /* MGMT_INFO_MAGIC */
    uint16_t fw_version;       /* major << 8 | minor */
    uint16_t proto_version;
    uint16_t max_payload;
    uint8_t  djtag_version;
    uint8_t  reserved;
    char     build[24];        /* NUL padded */
} mgmt_info_t;

typedef struct {
    uint8_t  jedec[3];
    uint8_t  sr1;
    uint32_t size;
} mgmt_flash_info_t;

typedef struct {
    uint8_t  state;            /* fpga_state_t */
    uint8_t  done;
    uint8_t  ready;
    uint8_t  flash_owned;
    uint32_t configs_ok;
    uint32_t config_failures;
    uint32_t power_faults;
    uint32_t last_config_ms;
} mgmt_fpga_status_t;

#define MGMT_SFP_F_INFO         (1u << 0)
#define MGMT_SFP_F_DDM          (1u << 1)
#define MGMT_SFP_F_TX_DISABLED  (1u << 2)
#define MGMT_SFP_F_POWER_DENIED (1u << 3)
#define MGMT_SFP_F_RX_LOS       (1u << 4)
#define MGMT_SFP_F_TX_FAULT     (1u << 5)
#define MGMT_SFP_F_RATE_HIGH    (1u << 6)
#define MGMT_SFP_F_10G          (1u << 7)
typedef struct {
    uint8_t  state;            /* sfp_state_t */
    uint8_t  flags;            /* MGMT_SFP_F_* */
    uint8_t  power_level;
    uint8_t  connector;
    int32_t  temp_mC;
    uint32_t vcc_mV;
    uint32_t tx_bias_uA;
    uint32_t tx_power_nW;
    uint32_t rx_power_nW;
    uint16_t alarm_flags;
    uint16_t warn_flags;
    uint16_t wavelength_nm;
    uint16_t br_nominal_mbd;
    char     vendor[16];
    char     part[16];
    char     serial[16];
    char     rev[4];
    uint32_t insertions;
    uint32_t i2c_errors;
} mgmt_sfp_status_t;
typedef struct {
    uint8_t  header[28];       /* image_header_t as stored in flash (little-endian) */
    uint8_t  valid;            /* 1 = magic + header CRC ok */
} mgmt_image_info_t;

typedef struct {
    uint16_t cc1_mV, cc2_mV;
    uint8_t  advert;           /* usbc_advert_t: 0 none, 1 default, 2 1.5 A, 3 3.0 A */
    uint8_t  orient;           /* usbc_orient_t: 0 unknown, 1 CC1, 2 CC2, 3 debug accessory (Rp on both) */
    uint8_t  sfp_deny;         /* sfp_deny_t */
    uint8_t  usb_u0;           /* 1 = FPGA reports a SuperSpeed U0 link (raises the Default/no-Rp budget) */
    uint16_t host_budget_mw, sfp_budget_mw;
    uint16_t module_max_mw;    /* power the inserted module declares (0 = none/unknown) */
    uint16_t reserved2;
} mgmt_power_status_t;
#pragma pack(pop)

_Static_assert(sizeof(mgmt_info_t) == 36, "mgmt_info_t layout");
_Static_assert(sizeof(mgmt_flash_info_t) == 8, "mgmt_flash_info_t layout");
_Static_assert(sizeof(mgmt_fpga_status_t) == 20, "mgmt_fpga_status_t layout");
_Static_assert(sizeof(mgmt_sfp_status_t) == 92, "mgmt_sfp_status_t layout");
_Static_assert(sizeof(mgmt_image_info_t) == 29, "mgmt_image_info_t layout");
_Static_assert(sizeof(mgmt_power_status_t) == 16, "mgmt_power_status_t layout");

#endif
