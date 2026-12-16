/* OpenSFP-USB rev2 — SFP+ cage management state machine (portable; HAL via sfp_mgmt_ops_t).
 *
 * Insertion: MOD_ABS debounce -> try to read A0h with the cage unpowered -> if the module's class fits
 * the budget (or is unknown and the budget covers level 1, SFF-8431 inrush) cage power on -> t_init
 * wait -> read+decode A0h -> power-class check (over budget: power OFF again, state DENIED) -> (DDM)
 * read thresholds/calibration -> rate select -> TX enable. A budget change re-evaluates every state:
 * a denied module is never left powered, and a denied one is powered again once it fits.
 * Running: poll A2h[96..119] every SFP_POLL_MS; TX_FAULT recovery by TX_DISABLE toggle
 * (SFF-8431 §2.4.4, bounded retries). Removal: TX_DISABLE, power off, forget module.
 * MIT License
 */
#ifndef OPENSFP_SFP_MGMT_H
#define OPENSFP_SFP_MGMT_H

#include "sfp_ddm.h"
#include <stdbool.h>
#include <stdint.h>

#define SFP_DEBOUNCE_MS       50u
#define SFP_T_INIT_MS         300u    /* SFF-8431 t_init (module ready after power/TX_DISABLE) */
#define SFP_ID_RETRY_MS       100u
#define SFP_ID_RETRIES        5u
#define SFP_ERROR_RETRY_MS    2000u
#define SFP_POLL_MS           1000u
#define SFP_FAULT_RETRIES     3u
#define SFP_TX_DISABLE_PULSE_MS 1u    /* t_reset >= 10 us */
#define SFP_LEVEL1_MW         1000u   /* SFF-8431 power level 1: what any module may draw at power-up (inrush) */

typedef struct {
    void *ctx;
    int  (*i2c_read)(void *ctx, uint8_t addr7, uint8_t offset, uint8_t *buf, size_t len); /* 0 = ok */
    int  (*i2c_write)(void *ctx, uint8_t addr7, uint8_t offset, const uint8_t *buf, size_t len);
    bool (*mod_abs)(void *ctx);       /* true = no module */
    bool (*tx_fault)(void *ctx);
    bool (*rx_los)(void *ctx);
    void (*set_tx_disable)(void *ctx, bool disable);
    void (*set_rate_select)(void *ctx, bool rs0, bool rs1);
    void (*set_power)(void *ctx, bool on);   /* optional (cage load switch) */
} sfp_mgmt_ops_t;

typedef enum {
    SFP_ST_ABSENT = 0,
    SFP_ST_DEBOUNCE,
    SFP_ST_POWERING,
    SFP_ST_IDENTIFY,
    SFP_ST_READY,
    SFP_ST_ERROR,
    SFP_ST_DENIED,      /* module (or its unknown class) does not fit the budget: load switch OFF */
} sfp_state_t;

/* Why TX is withheld (host-visible via MGMT_CMD_POWER_STATUS / SFP status). */
typedef enum {
    SFP_DENY_NONE = 0,
    SFP_DENY_MODULE_POWER,        /* module declares more than the static budget */
    SFP_DENY_HOST_POWER,          /* module declares more than the USB-C derived budget */
    SFP_DENY_MODULE_UNREADABLE,   /* EEPROM unreadable / bad checksum after SFP_ID_RETRIES */
    SFP_DENY_RAILS_DOWN,          /* FPGA rails not good: cage power held off (C3) */
} sfp_deny_t;

typedef enum { SFP_RATE_AUTO = 0, SFP_RATE_LOW = 1, SFP_RATE_HIGH = 2 } sfp_rate_policy_t;

typedef struct {
    sfp_mgmt_ops_t    ops;
    sfp_state_t       state;
    uint32_t          t_state;          /* time of entering the current state */
    uint32_t          t_next;           /* next poll / retry */
    uint8_t           retries;
    uint8_t           fault_retries;
    bool              fault_hold;       /* TX_DISABLE fault-reset pulse in progress */
    uint32_t          fault_hold_until;
    uint32_t          now;              /* time of the current poll */
    bool              tx_disabled;      /* current TX_DISABLE output */
    bool              user_tx_disable;  /* host/console request */
    bool              power_denied;     /* module declares more power than the budget */
    bool              rate_high;        /* current RS0/RS1 */
    sfp_rate_policy_t rate_policy;
    uint16_t          power_budget_mw;  /* static / console budget (default 1500) */
    uint16_t          host_budget_mw;   /* USB-C derived budget (default: unlimited) */
    bool              rails_good;       /* default true; false holds cage power off */
    sfp_deny_t        deny;
    uint32_t          tx_hold_until;    /* TX stays off until here after a deny clears (t_init) */
    bool              tx_hold;
    /* module data, valid when have_info / have_ddm */
    bool              have_info, have_ddm, have_thresholds, a2_ok;
    uint8_t           a0[128];
    sfp_info_t        info;
    sfp_cal_t         cal;
    sfp_thresholds_t  thr;
    sfp_ddm_t         ddm;
    /* live pins (last poll) */
    bool              pin_tx_fault, pin_rx_los;
    /* statistics */
    uint32_t          insertions, i2c_errors, tx_faults;
} sfp_mgmt_t;

void        sfp_mgmt_init(sfp_mgmt_t *s, const sfp_mgmt_ops_t *ops, uint32_t now_ms);
void        sfp_mgmt_poll(sfp_mgmt_t *s, uint32_t now_ms);
void        sfp_mgmt_set_tx_disable(sfp_mgmt_t *s, bool disable);
void        sfp_mgmt_set_rate_policy(sfp_mgmt_t *s, sfp_rate_policy_t p);
void        sfp_mgmt_set_power_budget(sfp_mgmt_t *s, uint16_t mw);   /* default 1500 (Level 2) */
void        sfp_mgmt_set_host_budget(sfp_mgmt_t *s, uint16_t mw);    /* effective = min(static, host) */
void        sfp_mgmt_set_rails_good(sfp_mgmt_t *s, bool good);
/* Policy gate for the cage load switch (C3): the FPGA rails must be good. */
bool        sfp_power_allowed(bool rails_good, const sfp_mgmt_t *s);
const char *sfp_deny_name(sfp_deny_t d);
const char *sfp_state_name(sfp_state_t st);

#endif
