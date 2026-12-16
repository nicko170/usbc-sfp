/* OpenSFP-USB — Shared Firmware Protocol, Register Map & API Definitions
 * Target: Infineon EZ-USB FX20 (CYUSB4024-FCAXI, ARM Cortex-M4F)
 * MIT License
 */

#ifndef OPENSFP_FW_H
#define OPENSFP_FW_H

#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>

/* ---- USB VID/PID (pid.codes open-source test/dev space) ---- */
#define OPENSFP_USB_VID         0x1209u
#define OPENSFP_USB_PID         0x5346u  /* "SF" */
#define OPENSFP_FW_VERSION      0x0100u

/* ---- ECP5 FPGA SPI Control Register Map (matches fpga/rtl/spi_ctrl_slave.v) ---- */
#define FPGA_REG_MAGIC_ID       0x00u
#define FPGA_REG_FW_VERSION     0x01u
#define FPGA_REG_CTRL           0x02u
#define FPGA_REG_STATUS         0x03u
#define FPGA_REG_MDIO_ADDR      0x04u
#define FPGA_REG_MDIO_CMD       0x05u
#define FPGA_REG_I2C_CMD        0x06u
#define FPGA_REG_I2C_RDATA      0x07u
#define FPGA_REG_STAT_TX_FRAMES 0x08u
#define FPGA_REG_STAT_TX_BYTES  0x09u
#define FPGA_REG_STAT_RX_FRAMES 0x0Au
#define FPGA_REG_STAT_RX_CRCERR 0x0Bu
#define FPGA_REG_STAT_RX_BYTES  0x0Cu

#define FPGA_MAGIC_EXPECTED     0x53465031u /* "SFP1" */

#define FPGA_CTRL_TX_DISABLE    (1u << 0)
#define FPGA_CTRL_MAC_LOOPBACK  (1u << 1)
#define FPGA_CTRL_SFP_RS0       (1u << 2)
#define FPGA_CTRL_SFP_RS1       (1u << 3)

#define FPGA_STAT_XAUI_ALIGNED  (1u << 0)
#define FPGA_STAT_SFP_MOD_ABS   (1u << 1)
#define FPGA_STAT_SFP_RX_LOS    (1u << 2)
#define FPGA_STAT_SFP_TX_FAULT  (1u << 3)
#define FPGA_STAT_MDIO_BUSY     (1u << 4)
#define FPGA_STAT_I2C_BUSY      (1u << 5)
#define FPGA_STAT_I2C_ACK_ERR   (1u << 6)

/* ---- USB Vendor Control Request Codes (bRequest on Interface 2) ---- */
#define VREQ_GET_INFO           0x01u
#define VREQ_GET_STATUS         0x02u
#define VREQ_GET_STATS          0x03u
#define VREQ_SFP_READ_A0        0x10u
#define VREQ_SFP_READ_A2        0x11u
#define VREQ_SFP_SET_CTRL       0x12u
#define VREQ_MDIO_READ          0x20u
#define VREQ_MDIO_WRITE         0x21u
#define VREQ_SET_LINK_MODE      0x22u  /* 0=10GBASE-R, 1=1000BASE-X, 2=Loopback */

/* ---- USB CDC-NCM (NTB-16) Framing Structures (USB-IF CDC-NCM 1.0) ---- */
#define NCM_NTH16_SIG           0x484D434Eu  /* "NCMH" little-endian */
#define NCM_NDP16_SIG_NO_CRC    0x304D434Eu  /* "NCM0" little-endian */
#define NCM_MAX_DATAGRAMS       16u
#define NCM_NTB_MAX_SIZE        16384u

typedef struct __attribute__((packed)) {
    uint32_t dwSignature;
    uint16_t wHeaderLength;
    uint16_t wSequence;
    uint16_t wBlockLength;
    uint16_t wNdpIndex;
} ncm_nth16_t;

typedef struct __attribute__((packed)) {
    uint16_t wDatagramIndex;
    uint16_t wDatagramLength;
} ncm_dpe16_t;

typedef struct __attribute__((packed)) {
    uint32_t dwSignature;
    uint16_t wLength;
    uint16_t wNextNdpIndex;
    ncm_dpe16_t dpe[NCM_MAX_DATAGRAMS + 1u]; /* null-terminated */
} ncm_ndp16_t;

