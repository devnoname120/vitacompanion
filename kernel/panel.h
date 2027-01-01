#pragma once

/* Run by the input thread: turns the panel off or back on as last asked.
 * Returns whether it has to be called again. */
int vitacompanion_panel_update(void);
/* Asks for it (any context). */
void vitacompanion_panel_request(int on);
int vitacompanion_panel_is_off(void);
/* To be called every second while it is off. */
void vitacompanion_panel_keep_off(void);
