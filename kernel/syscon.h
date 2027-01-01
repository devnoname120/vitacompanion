#pragma once

#include <vitacompanion_kernel.h>

/* Reads one VITACOMPANION_SYSCON_* item into data, which holds at least
 * VITACOMPANION_SYSCON_MAX_READ bytes. The bytes read, or an error. */
int vitacompanion_syscon_read(int item, unsigned int offset, void *data,
    unsigned int size);
/* vitaCompanionKernelSysconChange: the only function that writes settings. */
int vitacompanion_syscon_apply(unsigned int bits, unsigned int values,
    vitacompanion_syscon_change *change);
/* Sets Syscon's alarm, half_seconds from now, or none. It also turns the
 * console on. Syscon forgets it when the console turns off if mode is 1. */
#define VITACOMPANION_NO_ALARM 0xFFFFFFFFu
int vitacompanion_syscon_set_alarm(uint32_t half_seconds, int mode);
/* Restarts the console at once, without telling the system. Returns before it
 * happens. Works in an interrupt. */
int vitacompanion_syscon_cold_reset(void);
