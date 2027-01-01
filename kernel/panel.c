/* The panel alone, off and on. scePowerRequestDisplayOff() is different: the
 * shell locks the console and stops the running app, as with the power button.
 * Here only the OLED or LCD goes dark and everything else stays as it was. */
#include "panel.h"

#include "button.h"
#include "input_wake.h"

#include <psp2kern/kernel/suspend.h>
#include <psp2kern/kernel/threadmgr.h>
#include <psp2kern/power.h>
#include <psp2kern/types.h>
#include <stdint.h>
#include <taihen.h>
#include <vitacompanion_kernel.h>

#define OLED_BUSY ((int)0x803F0A05)
#define RETRIES 100
#define SETTLE_TRIES 6 /* about 50 ms */
#define CHECK_US (1000 * 1000)
#define INPUT_CHECK_US (100 * 1000)
#define UNPLUGGED_US (5 * 1000 * 1000) /* a USB port may come right back */
#define DISPLAY_TIMER 2
#define IDLE_MARGIN_US (2500 * 1000)

/* Not declared by VitaSDK. */
int kscePowerGetIdleTimer(SceUInt32 timer, SceUInt64 *elapsed,
    SceUInt64 *remaining);
int module_get_export_func(SceUID pid, const char *modname,
    uint32_t libnid, uint32_t funcnid, uintptr_t *func);

enum { ASKED, BUTTON, IDLE }; /* why it is off */
enum { PANEL_ON, PANEL_OFF, PANEL_GET, PANEL_SET, PANEL_FUNCTIONS };

static uintptr_t panel[PANEL_FUNCTIONS];
static int panel_state; /* 0 not looked up yet, 1 OLED, 2 LCD, -1 neither */
static int brightness;
static int is_off;
static int tries;
static volatile int want_off;
static volatile int reason;
static unsigned int unplugged; /* checks */
static uint64_t ticked; /* the system's timers, by this file */

static int find(const char *module, uint32_t library, const uint32_t *nids,
    uintptr_t *out)
{
    int i;

    for (i = 0; i < PANEL_FUNCTIONS; ++i)
        if (module_get_export_func(KERNEL_PID, module, library, nids[i],
                &out[i]) < 0 || !out[i])
            return 0;
    return 1;
}

static void look_up(void)
{
    static const uint32_t oled[] = {
        0x4C7836C7, 0xBC84602E, 0x43EF811A, 0xF9624C47};
    static const uint32_t lcd[] = {
        0x5F4124AB, 0x1A0A7519, 0x3A6D6AC3, 0x581D3A87};

    if (find("SceOled", 0x60C7478A, oled, panel))
        panel_state = 1;
    else if (find("SceLcd", 0xFA916D71, lcd, panel))
        panel_state = 2;
    else
        panel_state = -1; /* PS TV */
}

void vitacompanion_panel_request(int on)
{
    tries = 0;
    reason = ASKED;
    want_off = !on;
}

void vitacompanion_panel_button_off(void)
{
    vitacompanion_panel_request(0);
    reason = BUTTON;
}

void vitacompanion_panel_idle(void)
{
    SceUInt64 elapsed, remaining;

    /* Without a timeout nothing remains, or less than that. */
    if (is_off || want_off || panel_state < 0 ||
        (panel_state && ((int (*)(void))panel[PANEL_GET])() <= 0) ||
        !kscePowerIsPowerOnline() ||
        kscePowerGetIdleTimer(DISPLAY_TIMER, &elapsed, &remaining) < 0 ||
        elapsed + remaining == 0 || remaining > IDLE_MARGIN_US)
        return;
    vitacompanion_panel_request(0);
    reason = IDLE;
    vitacompanion_input_wake();
}

int vitacompanion_panel_exists(void)
{
    if (!panel_state)
        look_up();
    return panel_state > 0;
}

int vitacompanion_panel_is_off(void)
{
    return is_off;
}

static void tick(uint64_t now)
{
    ticked = now;
    ksceKernelPowerTick(SCE_KERNEL_POWER_TICK_DISABLE_OLED_DIMMING);
}

/* The system would still turn its display off after a while without input, and
 * stop the app. Something else may also have lit the panel, such as the power
 * button or waking up: it is not ours to turn off anymore then. */
void vitacompanion_panel_keep_off(void)
{
    uint64_t now = ksceKernelGetSystemTimeWide();
    SceUInt64 elapsed, remaining;

    if (!is_off || !want_off)
        return;
    if (((int (*)(void))panel[PANEL_GET])() > 0)
    {
        is_off = 0;
        want_off = 0;
        return;
    }
    /* Any input sets the timer back, as this file does. */
    if (reason == IDLE && kscePowerGetIdleTimer(DISPLAY_TIMER, &elapsed,
            &remaining) >= 0 && now - elapsed > ticked)
    {
        vitacompanion_panel_request(1);
        return;
    }
    tick(now);

    unplugged = kscePowerIsPowerOnline() ? 0 : unplugged + 1;
    if (reason == ASKED ||
        unplugged < UNPLUGGED_US / vitacompanion_panel_interval())
        return;
    /* Do what the system does on battery. */
    if (reason == IDLE)
        kscePowerRequestDisplayOff();
    else if (!(vitacompanion_button_only_screen &
            VITACOMPANION_BUTTON_ON_BATTERY))
        kscePowerRequestSuspend();
    reason = ASKED;
}

unsigned int vitacompanion_panel_interval(void)
{
    return reason == IDLE ? INPUT_CHECK_US : CHECK_US;
}

int vitacompanion_panel_update(void)
{
    int result;

    if (want_off == is_off)
        return 0;
    if (!vitacompanion_panel_exists() || tries >= RETRIES)
    {
        want_off = is_off;
        return 0;
    }

    ++tries;
    if (want_off)
    {
        /* A dimmed panel gets its brightness back from this, a moment later:
         * turn it off after that, or it would light up again. */
        if (tries == 1)
            ksceKernelPowerTick(SCE_KERNEL_POWER_TICK_DISABLE_OLED_DIMMING);
        if (tries <= SETTLE_TRIES)
            return 1;
        brightness = ((int (*)(void))panel[PANEL_GET])();
        if (brightness > 0 && ((int (*)(void))panel[PANEL_OFF])() >= 0)
        {
            is_off = 1;
            unplugged = 0;
            tick(ksceKernelGetSystemTimeWide());
        }
        return want_off != is_off;
    }

    /* The OLED comes back by itself when its brightness is set. */
    if (panel_state == 2 && tries == 1)
        ((int (*)(void))panel[PANEL_ON])();
    result = ((int (*)(int))panel[PANEL_SET])(brightness);
    if (result != OLED_BUSY) /* (still turning off: next round) */
        is_off = 0;
    return want_off != is_off;
}
