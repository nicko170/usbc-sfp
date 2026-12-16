/* OpenSFP-USB rev2 — boot-time recovery decision (portable). Repeated watchdog resets (a hang in
 * the main loop) drop the board into safe mode: USB (mgmt/console/DirtyJTAG) stays up so the
 * firmware can be inspected or replaced, but FPGA and SFP power stay off. The counters live in the
 * watchdog scratch registers, which survive a watchdog reset; `now_s` is a runtime clock that
 * also survives resets (scratch[2], advanced by main) because the chip timer restarts at 0.
 * Leaving safe mode: MGMT/console REBOOT 0 (a deliberate soft reset clears the streak), power
 * cycle, or BOOTSEL + new firmware.
 * MIT License
 */
#ifndef OPENSFP_RECOVERY_H
#define OPENSFP_RECOVERY_H

#include <stdint.h>

typedef enum { BOOT_NORMAL = 0, BOOT_SAFE } boot_mode_t;
typedef enum { RST_POWER_ON = 0, RST_WATCHDOG, RST_SOFT } reset_reason_t;

#define WATCHDOG_TIMEOUT_MS   2000u
#define SAFE_MODE_WD_RESETS   3u     /* within SAFE_MODE_WINDOW_S */
#define SAFE_MODE_WINDOW_S    60u

boot_mode_t recovery_decide(reset_reason_t r, uint32_t *wd_count /* scratch[0] */,
                            uint32_t *wd_window_start_s /* scratch[1] */, uint32_t now_s);

#endif
