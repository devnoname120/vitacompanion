#pragma once

/* The input thread sleeps until something needs it: call this after changing
 * what it looks at. */
void vitacompanion_input_wake(void);
