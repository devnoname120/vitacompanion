#pragma once

#include <stdbool.h>

void wifi_start(void);
/* To be called every second with the state of NetCtl, negative if unknown. */
void wifi_poll(int state);
/* Also saves it: negative if that failed. */
int wifi_set_reconnect(bool enable);
bool wifi_reconnects(void);
