#include "record.h"
#include "command_limits.h"

#include <stdarg.h>
#include <stdio.h>
#include <string.h>

static const char *const buttons[] = {
    "select", "l3", "r3", "start", "up", "right", "down", "left",
    "l", "r", "l1", "r1", "triangle", "circle", "cross", "square", "ps"
};

static int append(char **cursor, size_t *remaining, const char *format, ...)
{
    int written;
    va_list arguments;

    va_start(arguments, format);
    written = vsnprintf(*cursor, *remaining, format, arguments);
    va_end(arguments);
    if (written < 0 || (size_t)written >= *remaining)
        return -1;
    *cursor += written;
    *remaining -= (size_t)written;
    return 0;
}

int record_format(const vitacompanion_recording *recording,
    char *buffer, size_t capacity)
{
    char *cursor = buffer;
    size_t remaining = capacity;
    uint32_t time_ms = 0;
    uint32_t index;

    if (!buffer || !capacity)
        return -1;
    buffer[0] = '\0';
    if (!recording || recording->error ||
        recording->count > VITACOMPANION_RECORD_MAX_EVENTS ||
        capacity > CMD_REQUEST_MAX ||
        append(&cursor, &remaining, "release all;") < 0)
        goto error;

    for (index = 0; index < recording->count; ++index) {
        const vitacompanion_record_event *event = &recording->events[index];
        const vitacompanion_input_action *action = &event->action;
        const char *verb = action->active ? "press" : "release";
        unsigned int bit;

        if (event->time_ms < time_ms ||
            event->time_ms > recording->duration_ms)
            goto error;
        if (event->time_ms != time_ms &&
            append(&cursor, &remaining, " wait %ums;",
                (unsigned int)(event->time_ms - time_ms)) < 0)
            goto error;
        time_ms = event->time_ms;
        switch (action->type) {
        case VITACOMPANION_INPUT_BUTTON:
            for (bit = 0; bit < 17 && action->data.button.mask != (1u << bit); ++bit) {}
            if (bit == 17 || append(&cursor, &remaining,
                    " %s %s;", verb, buttons[bit]) < 0)
                goto error;
            break;
        case VITACOMPANION_INPUT_ANALOG:
            if (action->data.analog.stick > VITACOMPANION_STICK_RIGHT ||
                !action->active || append(&cursor, &remaining,
                    " press %s-stick %u %u;",
                    action->data.analog.stick == VITACOMPANION_STICK_LEFT ? "left" : "right",
                    (unsigned int)action->data.analog.x,
                    (unsigned int)action->data.analog.y) < 0)
                goto error;
            break;
        case VITACOMPANION_INPUT_TOUCH:
            if (action->data.touch.port > VITACOMPANION_TOUCH_REAR ||
                action->data.touch.slot >= VITACOMPANION_TOUCH_SLOTS ||
                action->data.touch.x > VITACOMPANION_TOUCH_MAX_X ||
                action->data.touch.y > VITACOMPANION_TOUCH_MAX_Y ||
                append(&cursor, &remaining, " %s %s-touch %u", verb,
                    action->data.touch.port == VITACOMPANION_TOUCH_FRONT ? "front" : "rear",
                    (unsigned int)action->data.touch.slot) < 0)
                goto error;
            if (action->active && append(&cursor, &remaining, " %u %u",
                    (unsigned int)action->data.touch.x,
                    (unsigned int)action->data.touch.y) < 0)
                goto error;
            if (append(&cursor, &remaining, ";") < 0)
                goto error;
            break;
        default:
            goto error;
        }
    }
    if (recording->duration_ms > time_ms &&
        append(&cursor, &remaining, " wait %ums;",
            (unsigned int)(recording->duration_ms - time_ms)) < 0)
        goto error;
    if (append(&cursor, &remaining, " release all;\n") < 0)
        goto error;
    return 0;

error:
    buffer[0] = '\0';
    return -1;
}
