#pragma once

#include <vitacompanion_input.h>
#include <stdint.h>

#define VITACOMPANION_RECORD_MAX_EVENTS 1024
#define VITACOMPANION_RECORD_ERROR_BUSY (-1)
#define VITACOMPANION_RECORD_ERROR_INACTIVE (-2)
#define VITACOMPANION_RECORD_ERROR_FULL (-3)
#define VITACOMPANION_RECORD_ERROR_INPUT (-4)

typedef struct {
    uint32_t time_ms;
    vitacompanion_input_action action;
} vitacompanion_record_event;

typedef struct {
    uint32_t count;
    uint32_t duration_ms;
    int error;
    vitacompanion_record_event events[VITACOMPANION_RECORD_MAX_EVENTS];
} vitacompanion_recording;
