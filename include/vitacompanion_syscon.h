#pragma once

/* The part of Syscon's settings that docs/auto-power-on.md covers, for the
 * kernel module, which checks it before a write, and for `syscon check`. */

#include <stdint.h>

#define SYSCON_BATTERY_VOLTAGE 0xD6
#define SYSCON_WAKE_MASK_OFF 0x118
#define SYSCON_WAKE_MASK_SUSPEND 0x120
#define SYSCON_DEMO_MODE 0x1A8
#define SYSCON_POWER_ON 0x1AA

/* The stock values. */
#define SYSCON_STOCK_BATTERY_VOLTAGE 0x0FA0
#define SYSCON_STOCK_WAKE_MASK_SUSPEND 0x001C0201
#define SYSCON_STOCK_WATCHDOG 0x0014 /* 20 s, then the power is cut */

/* The only bits that are ever changed. */
#define SYSCON_POWER_ON_CHARGER 0x1
#define SYSCON_POWER_ON_CHARGE_HOLD 0x8
#define SYSCON_POWER_ON_BITS (SYSCON_POWER_ON_CHARGER | SYSCON_POWER_ON_CHARGE_HOLD)
#define SYSCON_WAKE_MASK_ALARM 0x2

/* The stock value at SYSCON_WAKE_MASK_OFF, or 0 for a model that the document
 * does not cover. */
static inline uint32_t syscon_stock_wake_mask(uint32_t board)
{
    switch (board >> 16 & 0xFF)
    {
    case 0x40:
    case 0x60:
        return 0x07121E00; /* PCH-1000 */
    case 0x80:
    case 0x82:
        return 0x0B121E00; /* PCH-2000 */
    default:
        return 0;
    }
}
