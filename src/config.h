#pragma once

#include <stddef.h>

/* The settings that are kept across reboots, one "key=value" per line. */
#define CONFIG_FILE "ur0:tai/vitacompanion.cfg"

/* Negative if the key is not there, or its value does not fit. */
int config_get(const char *key, char *value, size_t capacity);
/* Changes the line of the key, or adds it, and keeps the rest of the file. */
int config_set(const char *key, const char *value);
