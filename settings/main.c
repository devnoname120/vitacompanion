/* A page for VitaCompanion in the Settings app, and only loaded there.
 *
 * The app makes its pages from XML: this adds one to the XML of its first page.
 * The app keeps the values in the registry: this answers for the keys of the
 * page, with what the kernel module passes to and from VitaCompanion. */
#include <psp2/kernel/clib.h>
#include <psp2/kernel/modulemgr.h>
#include <psp2/kernel/sysmem.h>
#include <stdbool.h>
#include <stdint.h>
#include <taihen.h>
#include <vitacompanion_kernel.h>

#define CORE_PATH "vs0:app/NPXS10015/system_settings_core.suprx"
#define CATEGORY "/CONFIG/VITACOMPANION"
#define TYPE_INT 0

/* The keys are the numbers of the settings, in the order of src/settings.c, and
 * the values those of its lists. */
#define KEY(number) "key=\"" CATEGORY "/" number "\" icon=\"tex_spanner\""
#define ITEM(id, value, title) \
    "<list_item id=\"vc_" id "\" title=\"" title "\" value=\"" value "\"/>"

static const char page[] =
    "<setting_list id=\"vc\" title=\"VitaCompanion\" icon=\"tex_spanner\">"
    "<list id=\"vc_0\" title=\"Stay awake\" " KEY("0") ">"
    ITEM("0_3", "3", "Always")
    ITEM("0_2", "2", "Plugged in, or battery at 20% or more")
    ITEM("0_1", "1", "Plugged in")
    ITEM("0_0", "0", "Never")
    "</list>"
    "<setting_list id=\"vc_power\" title=\"Power button\" icon=\"tex_spanner\">"
    "<list id=\"vc_1\" title=\"On battery\" " KEY("1") ">"
    ITEM("1_0", "0", "Standby")
    ITEM("1_1", "1", "Only turn off the screen")
    "</list>"
    "<list id=\"vc_2\" title=\"Plugged in\" " KEY("2") ">"
    ITEM("2_1", "1", "Only turn off the screen")
    ITEM("2_0", "0", "Standby")
    "</list>"
    "</setting_list>"
    "<toggle_switch id=\"vc_3\" title=\"Restart after a crash\" " KEY("3") "/>"
    "<toggle_switch id=\"vc_4\" title=\"Connect over USB at startup\" "
    KEY("4") "/>"
    "<toggle_switch id=\"vc_5\" title=\"Keep reconnecting to the Wi-Fi\" "
    KEY("5") "/>"
    "</setting_list>";
#define PAGE_SIZE (sizeof(page) - 1)

typedef struct {
    SceSize size;
    const char *name;
    uint16_t type;
    uint16_t value_size;
    uint32_t value;
} key_info;

enum { LOAD, OPEN_XML, KEY_INFO, GET_INT, SET_INT, HOOKS };
static tai_hook_ref_t refs[HOOKS];
static SceUID hooks[HOOKS] = {-1, -1, -1, -1, -1};
static SceUID block = -1;
static SceSize block_size;

/* Where the text starts, or the size. */
static SceSize find(const char *data, SceSize size, const char *text)
{
    SceSize length = sceClibStrnlen(text, 64);
    SceSize i;

    for (i = 0; i + length <= size; ++i)
        if (!sceClibMemcmp(data + i, text, length))
            return i;
    return size;
}

/* The XML with the page before the one of the network, or as it was. */
static const char *add_page(const char *xml, SceSize *size)
{
    SceSize before = find(xml, *size, "<link id=\"network_settings\"");
    SceSize needed;
    void *copy;

    if (before == *size)
        return xml;

    /* The app reads it again for each page. */
    needed = (*size + PAGE_SIZE + 0xFFF) & ~0xFFFu;
    if (block >= 0 && needed > block_size)
    {
        sceKernelFreeMemBlock(block);
        block = -1;
    }
    if (block < 0)
    {
        block = sceKernelAllocMemBlock("vitacompanion_settings",
            SCE_KERNEL_MEMBLOCK_TYPE_USER_RW, needed, NULL);
        block_size = needed;
    }
    if (block < 0 || sceKernelGetMemBlockBase(block, &copy) < 0)
        return xml;
    sceClibMemcpy(copy, xml, before);
    sceClibMemcpy((char *)copy + before, page, PAGE_SIZE);
    sceClibMemcpy((char *)copy + before + PAGE_SIZE, xml + before,
        *size - before);
    *size += PAGE_SIZE;
    return copy;
}

