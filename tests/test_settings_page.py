"""Runs settings/main.c, the page in the Settings app, with a made-up app."""
import pathlib
import tempfile
import unittest
import xml.etree.ElementTree as ET

from test_command_features import compile_and_run

HEADERS = {
    "psp2/kernel/clib.h": """
        #pragma once
        #include <string.h>
        #define sceClibStrnlen strnlen
        #define sceClibMemcmp memcmp
        #define sceClibMemcpy memcpy
        #define sceClibStrncmp strncmp
    """,
    "psp2/kernel/modulemgr.h": """
        #pragma once
        #define SCE_KERNEL_START_SUCCESS 0
        #define SCE_KERNEL_START_NO_RESIDENT 1
        #define SCE_KERNEL_STOP_SUCCESS 0
    """,
    "psp2/kernel/sysmem.h": """
        #pragma once
        typedef int SceUID;
        typedef unsigned int SceSize;
        #define SCE_KERNEL_MEMBLOCK_TYPE_USER_RW 1
        SceUID sceKernelAllocMemBlock(const char *name, int type,
            SceSize size, void *option);
        int sceKernelFreeMemBlock(SceUID block);
        int sceKernelGetMemBlockBase(SceUID block, void **base);
    """,
    "taihen.h": """
        #pragma once
        typedef int tai_hook_ref_t;
        #define TAI_CONTINUE(type, hook, ...) \\
            ((type)original(hook, __VA_ARGS__))
        int original(int hook, ...);
        int taiHookFunctionImport(tai_hook_ref_t *ref, const char *module,
            uint32_t library, uint32_t function, const void *replacement);
        int taiHookRelease(int hook, tai_hook_ref_t ref);
    """,
}

