#include "config.h"

#include <psp2/io/fcntl.h>
#include <psp2/kernel/threadmgr.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define NEW_FILE CONFIG_FILE ".new"
#define CONFIG_MAX 4096
#define LINE_MAX 128
#define ERROR_NO_FILE ((int)0x80010002)

typedef struct
{
    char *start;
    char *end; /* without the line ending */
    char *value;
    char *value_end;
} config_line;

static bool is_space(char c)
{
    return c == ' ' || c == '\t' || c == '\r';
}

static void trim(char **start, char **end)
{
    while (*start < *end && is_space(**start))
        ++*start;
    while (*end > *start && is_space((*end)[-1]))
        --*end;
}

/* Finds the line of a key. Comments start with #. The lines may end with CRLF,
 * and the file start with the mark that Notepad adds (UTF-8 BOM). */
static bool find_line(char *text, size_t size, const char *key,
    config_line *line)
{
    char *text_end = text + size;
    char *next;

    if (size >= 3 && !memcmp(text, "\xEF\xBB\xBF", 3))
        text += 3;
    for (line->start = text; line->start < text_end; line->start = next)
    {
        char *name = line->start;
        char *name_end;

        line->end = memchr(name, '\n', text_end - name);
        next = line->end ? line->end + 1 : text_end;
        if (!line->end)
            line->end = text_end;
        if (line->end > name && line->end[-1] == '\r')
            --line->end;

        name_end = memchr(name, '=', line->end - name);
        if (!name_end)
            continue;
        line->value = name_end + 1;
        line->value_end = line->end;
        trim(&line->value, &line->value_end);
        trim(&name, &name_end);
        if (name < name_end && *name != '#' &&
            (size_t)(name_end - name) == strlen(key) &&
            !memcmp(name, key, name_end - name))
            return true;
    }
    return false;
}

/* The size, 0 without a file. */
static int read_file(char *text)
{
    SceUID fd = sceIoOpen(CONFIG_FILE, SCE_O_RDONLY, 0);
    int size;

    /* The power went out while it was being replaced. */
    if (fd == ERROR_NO_FILE)
        fd = sceIoOpen(NEW_FILE, SCE_O_RDONLY, 0);
    if (fd == ERROR_NO_FILE)
        return 0;
    if (fd < 0)
        return fd;
    size = sceIoRead(fd, text, CONFIG_MAX + 1);
    sceIoClose(fd);
    return size > CONFIG_MAX ? -1 : size;
}

static int write_parts(SceUID fd, const char *const *parts,
    const size_t *sizes, int count)
{
    int i;

    for (i = 0; i < count; ++i)
    {
        int written = sizes[i] ? sceIoWrite(fd, parts[i], sizes[i]) : 0;

        if (written != (int)sizes[i])
            return written < 0 ? written : -1;
    }
    return 0;
}

/* Commands, the USB connection and `recover` may all use the file. */
static int busy;

static void lock(void)
{
    while (__atomic_exchange_n(&busy, 1, __ATOMIC_ACQUIRE))
        sceKernelDelayThread(1000);
}

static void unlock(void)
{
    __atomic_store_n(&busy, 0, __ATOMIC_RELEASE);
}

static int get_value(const char *key, char *value, size_t capacity)
{
    char *text = malloc(CONFIG_MAX + 1);
    config_line line;
    int result = -1;
    int size;

    if (!text)
        return -1;
    size = read_file(text);
    if (size > 0 && find_line(text, size, key, &line) &&
        (size_t)(line.value_end - line.value) < capacity)
    {
        size_t length = line.value_end - line.value;

        memcpy(value, line.value, length);
        value[length] = '\0';
        result = 0;
    }
    free(text);
    return result;
}

static int set_value(const char *key, const char *value)
{
    char changed[LINE_MAX];
    char *text = malloc(CONFIG_MAX + 1);
    config_line line;
    const char *parts[4];
    size_t sizes[4];
    SceUID fd;
    int length = snprintf(changed, sizeof(changed), "%s=%s", key, value);
    int result = -1;
    int closed;
    int size;

    if (!text || length < 0 || length >= (int)sizeof(changed))
        goto end;
    /* Do not replace a file that could not be read. */
    size = read_file(text);
    if (size < 0)
    {
        result = size;
        goto end;
    }

    parts[0] = text;
    parts[2] = changed;
    sizes[2] = length;
    if (find_line(text, size, key, &line))
    {
        sizes[0] = line.start - text;
        sizes[1] = 0;
        parts[3] = line.end;
        sizes[3] = text + size - line.end;
    }
    else
    {
        sizes[0] = size;
        parts[1] = "\n";
        sizes[1] = size > 0 && text[size - 1] != '\n';
        parts[3] = "\n";
        sizes[3] = 1;
    }

    fd = sceIoOpen(NEW_FILE, SCE_O_WRONLY | SCE_O_CREAT | SCE_O_TRUNC, 0666);
    if (fd < 0)
    {
        result = fd;
        goto end;
    }
    result = write_parts(fd, parts, sizes, 4);
    closed = sceIoClose(fd);
    if (result >= 0)
        result = closed;
    if (result < 0)
    {
        sceIoRemove(NEW_FILE);
        goto end;
    }
    /* A file cannot be renamed over another one. */
    sceIoRemove(CONFIG_FILE);
    result = sceIoRename(NEW_FILE, CONFIG_FILE);

end:
    free(text);
    return result;
}

int config_get(const char *key, char *value, size_t capacity)
{
    int result;

    lock();
    result = get_value(key, value, capacity);
    unlock();
    return result;
}

int config_set(const char *key, const char *value)
{
    int result;

    lock();
    result = set_value(key, value);
    unlock();
    return result;
}
