/* OpenSFP-USB rev2 — USB-C advert classification. See usbc_power.h.
 * MIT License
 */
#include "usbc_power.h"

static usbc_advert_t classify_mv(uint16_t mv) {
    if (mv < USBC_RP_NONE_MAX_MV) return USBC_ADV_NONE;
    if (mv < USBC_RP_DEFAULT_MAX_MV) return USBC_ADV_DEFAULT;
    if (mv < USBC_RP_1A5_MAX_MV) return USBC_ADV_1A5;
    if (mv < USBC_RP_3A0_MAX_MV) return USBC_ADV_3A0;
    return USBC_ADV_NONE;                        /* above vRd max: vRa/fault, not a valid advert */
}

static uint16_t host_budget(usbc_advert_t a, bool u0) {
    switch (a) {
    case USBC_ADV_1A5: return USBC_HOST_1A5_MW;
    case USBC_ADV_3A0: return USBC_HOST_3A0_MW;
    default:           return u0 ? USBC_HOST_DEFAULT_MW : USBC_HOST_USB2_MW;   /* NONE = default power */
    }
}

uint16_t usbc_power_sfp_budget_mw(const usbc_power_t *p) {
    uint32_t host = p->host_budget_mw;
    uint32_t avail = host > USBC_BOARD_BASE_MW ? host - USBC_BOARD_BASE_MW : 0;
    return (uint16_t)(avail < USBC_SFP_MAX_MW ? avail : USBC_SFP_MAX_MW);
}

static void commit(usbc_power_t *p, usbc_advert_t a, usbc_orient_t o) {
    p->advert = a;
    p->orient = o;
    p->host_budget_mw = host_budget(a, p->link_u0);
    p->sfp_budget_mw = usbc_power_sfp_budget_mw(p);
    p->stable_count = 0;
}

void usbc_power_set_link_u0(usbc_power_t *p, bool u0) {
    if (p->link_u0 == u0) return;
    p->link_u0 = u0;
    p->host_budget_mw = host_budget(p->advert, u0);
    p->sfp_budget_mw = usbc_power_sfp_budget_mw(p);
}

void usbc_power_init(usbc_power_t *p) {
    *p = (usbc_power_t){0};
    commit(p, USBC_ADV_NONE, USBC_ORIENT_UNKNOWN);
    p->cand_advert = USBC_ADV_NONE;
    p->cand_orient = USBC_ORIENT_UNKNOWN;
}

void usbc_power_sample(usbc_power_t *p, uint16_t cc1_mV, uint16_t cc2_mV) {
    p->cc1_mV = cc1_mV;
    p->cc2_mV = cc2_mV;
    uint16_t active = cc1_mV >= cc2_mV ? cc1_mV : cc2_mV;
    usbc_advert_t a = classify_mv(active);
    usbc_orient_t o = a == USBC_ADV_NONE ? USBC_ORIENT_UNKNOWN
                                         : (cc1_mV >= cc2_mV ? USBC_ORIENT_CC1 : USBC_ORIENT_CC2);
    /* Rp on BOTH pins (each in the valid Rp window): debug accessory, not a normal cable */
    if (cc1_mV >= USBC_RP_NONE_MAX_MV && cc1_mV < USBC_RP_3A0_MAX_MV &&
        cc2_mV >= USBC_RP_NONE_MAX_MV && cc2_mV < USBC_RP_3A0_MAX_MV) {
        a = USBC_ADV_NONE;
        o = USBC_ORIENT_ACCESSORY;
    }
    if (a == p->advert && o == p->orient) {
        p->stable_count = 0;                      /* back in agreement: outlier forgotten */
        return;
    }
    if (p->stable_count && a == p->cand_advert && o == p->cand_orient) {
        p->stable_count++;
    } else {
        p->cand_advert = a;
        p->cand_orient = o;
        p->stable_count = 1;
    }
    if (p->stable_count >= USBC_STABLE_SAMPLES) commit(p, a, o);
}

bool usbc_lane_sel(const usbc_power_t *p, bool prev) {
    if (p->orient == USBC_ORIENT_CC1) return false;
    if (p->orient == USBC_ORIENT_CC2) return true;
    return prev;
}
