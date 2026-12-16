/* OpenSFP-USB rev2 — LED patterns as a pure function of system state (portable).
 *   LED_STATUS: FPGA state. FAULT 8 Hz, HOLD 4 Hz, CONFIG_FAILED 2 Hz, RUNNING solid (double blink
 *               every 1 s when the heartbeat sees the WRONG ctrl_id), OFF 50 ms blip every 2 s,
 *               otherwise (powering/configuring/unconfigured) 1 Hz.
 *   LED_LINK:   deny==HOST_POWER triple blink every 2 s; other deny or SFP error 8 Hz;
 *               READY: solid, or 1 Hz with RX_LOS; otherwise off. (deny RAILS_DOWN is a normal
 *               transient while the FPGA powers up and is not signalled.)
 * The link LED is FPGA-driven on rev A (PIN_LED_LINK = BOARD_PIN_NONE): hal_led() ignores it.
 * MIT License
 */
#ifndef OPENSFP_LED_POLICY_H
#define OPENSFP_LED_POLICY_H

#include "fpga_ctrl.h"
#include "fpga_heartbeat.h"
#include "sfp_mgmt.h"
#include <stdbool.h>
#include <stdint.h>

typedef struct { bool status, link; } led_out_t;

led_out_t led_policy(fpga_state_t f, sfp_state_t s, bool rx_los, sfp_deny_t deny, hb_state_t hb,
                     uint32_t now_ms);
bool      led_status_safe(uint32_t now_ms);   /* safe mode: 2.5 Hz status blink */

#endif
