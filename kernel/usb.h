#pragma once

int vitacompanion_usb_init(void);
void vitacompanion_usb_term(void);

/* Is a PC on the cable? */
int vitacompanion_usb_connected(void);

/* Set when the PC link drops: the input thread lets go of every held button. */
extern volatile int usb_input_lost;
