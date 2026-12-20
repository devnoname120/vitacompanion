#pragma once

#include <stddef.h>
#include <stdint.h>

/* UINT32_MAX means no unique, verified native request dispatcher was found. */
uint32_t screenshot_find_request(const uint8_t *text, size_t size,
    uint32_t address);
