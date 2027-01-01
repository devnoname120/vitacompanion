#pragma once

/* Run by the input thread: turns the panel off or back on as last asked.
 * Returns whether it has to be called again. */
int vitacompanion_panel_update(void);
/* Asks for it (any context). */
void vitacompanion_panel_request(int on);
/* Off for the power button, until the console is unplugged: then it goes to
 * sleep, unless the button does the same on battery. */
void vitacompanion_panel_button_off(void);
/* To be called every second: off instead of the system's display, when that is
 * about to time out while the console is plugged in. On again with any input. */
void vitacompanion_panel_idle(void);
int vitacompanion_panel_is_off(void);
/* Not on a PS TV. Only for the input thread. */
int vitacompanion_panel_exists(void);
/* To be called while it is off, as often as this returns (microseconds). */
unsigned int vitacompanion_panel_interval(void);
void vitacompanion_panel_keep_off(void);
