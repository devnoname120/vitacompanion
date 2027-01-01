#pragma once

#include <stdbool.h>
#include <stddef.h>

#define CONFIG_FOLDER "ur0:tai/vitacompanion"
/* The settings that are kept across reboots, one "key=value" per line. */
#define CONFIG_FILE CONFIG_FOLDER "/vitacompanion.cfg"
/* What VitaCompanion has to remember by itself, in the same way. */
#define STATE_FILE CONFIG_FOLDER "/vitacompanion_state.cfg"

/* Moves the files of version 1.14 to the folder. Creates the one of the
 * settings, or adds those that are not in it, with a comment and their default.
 * usb_automatic: what version 1.13 kept in another file. */
int config_start(bool usb_automatic);
/* Negative if the key is not there, or its value does not fit. */
int config_get(const char *key, char *value, size_t capacity);
/* Changes the line of the key, or adds it, and keeps the rest of the file. */
int config_set(const char *key, const char *value);
int state_get(const char *key, char *value, size_t capacity);
int state_set(const char *key, const char *value);