/* ---- SFF-8472 SFP+ Decoded Telemetry ---- */
typedef struct {
    char     vendor_name[17];
    char     vendor_pn[17];
    char     vendor_sn[17];
    char     vendor_rev[5];
    uint16_t wavelength_nm;
    uint8_t  transceiver_10g;
    uint8_t  connector_type;
    bool     ddm_supported;
    bool     checksum_base_ok;
    bool     checksum_ext_ok;
    /* Live DDM readings (fixed-point milli-units for zero-float determinism) */
    int32_t  temp_mC;         /* millidegrees C (e.g. 42500 = 42.5 C) */
    uint32_t vcc_mV;          /* millivolts (e.g. 3310 = 3.310 V) */
    uint32_t tx_bias_uA;      /* microamps (e.g. 6400 = 6.40 mA) */
    uint32_t tx_power_nW;     /* nanowatts (100 nW LSB -> e.g. 500000 nW = -3.0 dBm) */
    uint32_t rx_power_nW;     /* nanowatts */
    uint16_t alarm_flags;
    uint16_t warn_flags;
} sfp_telemetry_t;

/* ---- TI TLK10232 Clause 45 Register Map (Datasheet SLLSEE1) ---- */
#define TLK_MMD_PMA             0x01u
#define TLK_MMD_PCS             0x03u
#define TLK_MMD_AN              0x07u
#define TLK_MMD_VENDOR          0x1Eu

#define TLK_REG_GLOBAL_CTRL_1   0x0000u
#define TLK_REG_CHANNEL_CTRL_1  0x0001u
#define TLK_REG_HS_SERDES_CTRL1 0x0002u
#define TLK_REG_HS_SERDES_CTRL2 0x0003u
#define TLK_REG_LS_SERDES_CTRL1 0x0004u
#define TLK_REG_CHANNEL_STATUS1 0x000Fu
#define TLK_REG_CLK_CTRL        0x001Du

typedef enum {
    TLK_MODE_10GBASE_R = 0,
    TLK_MODE_1000BASE_X = 1,
    TLK_MODE_DEEP_LOOPBACK = 2
} tlk_mode_t;

/* ---- Hardware Abstraction Layer Callbacks (Mockable in Host Unit Tests!) ---- */
typedef struct {
    int  (*mdio_write)(uint8_t prtad, uint8_t devad, uint16_t reg, uint16_t val);
    int  (*mdio_read)(uint8_t prtad, uint8_t devad, uint16_t reg, uint16_t *val);
    int  (*i2c_read)(uint8_t dev_addr7, uint8_t reg_addr, uint8_t *val);
    void (*delay_ms)(uint32_t ms);
} opensfp_hal_t;

/* ---- Module APIs ---- */
/* CDC-NCM NTB-16 Engine */
typedef struct {
    uint8_t *buf;
    size_t   cap;
    size_t   data_offset;
    uint16_t seq;
    uint16_t count;
    ncm_dpe16_t dpes[NCM_MAX_DATAGRAMS];
} ncm_builder_t;

void   ncm_builder_init(ncm_builder_t *b, uint8_t *buf, size_t cap, uint16_t seq);
int    ncm_builder_add_frame(ncm_builder_t *b, const uint8_t *frame, uint16_t len);
size_t ncm_builder_finish(ncm_builder_t *b);

typedef void (*ncm_frame_cb_t)(const uint8_t *frame, uint16_t len, void *ctx);
int    ncm_parse_ntb16(const uint8_t *ntb, size_t ntb_len, ncm_frame_cb_t cb, void *ctx);

/* SFF-8472 SFP+ Parser */
bool   sfp_verify_checksum(const uint8_t *page, size_t start, size_t len, uint8_t expected);
void   sfp_parse_a0(const uint8_t a0[128], sfp_telemetry_t *out);
void   sfp_parse_a2(const uint8_t a2[128], sfp_telemetry_t *out);
int32_t sfp_nw_to_mdbm(uint32_t power_nw); /* millidBm (e.g. -3010 = -3.01 dBm) */

/* TI TLK10232 PHY Driver */
int    tlk10232_init(const opensfp_hal_t *hal, uint8_t prtad, tlk_mode_t mode);
int    tlk10232_get_link_up(const opensfp_hal_t *hal, uint8_t prtad, bool *link_up);

/* USB Descriptors */
extern const uint8_t opensfp_usb_dev_desc[18];
extern const uint8_t opensfp_usb_bos_desc[42];
extern const uint8_t opensfp_usb_cfg_desc[];
extern const size_t  opensfp_usb_cfg_desc_len;

#endif /* OPENSFP_FW_H */
