#pragma once

#include <stdbool.h>

typedef enum
{
    NOSLEEP_NEVER,
    NOSLEEP_PLUGGED, /* while the console is plugged in */
    NOSLEEP_BATTERY, /* or the battery has 20% or more */
    NOSLEEP_ALWAYS
} nosleep_mode;

int nosleep_start(void);
void nosleep_end(void);
/* Also saves it for the next boots: negative if that failed. */
int nosleep_set_mode(nosleep_mode mode);
nosleep_mode nosleep_get_mode(void);
bool nosleep_parse_mode(const char *name, nosleep_mode *mode);
const char *nosleep_mode_name(nosleep_mode mode);
/* Whether the power button only turns the screen off. Also saves it. */
int nosleep_set_button(bool on_charge, bool only_screen);
bool nosleep_button_only_screen(bool on_charge);
/* Puts the console in standby in a moment, once the reply is out. */
void nosleep_request_standby(void);
