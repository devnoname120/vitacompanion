#pragma once

#include <stddef.h>
#include <vitacompanion_record.h>

int record_format(const vitacompanion_recording *recording,
    char *buffer, size_t capacity);
int record_start(void);
int record_stop(char *buffer, size_t capacity);
