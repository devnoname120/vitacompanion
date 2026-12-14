#pragma once

int vitacompanion_usb_init(void);
void vitacompanion_usb_term(void);

/* Set when the PC link drops: the input thread lets go of every held button. */
extern volatile int usb_input_lost;
