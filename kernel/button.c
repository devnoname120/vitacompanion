/* The power button only turns the panel off, and back on, while the console is
 * plugged in or as the user has chosen. Otherwise the system turns its display
 * off, for which the shell locks the console and stops the running app, and then
 * goes to sleep.
 *
 * What the system does is a mode of ScePower, looked at when the button comes
 * up. So take the mode away when it goes down, and give it back after. It is not
 * taken for longer, as it also changes what wakes a display that timed out. */
#include "button.h"

#include "input_wake.h"
#include "panel.h"

#include <psp2kern/ctrl.h>
#include <psp2kern/power.h>
#include <psp2kern/types.h>
#include <stddef.h>
#include <taihen.h>
#include <vitacompanion_kernel.h>

#define SHELL_MODE 4 /* a press turns the display off */
#define NO_MODE 0    /* a press is only reported */
#define HOLD_US (1900 * 1000) /* from 2 seconds on the system shows its menu */
#define SETTLE_US (100 * 1000) /* for ScePower's thread to see the mode */

#define CTRL_LIBRARY 0x7823A5D1
#define POWER_LIBRARY 0x1590166F

/* Not declared by every VitaSDK. */
int kscePowerGetPowerSwMode(void);
int kscePowerSetPowerSwMode(int mode);
int module_get_export_func(SceUID pid, const char *modname,
    uint32_t libnid, uint32_t funcnid, uintptr_t *func);

typedef void (*button_callback)(uint32_t buttons, uint32_t previous, void *arg);

static int (*register_callback)(uint32_t mask, button_callback callback,
    void *arg, uint32_t *buttons);
static int (*unregister_callback)(unsigned int index);
static uint32_t (*display_is_on)(void);

volatile int vitacompanion_button_only_screen = VITACOMPANION_BUTTON_ON_CHARGE;
static int callback_index = -1;
static volatile uint32_t is_down;
static volatile uint32_t display_was_on; /* before the press */
static volatile uint32_t presses;
static uint32_t seen;
static int taken, released, turn_off;
static uint64_t since;

/* In an interrupt: leave the work to the thread. */
static void button_changed(uint32_t buttons, uint32_t previous, void *arg)
{
    (void)arg;
    is_down = buttons & SCE_CTRL_POWER;
    if (is_down && !(previous & SCE_CTRL_POWER))
    {
        display_was_on = display_is_on();
        ++presses;
    }
    vitacompanion_input_wake();
}

void vitacompanion_button_init(void)
{
    static const struct {
        const char *module;
        uint32_t library, function;
        uintptr_t *out;
    } functions[] = {
        {"SceCtrl", CTRL_LIBRARY, 0xFF9D4DD4, (uintptr_t *)&register_callback},
        {"SceCtrl", CTRL_LIBRARY, 0x4CCB2153, (uintptr_t *)&unregister_callback},
        {"ScePower", POWER_LIBRARY, 0x394DE492, (uintptr_t *)&display_is_on}};
    unsigned int i;

    for (i = 0; i < sizeof(functions) / sizeof(functions[0]); ++i)
        if (module_get_export_func(KERNEL_PID, functions[i].module,
                functions[i].library, functions[i].function,
                functions[i].out) < 0 || !*functions[i].out)
            return;
    callback_index = register_callback(SCE_CTRL_POWER, button_changed, NULL,
        NULL);
}

static void give_back(void)
{
    /* The shell may have set its own since. */
    if (taken && kscePowerGetPowerSwMode() == NO_MODE)
        kscePowerSetPowerSwMode(SHELL_MODE);
    taken = 0;
}

void vitacompanion_button_term(void)
{
    if (callback_index >= 0)
        unregister_callback((unsigned int)callback_index);
    callback_index = -1;
    give_back();
}

int vitacompanion_button_update(uint64_t now)
{
    if (seen != presses)
    {
        int is_off = vitacompanion_panel_is_off();

        seen = presses;
        released = turn_off = 0;
        since = now;
        /* Already up again: it is too late. A display that is off is turned
         * on by the system. */
        if (!taken && is_down && display_was_on &&
            vitacompanion_panel_exists() &&
            kscePowerGetPowerSwMode() == SHELL_MODE &&
            (is_off || (vitacompanion_button_only_screen &
                (kscePowerIsPowerOnline() ? VITACOMPANION_BUTTON_ON_CHARGE :
                    VITACOMPANION_BUTTON_ON_BATTERY))))
        {
            kscePowerSetPowerSwMode(NO_MODE);
            taken = 1;
        }
        if (taken && is_off)
            vitacompanion_panel_request(1);
        else
            turn_off = taken;
    }
    if (!taken || is_down)
        return taken;

    if (!released)
    {
        if (turn_off && now - since < HOLD_US)
            vitacompanion_panel_button_off();
        released = 1;
        since = now;
    }
    if (now - since >= SETTLE_US)
        give_back();
    return taken;
}