/* paf::MemFile::Open: the first argument is where its result goes. */
static int open_xml(void *result, const char *xml, SceSize size, int *error)
{
    if (xml)
        xml = add_page(xml, &size);
    return TAI_CONTINUE(int, refs[OPEN_XML], result, xml, size, error);
}

static void hook(int i, const char *module, uint32_t library, uint32_t function,
    const void *replacement)
{
    hooks[i] = taiHookFunctionImport(&refs[i], module, library, function,
        replacement);
}

/* How far to shift the value of a key, or -1 if it is not one of the page. */
static int find_key(const char *category, const char *name)
{
    if (!category || !name ||
        sceClibStrncmp(category, CATEGORY, sizeof(CATEGORY)) ||
        name[0] < '0' || name[0] >= '0' + VITACOMPANION_SETTINGS || name[1])
        return -1;
    return (name[0] - '0') * VITACOMPANION_SETTING_BITS;
}

static int get_key_info(const char *category, key_info *info, int count)
{
    if (count != 1 || !info || find_key(category, info->name) < 0)
        return TAI_CONTINUE(int, refs[KEY_INFO], category, info, count);
    info->type = TYPE_INT;
    info->value_size = sizeof(int);
    return 0;
}

static int get_int(const char *category, const char *name, int *value)
{
    int shift = find_key(category, name);
    int all;

    if (shift < 0)
        return TAI_CONTINUE(int, refs[GET_INT], category, name, value);
    all = vitaCompanionKernelSettings(-1);
    if (all < 0)
        return all;
    *value = all >> shift & VITACOMPANION_SETTING_MASK;
    return 0;
}

static int set_int(const char *category, const char *name, int value)
{
    int shift = find_key(category, name);
    int all;

    if (shift < 0)
        return TAI_CONTINUE(int, refs[SET_INT], category, name, value);
    all = vitaCompanionKernelSettings(-1);
    if (all >= 0)
        all = vitaCompanionKernelSettings(
            (all & ~(VITACOMPANION_SETTING_MASK << shift)) |
            (value & VITACOMPANION_SETTING_MASK) << shift);
    return all < 0 ? all : 0;
}

static SceUID load_module(const char *name, SceSize argc, const void *args,
    int flags, void *option, int *status)
{
    bool is_core = name && hooks[OPEN_XML] < 0 &&
        !sceClibStrncmp(name, CORE_PATH, sizeof(CORE_PATH));
    SceUID module;

    module = TAI_CONTINUE(SceUID, refs[LOAD], name, argc, args, flags, option,
        status);
    if (is_core && module >= 0)
    {
        /* taiHEN calls the hooks in the order in which they were added. Other
         * plugins (such as HENkaku's) replace all of the XML, and have added
         * theirs by now. */
        hook(OPEN_XML, "SceSettings", 0x3D643CE8, 0x19FE55A8, open_xml);
        hook(KEY_INFO, "SceSystemSettingsCore", 0xC436F916, 0x58421DD1,
            get_key_info);
        hook(GET_INT, "SceSystemSettingsCore", 0xC436F916, 0x16DDF3DC, get_int);
        hook(SET_INT, "SceSystemSettingsCore", 0xC436F916, 0xD72EA399, set_int);
    }
    return module;
}

void _start() __attribute__((weak, alias("module_start")));
int module_start(SceSize argc, const void *args)
{
    (void)argc;
    (void)args;

    if (vitaCompanionKernelGetApiVersion() != VITACOMPANION_KERNEL_ABI_VERSION)
        return SCE_KERNEL_START_NO_RESIDENT;
    hook(LOAD, "SceSettings", 0xCAE9ACE6, 0x2DCC4AFA, load_module);
    return hooks[LOAD] < 0 ? SCE_KERNEL_START_NO_RESIDENT :
        SCE_KERNEL_START_SUCCESS;
}

int module_stop(SceSize argc, const void *args)
{
    int i;

    (void)argc;
    (void)args;
    for (i = 0; i < HOOKS; ++i)
        if (hooks[i] >= 0)
            taiHookRelease(hooks[i], refs[i]);
    if (block >= 0)
        sceKernelFreeMemBlock(block);
    return SCE_KERNEL_STOP_SUCCESS;
}
