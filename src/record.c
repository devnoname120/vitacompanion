#include "record.h"
#include "input.h"

#include <stdlib.h>
#include <vitacompanion_kernel.h>

int record_start(void)
{
    if (!input_is_ready())
        return VITACOMPANION_RECORD_ERROR_INPUT;
    return vitaCompanionKernelRecordStart();
}

int record_stop(char *buffer, size_t capacity)
{
    vitacompanion_recording *recording;
    int result;

    if (!input_is_ready())
        return VITACOMPANION_RECORD_ERROR_INPUT;
    recording = malloc(sizeof(*recording));
    if (!recording)
        return VITACOMPANION_RECORD_ERROR_FULL;
    result = vitaCompanionKernelRecordStop(recording, sizeof(*recording));
    if (result >= 0)
        result = recording->error ? recording->error :
            record_format(recording, buffer, capacity);
    free(recording);
    return result;
}
