#pragma once

#include <stdint.h>

/* When a press of the power button only turns the panel off:
 * VITACOMPANION_BUTTON_... */
extern volatile int vitacompanion_button_only_screen;
void vitacompanion_button_init(void);
void vitacompanion_button_term(void);
/* Run by the input thread, at once after a press and as long as this returns
 * that there is more to do. */
int vitacompanion_button_update(uint64_t now);
