/* The panel alone, off and on. scePowerRequestDisplayOff() is different: the
 * shell locks the console and stops the running app, as with the power button.
 * Here only the OLED or LCD goes dark and everything else stays as it was. */
#include "panel.h"

#include <psp2kern/kernel/suspend.h>
#include <psp2kern/types.h>
#include <stdint.h>
#include <taihen.h>

#define OLED_BUSY ((int)0x803F0A05)
#define RETRIES 100
#define SETTLE_TRIES 6 /* about 50 ms */

int module_get_export_func(SceUID pid, const char *modname,
    uint32_t libnid, uint32_t funcnid, uintptr_t *func);

enum { PANEL_ON, PANEL_OFF, PANEL_GET, PANEL_SET, PANEL_FUNCTIONS };

static uintptr_t panel[PANEL_FUNCTIONS];
static int panel_state; /* 0 not looked up yet, 1 OLED, 2 LCD, -1 neither */
static int brightness;
static int is_off;
static int tries;
static volatile int want_off;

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
    want_off = !on;
}

int vitacompanion_panel_is_off(void)
{
    return is_off;
}

/* The system would still turn its display off after a while without input, and
 * stop the app. Something else may also have lit the panel, such as the power
 * button or waking up: it is not ours to turn off anymore then. */
void vitacompanion_panel_keep_off(void)
{
    if (!is_off || !want_off)
        return;
    if (((int (*)(void))panel[PANEL_GET])() > 0)
    {
        is_off = 0;
        want_off = 0;
        return;
    }
    ksceKernelPowerTick(SCE_KERNEL_POWER_TICK_DISABLE_OLED_DIMMING);
}

int vitacompanion_panel_update(void)
{
    int result;

    if (want_off == is_off)
        return 0;
    if (!panel_state)
        look_up();
    if (panel_state < 0 || tries >= RETRIES)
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
            is_off = 1;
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