SOURCE = r"""
#define _GNU_SOURCE
#define _DARWIN_C_SOURCE
#define _start page_start
#define __attribute__(unused)
void page_start();
#include "settings/main.c"
#undef __attribute__

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>

#define CHECK(condition) \
    do { \
        if (!(condition)) { \
            fprintf(stderr, "line %d: %s\n", __LINE__, #condition); \
            exit(1); \
        } \
    } while (0)

static int api = VITACOMPANION_KERNEL_ABI_VERSION;
static int all = -1, hooked, released, loads, others;
static const char *opened;
static SceSize opened_size;
static void *memory;
static int allocations, no_memory;

int vitaCompanionKernelGetApiVersion(void) { return api; }
int vitaCompanionKernelSettings(int value)
{
    if (value >= 0)
        all = value;
    return all;
}
int taiHookFunctionImport(tai_hook_ref_t *ref, const char *module,
    uint32_t library, uint32_t function, const void *replacement)
{
    (void)library;
    (void)function;
    CHECK(module && replacement);
    /* Only the first one is there before the core has loaded. */
    CHECK(hooked == 0 || loads > 1);
    *ref = ++hooked;
    return hooked;
}
int taiHookRelease(int hook, tai_hook_ref_t ref)
{
    CHECK(hook == ref);
    ++released;
    return 0;
}
int original(int hook, ...)
{
    va_list arguments;

    if (hook == refs[LOAD])
        return 100 + loads++;
    if (hook != refs[OPEN_XML])
        return 7 + others++;
    va_start(arguments, hook);
    (void)va_arg(arguments, void *);
    opened = va_arg(arguments, const char *);
    opened_size = va_arg(arguments, SceSize);
    va_end(arguments);
    return 5;
}
SceUID sceKernelAllocMemBlock(const char *name, int type, SceSize size,
    void *option)
{
    (void)name;
    (void)type;
    (void)option;
    CHECK(!memory && size % 4096 == 0);
    if (no_memory)
        return -1;
    memory = malloc(size);
    ++allocations;
    return 50;
}
int sceKernelFreeMemBlock(SceUID id)
{
    CHECK(id == 50 && memory);
    free(memory);
    memory = NULL;
    return 0;
}
int sceKernelGetMemBlockBase(SceUID id, void **base)
{
    CHECK(id == 50);
    *base = memory;
    return 0;
}

#define XML "<r><link id=\"a\"/><link id=\"network_settings\"/></r>"

int main(void)
{
    static char big[9000];
    key_info info = {.name = "3"};
    FILE *file;
    int value = -5;
    int i;

    api = 6;
    CHECK(module_start(0, NULL) == SCE_KERNEL_START_NO_RESIDENT && !hooked);
    api = VITACOMPANION_KERNEL_ABI_VERSION;
    CHECK(module_start(0, NULL) == SCE_KERNEL_START_SUCCESS && hooked == 1);
    CHECK(load_module("vs0:other.suprx", 0, NULL, 0, NULL, NULL) == 100);
    CHECK(load_module(NULL, 0, NULL, 0, NULL, NULL) == 101 && hooked == 1);
    CHECK(load_module(CORE_PATH, 0, NULL, 0, NULL, NULL) == 102);
    CHECK(hooked == HOOKS);
    load_module(CORE_PATH, 0, NULL, 0, NULL, NULL);
    CHECK(hooked == HOOKS);

    /* Other XML is passed on as it is. */
    CHECK(open_xml(NULL, "<r/>", 4, NULL) == 5);
    CHECK(!strcmp(opened, "<r/>") && opened_size == 4 && !memory);
    CHECK(open_xml(NULL, NULL, 0, NULL) == 5 && !opened);
    no_memory = 1;
    open_xml(NULL, XML, sizeof(XML) - 1, NULL);
    CHECK(!strcmp(opened, XML) && opened_size == sizeof(XML) - 1);
    no_memory = 0;

    open_xml(NULL, XML, sizeof(XML) - 1, NULL);
    open_xml(NULL, XML, sizeof(XML) - 1, NULL);
    CHECK(allocations == 1);
    CHECK(opened_size == sizeof(XML) - 1 + PAGE_SIZE);
    file = fopen(OUTPUT, "wb");
    CHECK(file && fwrite(opened, 1, opened_size, file) == opened_size);
    fclose(file);

    /* It makes room for a longer one. */
    memset(big, ' ', sizeof(big));
    memcpy(big + sizeof(big) - sizeof(XML), XML, sizeof(XML) - 1);
    open_xml(NULL, big, sizeof(big), NULL);
    CHECK(allocations == 2 && opened_size == sizeof(big) + PAGE_SIZE);

    /* The values: not known, then known. */
    CHECK(get_key_info(CATEGORY, &info, 1) == 0);
    CHECK(info.type == TYPE_INT && info.value_size == 4);
    CHECK(get_int(CATEGORY, "0", &value) < 0 && value == -5);
    CHECK(set_int(CATEGORY, "0", 1) < 0 && all == -1);
    all = 0;
    for (i = 0; i < VITACOMPANION_SETTINGS; ++i)
    {
        char name[] = {(char)('0' + i), '\0'};

        CHECK(set_int(CATEGORY, name, i == 0 ? 3 : 1) == 0);
        CHECK(get_int(CATEGORY, name, &value) == 0);
        CHECK(value == (i == 0 ? 3 : 1));
    }
    CHECK(all == 0x557);
    CHECK(set_int(CATEGORY, "2", 0) == 0 && all == 0x547);

    /* Everything else is the system's. */
    CHECK(!others);
    CHECK(get_int("/CONFIG/SYSTEM", "0", &value) == 7);
    CHECK(get_int(CATEGORY "X", "0", &value) == 8);
    CHECK(set_int(CATEGORY, "6", 1) == 9);
    CHECK(set_int(CATEGORY, "00", 1) == 10);
    CHECK(get_int(NULL, "0", &value) == 11);
    CHECK(get_key_info("/CONFIG/SYSTEM", &info, 1) == 12);
    CHECK(get_key_info(CATEGORY, &info, 2) == 13 && all == 0x547);

    CHECK(module_stop(0, NULL) == SCE_KERNEL_STOP_SUCCESS);
    CHECK(released == HOOKS && !memory);
    return 0;
}
"""

# The numbers of the settings and of their values, in the order of
# src/settings.c: tests/test_settings.py checks that one.
SETTINGS = {
    "0": ("Stay awake", {"0", "1", "2", "3"}),
    "1": ("On battery", {"0", "1"}),
    "2": ("Plugged in", {"0", "1"}),
    "3": ("Restart after a crash", set()),
    "4": ("Connect over USB at startup", set()),
    "5": ("Keep reconnecting to the Wi-Fi", set()),
}


class SettingsPageTests(unittest.TestCase):
    def test_page(self):
        with tempfile.TemporaryDirectory() as folder:
            output = pathlib.Path(folder) / "page.xml"
            compile_and_run(SOURCE, (), headers=HEADERS, include_dirs=(".",),
                            extra_cflags=(f'-DOUTPUT="{output}"',
                                          "-fsanitize=address"))
            root = ET.parse(output).getroot()

        self.assertEqual(["a", "vc", "network_settings"],
                         [child.get("id") for child in root])
        identifiers = [item.get("id") for item in root.iter() if item.get("id")]
        self.assertEqual(len(identifiers), len(set(identifiers)))
        found = {}
        for item in root.iter():
            if item.get("key"):
                category, name = item.get("key").rsplit("/", 1)
                self.assertEqual("/CONFIG/VITACOMPANION", category)
                found[name] = (item.get("title"),
                               {value.get("value") for value in item})
                self.assertEqual("list" if len(item) else "toggle_switch",
                                 item.tag)
        self.assertEqual(SETTINGS, found)


if __name__ == "__main__":
    unittest.main()
