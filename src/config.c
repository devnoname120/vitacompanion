#include "config.h"

#include <psp2/io/fcntl.h>
#include <psp2/io/stat.h>
#include <psp2/kernel/threadmgr.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>

#define CONFIG_MAX 4096
#define LINE_MAX 128
#define ERROR_NO_FILE ((int)0x80010002)

typedef struct
{
    const char *path;
    const char *new_path; /* while it is being replaced */
    const char *header;
} config_file;

static const config_file settings_file = {CONFIG_FILE, CONFIG_FILE ".new",
    "# Settings of VitaCompanion, read when the console starts.\n"
    "# The `config` command changes them without a restart.\n"};
static const config_file state_file = {STATE_FILE, STATE_FILE ".new",
    "# Written by VitaCompanion. Do not change it.\n"};

static const struct
{
    const char *key;
    const char *value; /* the default */
    const char *comment;
} settings[] = {
    {"nosleep", "always",
        "Stay awake: never, plugged, battery (plugged in, or 20% or more), always"},
    {"power_button_on_battery", "standby",
        "The power button on battery: standby, screen_off"},
    {"power_button_on_charge", "screen_off",
        "The power button when plugged in: screen_off, standby"},
    {"restart_on_crash", "off",
        "Restart the console after a crash or a freeze: off, on"},
    {"usb", "manual",
        "Use the USB cable from every start on: manual, auto"},
    {"wifi", "reconnect",
        "When the Wi-Fi is lost: reconnect (keep trying), system (may give up)"},
};

#define SETTING_COUNT (sizeof(settings) / sizeof(settings[0]))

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
static int read_file(const config_file *file, char *text)
{
    SceUID fd = sceIoOpen(file->path, SCE_O_RDONLY, 0);
    int size;

    /* The power went out while it was being replaced. */
    if (fd == ERROR_NO_FILE)
        fd = sceIoOpen(file->new_path, SCE_O_RDONLY, 0);
    if (fd == ERROR_NO_FILE)
        return 0;
    if (fd < 0)
        return fd;
    size = sceIoRead(fd, text, CONFIG_MAX + 1);
    sceIoClose(fd);
    return size > CONFIG_MAX ? -1 : size;
}

static int replace_file(const config_file *file, const char *text, int size)
{
    SceUID fd = sceIoOpen(file->new_path,
        SCE_O_WRONLY | SCE_O_CREAT | SCE_O_TRUNC, 0666);
    int closed;
    int result;

    if (fd < 0)
        return fd;
    result = sceIoWrite(fd, text, size);
    if (result >= 0 && result != size)
        result = -1;
    closed = sceIoClose(fd);
    if (result >= 0)
        result = closed;
    if (result < 0)
    {
        sceIoRemove(file->new_path);
        return result;
    }
    /* A file cannot be renamed over another one. */
    sceIoRemove(file->path);
    return sceIoRename(file->new_path, file->path);
}

/* Each of these returns the new size, or -1 if it does not fit. */
static int append(char *text, int size, const char *part)
{
    size_t length = strlen(part);

    if (size < 0 || length > (size_t)(CONFIG_MAX - size))
        return -1;
    memcpy(text + size, part, length);
    return size + (int)length;
}

/* With its comment, if it is a setting. */
static int append_line(const config_file *file, char *text, int size,
    const char *key, const char *value)
{
    unsigned int i;

    if (size == 0)
        size = append(text, size, file->header);
    else if (text[size - 1] != '\n')
        size = append(text, size, "\n");
    for (i = 0; file == &settings_file && i < SETTING_COUNT; ++i)
    {
        if (strcmp(key, settings[i].key))
            continue;
        size = append(text, size, "\n# ");
        size = append(text, size, settings[i].comment);
        size = append(text, size, "\n");
    }
    size = append(text, size, key);
    size = append(text, size, "=");
    size = append(text, size, value);
    return append(text, size, "\n");
}

static int replace_line(char *text, int size, const config_line *line,
    const char *key, const char *value)
{
    size_t key_length = strlen(key);
    size_t value_length = strlen(value);
    size_t length = key_length + 1 + value_length;
    size_t old_length = line->end - line->start;
    char *start = line->start;

    if (length > CONFIG_MAX || size - old_length + length > CONFIG_MAX)
        return -1;
    memmove(start + length, line->end, text + size - line->end);
    memcpy(start, key, key_length);
    start[key_length] = '=';
    memcpy(start + key_length + 1, value, value_length);
    return (int)(size - old_length + length);
}

/* Commands, the USB connection and the crash count may all use the files. */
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

static int get_value(const config_file *file, const char *key, char *value,
    size_t capacity)
{
    char *text = malloc(CONFIG_MAX + 1);
    config_line line;
    int result = -1;
    int size;

    if (!text)
        return -1;
    lock();
    size = read_file(file, text);
    unlock();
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

static int set_value(const config_file *file, const char *key,
    const char *value)
{
    char *text = malloc(CONFIG_MAX + 1);
    config_line line;
    int size;

    if (!text || strlen(key) + strlen(value) + 1 >= LINE_MAX)
    {
        free(text);
        return -1;
    }
    lock();
    /* Do not replace a file that could not be read. */
    size = read_file(file, text);
    if (size >= 0)
        size = find_line(text, size, key, &line) ?
            replace_line(text, size, &line, key, value) :
            append_line(file, text, size, key, value);
    if (size >= 0)
        size = replace_file(file, text, size);
    unlock();
    free(text);
    return size;
}

/* Version 1.14 kept the files next to the folder. */
static void move_old_files(void)
{
    static const char *const files[][2] = {
        {CONFIG_FOLDER ".cfg", CONFIG_FILE},
        {CONFIG_FOLDER ".cfg.new", CONFIG_FILE ".new"},
        {CONFIG_FOLDER "_state.cfg", STATE_FILE},
        {CONFIG_FOLDER "_state.cfg.new", STATE_FILE ".new"},
    };
    unsigned int i;

    sceIoMkdir(CONFIG_FOLDER, 0777);
    /* This fails if the file is not there, or the new one is already. */
    for (i = 0; i < sizeof(files) / sizeof(files[0]); ++i)
        sceIoRename(files[i][0], files[i][1]);
}

int config_start(bool usb_automatic)
{
    char *text = malloc(CONFIG_MAX + 1);
    config_line line;
    bool changed = false;
    unsigned int i;
    int size;

    if (!text)
        return -1;
    lock();
    move_old_files();
    size = read_file(&settings_file, text);
    for (i = 0; i < SETTING_COUNT && size >= 0; ++i)
    {
        const char *value = settings[i].value;

        if (find_line(text, size, settings[i].key, &line))
            continue;
        if (usb_automatic && !strcmp(settings[i].key, "usb"))
            value = "auto";
        size = append_line(&settings_file, text, size, settings[i].key, value);
        changed = true;
    }
    if (changed && size >= 0)
        size = replace_file(&settings_file, text, size);
    unlock();
    free(text);
    return size < 0 ? size : 0;
}

int config_get(const char *key, char *value, size_t capacity)
{
    return get_value(&settings_file, key, value, capacity);
}

int config_set(const char *key, const char *value)
{
    return set_value(&settings_file, key, value);
}

int state_get(const char *key, char *value, size_t capacity)
{
    return get_value(&state_file, key, value, capacity);
}

int state_set(const char *key, const char *value)
{
    return set_value(&state_file, key, value);
}
