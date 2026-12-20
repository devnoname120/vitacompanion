#include "screenshot_resolve.h"

#include <string.h>

static uint16_t read16(const uint8_t *data)
{
    return (uint16_t)((uint16_t)data[0] | ((uint16_t)data[1] << 8));
}

static int move_immediate(const uint8_t *code, uint16_t opcode,
    unsigned int reg, uint32_t *value)
{
    uint16_t first = read16(code);
    uint16_t second = read16(code + 2);

    if ((first & 0xFBF0) != opcode || ((second >> 8) & 15) != reg ||
        (second & 0x8000) != 0)
        return 0;
    *value = ((uint32_t)(first & 15) << 12) |
        ((uint32_t)(first & 0x400) << 1) |
        ((uint32_t)(second & 0x7000) >> 4) | (second & 255);
    return 1;
}

uint32_t screenshot_find_request(const uint8_t *text, size_t size,
    uint32_t address)
{
    static const char event[] = "ScreenShotCapture";
    uint32_t found = UINT32_MAX;
    size_t i;

    if (!text || size < 36 || size > UINT32_MAX - address)
        return UINT32_MAX;

    for (i = 0; i <= size - 36; i += 2)
    {
        const uint8_t *code = text + i;
        uint32_t queue_low, queue_high, name_low, name_high;
        uint32_t callback_low, callback_high, name, callback;

        /* PUSH {r4,lr}; MOV r3,r0; MOVW/MOVT r0; CBZ r0;
         * MOVW r1; MOVW r2; MOVT r1; MOVT r2; BLX; POP {r4,pc}.
         * This queues the capture on PAF's main thread. Calling the capture
         * callback itself from our network thread would be unsafe. */
        if (read16(code) != 0xB510 || read16(code + 2) != 0x1C03 ||
            read16(code + 12) != 0xB148 ||
            read16(code + 34) != 0xBD10 ||
            (read16(code + 30) & 0xF800) != 0xF000 ||
            (read16(code + 32) & 0xD001) != 0xC000 ||
            !move_immediate(code + 4, 0xF240, 0, &queue_low) ||
            !move_immediate(code + 8, 0xF2C0, 0, &queue_high) ||
            !move_immediate(code + 14, 0xF240, 1, &name_low) ||
            !move_immediate(code + 18, 0xF240, 2, &callback_low) ||
            !move_immediate(code + 22, 0xF2C0, 1, &name_high) ||
            !move_immediate(code + 26, 0xF2C0, 2, &callback_high))
            continue;

        name = name_low | (name_high << 16);
        callback = callback_low | (callback_high << 16);
        if (name < address || name - address > size - sizeof(event) ||
            !(callback & 1) || (callback & ~1u) < address ||
            (callback & ~1u) - address >= size ||
            memcmp(text + (name - address), event, sizeof(event)) != 0)
            continue;

        if (found != UINT32_MAX)
            return UINT32_MAX;
        found = (uint32_t)i;
    }
    return found;
}
