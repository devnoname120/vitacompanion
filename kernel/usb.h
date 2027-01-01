#pragma once

int vitacompanion_usb_init(void);
void vitacompanion_usb_term(void);

/* Is a PC on the cable? */
int vitacompanion_usb_connected(void);
/* On, with or without a PC. */
int vitacompanion_usb_active(void);

/* The PC link dropped: what it sent and was not read yet is thrown away. */
void vitacompanion_usb_connection_lost(void);

/* Set when the PC link drops: the input thread lets go of every held button. */
extern volatile int usb_input_lost;
