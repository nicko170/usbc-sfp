/* OpenSFP-USB rev2 — SFF-8472 SFP/SFP+ EEPROM (A0h) and digital diagnostics (A2h) decoding.
 *
 * Ported from the rev1 FX20 firmware (firmware/src/sfp_ddm.c, MIT, host-tested) and extended:
 *   - full A0h identification incl. date code, options, power level, diagnostics type bits
 *   - externally calibrated modules (A0h[92] bit 4) via the A2h[56..91] calibration constants
 *   - A2h alarm/warning thresholds and CC_DMI checksum, status/control byte 110
 *   - more accurate nW -> milli-dBm conversion (table interpolation, < 0.005 dB error; the rev1
 *     quadratic had up to ~0.08 dB error mid-octave)
 * Pure functions, no I/O: everything here runs unchanged in the host unit tests.
 * MIT License
 */
#ifndef OPENSFP_SFP_DDM_H
#define OPENSFP_SFP_DDM_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define SFP_I2C_ADDR_A0   0x50u
#define SFP_I2C_ADDR_A2   0x51u

/* A0h[92] Diagnostic Monitoring Type */
#define SFP_DIAG_ADDR_CHANGE_REQ   (1u << 2)
#define SFP_DIAG_RX_PWR_AVERAGE    (1u << 3)   /* 1 = average power, 0 = OMA */
#define SFP_DIAG_EXT_CAL           (1u << 4)
#define SFP_DIAG_INT_CAL           (1u << 5)
#define SFP_DIAG_DDM_IMPLEMENTED   (1u << 6)
/* A0h[93] Enhanced Options */
#define SFP_ENH_SOFT_RS            (1u << 3)
#define SFP_ENH_SOFT_TX_DISABLE    (1u << 6)
#define SFP_ENH_ALARM_FLAGS        (1u << 7)
/* A2h[110] Status/Control */
#define SFP_SC_DATA_NOT_READY      (1u << 0)
#define SFP_SC_RX_LOS              (1u << 1)
#define SFP_SC_TX_FAULT            (1u << 2)
#define SFP_SC_SOFT_RS0            (1u << 3)
#define SFP_SC_RS0_STATE           (1u << 4)
#define SFP_SC_SOFT_TX_DISABLE     (1u << 6)
#define SFP_SC_TX_DISABLE_STATE    (1u << 7)
/* A2h[118] Extended Control/Status */
#define SFP_EXT_POWER_LEVEL_SELECT (1u << 0)
#define SFP_EXT_POWER_LEVEL_STATE  (1u << 1)
#define SFP_EXT_SOFT_RS1           (1u << 3)

/* Static identification (A0h lower page). */
typedef struct {
    uint8_t  identifier;          /* [0] 0x03 = SFP/SFP+ */
    uint8_t  ext_identifier;      /* [1] */
    uint8_t  connector_type;      /* [2] 0x07 = LC, 0x21 = copper pigtail (DAC) ... */
    uint8_t  transceiver[8];      /* [3..10] compliance codes; [3] bits 7..4 = 10G Ethernet */
    uint8_t  encoding;            /* [11] */
    uint16_t br_nominal_mbd;      /* [12] * 100 MBd (or [66] * 250 MBd when [12] == 0xFF) */
    uint8_t  rate_identifier;     /* [13] */
    uint16_t length_smf_m;        /* [14] km*1000 or [15]*100 m */
    uint16_t length_om3_m;        /* [19] * 10 m */
    uint16_t wavelength_nm;       /* [60..61] (or copper compliance if [8] bit 2/3 set) */
    char     vendor_name[17];     /* [20..35] */
    uint8_t  vendor_oui[3];       /* [37..39] */
    char     vendor_pn[17];       /* [40..55] */
    char     vendor_rev[5];       /* [56..59] */
    char     vendor_sn[17];       /* [68..83] */
    char     date_code[9];        /* [84..91] YYMMDDLL */
    uint8_t  options[2];          /* [64..65] */
    uint8_t  diag_type;           /* [92] */
    uint8_t  enhanced_options;    /* [93] */
    uint8_t  sff8472_compliance;  /* [94] */
    uint8_t  power_level;         /* 1, 2, 3 (=2.0 W), 4 (= "high power", [64] bits 7..6 != 0) */
    uint16_t max_power_mw;        /* derived from power_level (worst case for budgeting) */
    bool     checksum_base_ok;    /* CC_BASE [63] over [0..62] */
    bool     checksum_ext_ok;     /* CC_EXT  [95] over [64..94] */
    bool     ddm_supported;       /* [92] bit 6 */
    bool     ddm_ext_cal;         /* [92] bit 4 */
    bool     ddm_addr_change;     /* [92] bit 2: A2h needs the address-change sequence (unsupported) */
    bool     is_10g;              /* 10G Ethernet compliance or nominal >= 9.9 GBd */
} sfp_info_t;

