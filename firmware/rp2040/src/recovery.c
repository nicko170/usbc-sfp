/* OpenSFP-USB rev2 — recovery decision. See recovery.h.
 * MIT License
 */
#include "recovery.h"

boot_mode_t recovery_decide(reset_reason_t r, uint32_t *wd_count, uint32_t *wd_window_start_s, uint32_t now_s) {
    if (r != RST_WATCHDOG) {               /* power-on or a deliberate reboot: fresh start */
        *wd_count = 0;
        *wd_window_start_s = now_s;
        return BOOT_NORMAL;
    }
    if (*wd_count == 0 || (uint32_t)(now_s - *wd_window_start_s) > SAFE_MODE_WINDOW_S) {
        *wd_count = 1;                     /* first reset of a new streak */
        *wd_window_start_s = now_s;
    } else {
        (*wd_count)++;
    }
    return *wd_count >= SAFE_MODE_WD_RESETS ? BOOT_SAFE : BOOT_NORMAL;
}
