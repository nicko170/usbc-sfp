/* OpenSFP-USB rev2 — USB-C source current advert (Rp on CC) and the resulting SFP power budget
 * (portable). Sink-side classification per USB Type-C spec Table 4-36 (Rd = 5.1 kOhm): the CC pin
 * with the higher voltage is the active one. Class changes need USBC_STABLE_SAMPLES consecutive
 * agreeing samples (cable wiggle / renegotiation glitches must not toggle the SFP).
 * No Rp at all, a legacy 56 kOhm cable, or an out-of-range reading is treated as USB default power
 * (flagged advert = NONE/DEFAULT): CC being unreadable never denies by itself.
 * MIT License
 */
#ifndef OPENSFP_USBC_POWER_H
#define OPENSFP_USBC_POWER_H

#include <stdbool.h>
#include <stdint.h>

typedef enum { USBC_ADV_NONE = 0, USBC_ADV_DEFAULT, USBC_ADV_1A5, USBC_ADV_3A0 } usbc_advert_t;
typedef enum { USBC_ORIENT_UNKNOWN = 0, USBC_ORIENT_CC1, USBC_ORIENT_CC2,
               USBC_ORIENT_ACCESSORY /* Rp on both CC pins: debug accessory, orientation undefined */ } usbc_orient_t;

typedef struct {
    usbc_advert_t advert;
    usbc_orient_t orient;
    uint16_t      cc1_mV, cc2_mV;
    uint16_t      host_budget_mw, sfp_budget_mw;
    uint8_t       stable_count;      /* consecutive samples disagreeing with the committed class */
    usbc_advert_t cand_advert;       /* candidate class being confirmed */
    usbc_orient_t cand_orient;
    bool          link_u0;           /* FPGA reports a SuperSpeed U0 link (C4 usb_status.u0) */
} usbc_power_t;

#ifndef USBC_BOARD_BASE_MW
#define USBC_BOARD_BASE_MW   2500u   /* FPGA + RP2040 + conversion losses, spec §5 estimate */
#endif
#define USBC_SFP_MAX_MW      1500u   /* spec: power level <= 2 (1.5 W) */
#define USBC_STABLE_SAMPLES  3u

#define USBC_RP_NONE_MAX_MV      200u
#define USBC_RP_DEFAULT_MAX_MV   660u
#define USBC_RP_1A5_MAX_MV       1230u
#define USBC_RP_3A0_MAX_MV       2040u

/* Default / no-Rp adverts: the 900 mA SuperSpeed allowance (USB 3.x, 4500 mW) only exists once a
 * SuperSpeed link is up. Until the FPGA reports U0 the host may only give 500 mA (USB 2.0): 2500 mW,
 * which the board base load alone consumes, so the SFP budget is 0 and the SFP stays off. */
#define USBC_HOST_DEFAULT_MW     4500u    /* USB 3.x 900 mA x 5 V, SuperSpeed U0 only */
#define USBC_HOST_USB2_MW        2500u    /* USB 2.0 500 mA x 5 V: no SuperSpeed link yet */
#define USBC_HOST_1A5_MW         7500u
#define USBC_HOST_3A0_MW         15000u

void     usbc_power_init(usbc_power_t *p);
/* Tell the policy whether the SuperSpeed link is in U0; recomputes the budgets (link loss lowers them). */
void     usbc_power_set_link_u0(usbc_power_t *p, bool u0);
void     usbc_power_sample(usbc_power_t *p, uint16_t cc1_mV, uint16_t cc2_mV);
uint16_t usbc_power_sfp_budget_mw(const usbc_power_t *p);
/* USB_LANE_SEL (C1): 0 = SuperSpeed lane0 (CC1 orientation), 1 = lane1 (CC2). Without a defined
 * orientation (no attach, debug accessory) the previous selection is kept so the FPGA PHY is not
 * reset for nothing; `prev` should start at 0. */
bool     usbc_lane_sel(const usbc_power_t *p, bool prev);

#endif
