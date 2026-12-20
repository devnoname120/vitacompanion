#pragma once

#include <vitacompanion_record.h>

typedef struct {
    int active;
    unsigned int id;
    uint16_t x, y;
} recording_contact;

typedef struct {
    uint64_t sample_us;
    uint64_t system_us;
} recording_clock;

uint64_t recording_sample_time(const recording_clock *clock,
    uint64_t sample_us, uint64_t now_us);

typedef struct {
    vitacompanion_recording output;
    uint64_t start_us;
    uint32_t buttons;
    uint8_t sticks[4];
    recording_contact contacts[2][VITACOMPANION_TOUCH_SLOTS];
} recording_state;

void recording_begin(recording_state *state, uint64_t now_us);
void recording_control(recording_state *state, uint64_t now_us,
    uint32_t buttons, const uint8_t sticks[4]);
void recording_touch(recording_state *state, uint64_t now_us,
    unsigned int port, const recording_contact *contacts, unsigned int count);
void recording_finish(recording_state *state, uint64_t now_us);