/* External calibration constants (A2h[56..91]); identity values when internally calibrated. */
typedef struct {
    float    rx_pwr[5];           /* Rx_PWR(0..4): P = sum rx_pwr[i] * ADC^i  (0.1 uW units) */
    uint16_t tx_i_slope;          /* unsigned 8.8 fixed point */
    int16_t  tx_i_offset;
    uint16_t tx_pwr_slope;
    int16_t  tx_pwr_offset;
    uint16_t t_slope;
    int16_t  t_offset;
    uint16_t v_slope;
    int16_t  v_offset;
} sfp_cal_t;

/* Live diagnostics (A2h[96..119]), calibrated, in fixed-point milli/micro/nano units. */
typedef struct {
    int32_t  temp_mC;             /* millidegrees C */
    uint32_t vcc_mV;              /* millivolts */
    uint32_t tx_bias_uA;          /* microamps */
    uint32_t tx_power_nW;         /* nanowatts */
    uint32_t rx_power_nW;         /* nanowatts */
    uint16_t alarm_flags;         /* [112..113] */
    uint16_t warn_flags;          /* [116..117] */
    uint8_t  status_control;      /* [110] */
    uint8_t  ext_status_control;  /* [118] */
} sfp_ddm_t;

/* Alarm/warning thresholds (A2h[0..39]), calibrated like the live values. */
typedef struct {
    int32_t  temp_mC[4];          /* [0]=high alarm, [1]=low alarm, [2]=high warning, [3]=low warning */
    uint32_t vcc_mV[4];
    uint32_t tx_bias_uA[4];
    uint32_t tx_power_nW[4];
    uint32_t rx_power_nW[4];
} sfp_thresholds_t;

/* rev1-compatible combined view (kept so rev1 tooling/tests map 1:1). */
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
    int32_t  temp_mC;
    uint32_t vcc_mV;
    uint32_t tx_bias_uA;
    uint32_t tx_power_nW;
    uint32_t rx_power_nW;
    uint16_t alarm_flags;
    uint16_t warn_flags;
} sfp_telemetry_t;

bool    sfp_verify_checksum(const uint8_t *page, size_t start, size_t len, uint8_t expected);

void    sfp_decode_a0(const uint8_t a0[128], sfp_info_t *out);
/* Calibration: from A2h when info->ddm_ext_cal, identity otherwise. a2 may be NULL (-> identity). */
void    sfp_decode_cal(const sfp_info_t *info, const uint8_t *a2, sfp_cal_t *out);
/* a2_96 points at A2h byte 96 and must hold 24 bytes (96..119). */
void    sfp_decode_ddm(const uint8_t *a2_96, const sfp_cal_t *cal, sfp_ddm_t *out);
void    sfp_decode_thresholds(const uint8_t a2[40], const sfp_cal_t *cal, sfp_thresholds_t *out);
bool    sfp_a2_checksum_ok(const uint8_t a2[96]);            /* CC_DMI [95] over [0..94] */

/* rev1 API (same semantics as firmware/src/sfp_ddm.c; internal calibration assumed) */
void    sfp_parse_a0(const uint8_t a0[128], sfp_telemetry_t *out);
void    sfp_parse_a2(const uint8_t a2[128], sfp_telemetry_t *out);

/* 10*log10(P / 1 mW) in milli-dB. 0 nW -> -40000 (floor). */
int32_t sfp_nw_to_mdbm(uint32_t power_nw);

#endif
