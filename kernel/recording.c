#include "recording.h"

uint64_t recording_sample_time(const recording_clock *clock,
    uint64_t sample_us, uint64_t now_us)
{
    uint64_t difference;

    if (sample_us < clock->sample_us) {
        difference = clock->sample_us - sample_us;
        return difference > clock->system_us ? 0 : clock->system_us - difference;
    }
    difference = sample_us - clock->sample_us;
    if (clock->system_us >= now_us || difference > now_us - clock->system_us)
        return now_us;
    return clock->system_us + difference;
}

static uint32_t elapsed(recording_state *state, uint64_t now_us)
{
    uint64_t value = now_us >= state->start_us ?
        (now_us - state->start_us) / 1000 : 0;

    if (value > UINT32_MAX) {
        state->output.error = VITACOMPANION_RECORD_ERROR_FULL;
        return UINT32_MAX;
    }
    return (uint32_t)value;
}

static void append(recording_state *state, uint64_t now_us,
    const vitacompanion_input_action *action)
{
    vitacompanion_record_event *event;
    uint32_t time_ms;
    uint32_t index;

    if (state->output.error)
        return;
    if (state->output.count == VITACOMPANION_RECORD_MAX_EVENTS) {
        state->output.error = VITACOMPANION_RECORD_ERROR_FULL;
        return;
    }
    time_ms = elapsed(state, now_us);
    index = state->output.count++;
    /* A buffered touch read can contain samples older than a control poll
     * already observed. Merge by timestamp, preserving order for ties. */
    while (index && state->output.events[index - 1].time_ms > time_ms) {
        state->output.events[index] = state->output.events[index - 1];
        --index;
    }
    event = &state->output.events[index];
    event->time_ms = time_ms;
    event->action = *action;
}

void recording_begin(recording_state *state, uint64_t now_us)
{
    unsigned int port, slot;

    state->output.count = 0;
    state->output.duration_ms = 0;
    state->output.error = 0;
    state->start_us = now_us;
    state->buttons = 0;
    for (slot = 0; slot < 4; ++slot)
        state->sticks[slot] = VITACOMPANION_ANALOG_CENTER;
    for (port = 0; port < 2; ++port)
        for (slot = 0; slot < VITACOMPANION_TOUCH_SLOTS; ++slot)
            state->contacts[port][slot].active = 0;
}

void recording_control(recording_state *state, uint64_t now_us,
    uint32_t buttons, const uint8_t sticks[4])
{
    unsigned int bit, stick;
    uint32_t changed;
    vitacompanion_input_action action = {0};

    buttons &= 0x1FFFF;
    changed = buttons ^ state->buttons;
    action.type = VITACOMPANION_INPUT_BUTTON;
    for (bit = 0; bit < 17; ++bit) {
        uint32_t mask = 1u << bit;
        if (!(changed & mask))
            continue;
        action.active = (buttons & mask) != 0;
        action.data.button.mask = mask;
        append(state, now_us, &action);
    }
    state->buttons = buttons;

    action.type = VITACOMPANION_INPUT_ANALOG;
    for (stick = 0; stick < 2; ++stick) {
        unsigned int i = stick * 2;
        if (state->sticks[i] == sticks[i] &&
            state->sticks[i + 1] == sticks[i + 1])
            continue;
        action.active = 1;
        action.data.analog.stick = (vitacompanion_stick)stick;
        action.data.analog.x = sticks[i];
        action.data.analog.y = sticks[i + 1];
        append(state, now_us, &action);
        state->sticks[i] = sticks[i];
        state->sticks[i + 1] = sticks[i + 1];
    }
}

void recording_touch(recording_state *state, uint64_t now_us,
    unsigned int port, const recording_contact *contacts, unsigned int count)
{
    unsigned int slot, i;
    vitacompanion_input_action action = {0};
    recording_contact *old;

    if (port > 1 || count > VITACOMPANION_TOUCH_SLOTS ||
        (count && !contacts)) {
        state->output.error = VITACOMPANION_RECORD_ERROR_INPUT;
        return;
    }
    old = state->contacts[port];
    action.type = VITACOMPANION_INPUT_TOUCH;
    action.data.touch.port = (vitacompanion_touch_port)port;

    /* Keep IDs in stable replay slots, even if a driver reorders reports. */
    for (slot = 0; slot < VITACOMPANION_TOUCH_SLOTS; ++slot) {
        if (!old[slot].active)
            continue;
        for (i = 0; i < count && contacts[i].id != old[slot].id; ++i) {}
        if (i == count) {
            action.active = 0;
            action.data.touch.slot = (uint8_t)slot;
            append(state, now_us, &action);
            old[slot].active = 0;
        }
    }
    for (i = 0; i < count; ++i) {
        if (contacts[i].x > VITACOMPANION_TOUCH_MAX_X ||
            contacts[i].y > VITACOMPANION_TOUCH_MAX_Y) {
            state->output.error = VITACOMPANION_RECORD_ERROR_INPUT;
            return;
        }
        for (slot = 0; slot < VITACOMPANION_TOUCH_SLOTS; ++slot)
            if (old[slot].active && old[slot].id == contacts[i].id)
                break;
        if (slot == VITACOMPANION_TOUCH_SLOTS)
            for (slot = 0; slot < VITACOMPANION_TOUCH_SLOTS && old[slot].active; ++slot) {}
        if (slot == VITACOMPANION_TOUCH_SLOTS) {
            state->output.error = VITACOMPANION_RECORD_ERROR_INPUT;
            return;
        }
        if (!old[slot].active || old[slot].x != contacts[i].x ||
            old[slot].y != contacts[i].y) {
            action.active = 1;
            action.data.touch.slot = (uint8_t)slot;
            action.data.touch.x = contacts[i].x;
            action.data.touch.y = contacts[i].y;
            append(state, now_us, &action);
        }
        old[slot] = contacts[i];
        old[slot].active = 1;
    }
}

void recording_finish(recording_state *state, uint64_t now_us)
{
    state->output.duration_ms = elapsed(state, now_us);
}
