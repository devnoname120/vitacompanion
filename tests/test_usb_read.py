"""Runs vitaCompanionKernelUsbRead against a fake USB controller."""
import os
import pathlib
import re
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SOURCE = ROOT / "kernel" / "usb.c"
USER_SOURCE = ROOT / "src" / "usb.c"
FUNCTIONS = ("is_connected", "vitacompanion_usb_connection_lost", "detach",
             "rx_complete", "wait_event", "cancel_receive", "keep_received",
             "receive", "vitaCompanionKernelUsbRead")

HARNESS = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define BUFFER_SIZE 65536
#define PACKET_SIZE 512
#define EP_OUT 0
#define EP_IN 1
#define EVENT_RX 1
#define EVENT_TX 2
#define ERROR_NOT_CONNECTED -100
#define ERROR_TIMEOUT -101
#define SCE_EVENT_WAITOR 0
#define SCE_EVENT_WAITCLEAR_PAT 0
#define SCE_UDCD_DEVICE_REQUEST_ATTR_PHYCONT 1
#define ENTER_SYSCALL(state) ((void)(state = 0))
#define EXIT_SYSCALL(state) ((void)(state))

typedef uint32_t SceUInt32;
typedef int SceUdcdEndpoint;
typedef struct SceUdcdDeviceRequest {
    SceUdcdEndpoint *endpoint;
    void *data;
    unsigned int attributes;
    int size;
    void (*onComplete)(struct SceUdcdDeviceRequest *req);
    int transmitted;
    int returnCode;
} SceUdcdDeviceRequest;

static SceUdcdEndpoint endpoints[2];
static SceUdcdEndpoint *endpoint_out = &endpoints[EP_OUT];
static unsigned char memory[BUFFER_SIZE];
static unsigned char *rx_buffer = memory;
static int event_flag;
static int active = 1;
static volatile int connected = 1;
static int shared;
static int link_up = 1;
static int (*shared_connected)(void);
volatile int usb_input_lost;

static unsigned int events;
static SceUdcdDeviceRequest *queued;
static int posts;
static void (*while_waiting)(void);
static void (*after_wait)(void); /* during the wait after the next one */
static void (*after_timeout)(void);
static void (*before_cancel)(void);

static void run_once(void (**hook)(void))
{
    void (*action)(void) = *hook;

    *hook = NULL;
    if (action)
        action();
}

static void ksceKernelSetEventFlag(int flag, unsigned int bits)
{
    (void)flag;
    events |= bits;
}
static void ksceKernelClearEventFlag(int flag, unsigned int bits)
{
    (void)flag;
    events &= bits;
}
static int ksceKernelWaitEventFlag(int flag, unsigned int bits, int mode,
    unsigned int *out, SceUInt32 *timeout)
{
    (void)flag;
    (void)mode;
    (void)out;
    (void)timeout;
    if (!(events & bits))
        run_once(&while_waiting);
    if (!(events & bits))
    {
        run_once(&after_timeout);
        return -1;
    }
    events &= ~bits;
    if (after_wait)
        while_waiting = after_wait;
    after_wait = NULL;
    return 0;
}
static int ksceKernelCopyToUser(void *to, const void *from, int size)
{
    memcpy(to, from, size);
    return 0;
}
static void complete(int code, int size)
{
    SceUdcdDeviceRequest *request = queued;

    queued = NULL;
    request->returnCode = code;
    request->transmitted = size;
    request->onComplete(request);
}
static int ksceUdcdReqRecv(SceUdcdDeviceRequest *request)
{
    assert(!queued);
    queued = request;
    posts++;
    return 0;
}
static int ksceUdcdReqCancelAll(SceUdcdEndpoint *endpoint)
{
    if (endpoint != &endpoints[EP_OUT])
        return 0;
    run_once(&before_cancel);
    if (queued)
        complete(-2, 0);
    return 0;
}
"""

MAIN = r"""
static void arrive(const char *text, int size)
{
    assert(queued); /* or the host would be told to wait */
    assert(size <= queued->size);
    memset(queued->data, 0, size);
    strcpy(queued->data, text);
    complete(0, size);
}
static void block(void) { arrive("block", 512); }
static void first_part(void) { arrive("first", 384); }
static void second_part(void) { arrive("second", 128); }
static void overlapping(void)
{
    arrive("second", 512);
    strcpy((char *)rx_buffer + 128, "next");
}
static void empty(void) { complete(0, 0); }
static void failure(void) { complete(-3, 0); }
static void attach(void) { connected = 1; }
static void unplug(void) { detach(NULL); }
static void replug(void) { detach(NULL); attach(); }
static int is_link_up(void) { return link_up; }

static char out[BUFFER_SIZE];

static int read_usb(unsigned int size)
{
    memset(out, 0, sizeof(out));
    return vitaCompanionKernelUsbRead(out, size, 1000);
}
static void expect(unsigned int size, int result, const char *text)
{
    int got = read_usb(size);

    if (got != result || strcmp(out, text))
    {
        printf("expected %d '%s', got %d '%s'\n", result, text, got, out);
        exit(1);
    }
}
#define BLOCK() expect(512, 512, "block")
#define NOTHING() expect(512, ERROR_TIMEOUT, "")

int main(void)
{
SCENARIO
    return 0;
}
"""


def function(source, name):
    return re.search(r"^(?:static )?\w+ %s\([^;{]*\)\n\{.*?^\}" % name, source,
                     re.M | re.S).group(0)


def extract(source):
    """The receive state and the functions under test, as they are."""
    parts = [m.group(0) for m in re.finditer(
        r"^static [^()*\n]*\brx_\w+;", source, re.M)]
    parts += [function(source, name) for name in FUNCTIONS]
    return "\n".join(parts)


class UsbReadTests(unittest.TestCase):
    def run_scenario(self, scenario):
        code = HARNESS + extract(SOURCE.read_text(encoding="utf-8")) + \
            function(USER_SOURCE.read_text(encoding="utf-8"),
                     "receive_data") + MAIN.replace("SCENARIO", scenario)
        with tempfile.TemporaryDirectory() as directory:
            source = pathlib.Path(directory) / "read.c"
            program = pathlib.Path(directory) / "read"
            source.write_text(code, encoding="utf-8")
            subprocess.run([os.environ.get("CC", "cc"), "-std=gnu99", "-Wall",
                            "-Wno-unused", str(source), "-o", str(program)],
                           check=True)
            result = subprocess.run([str(program)], capture_output=True,
                                    text=True)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_data_during_a_read(self):
        self.run_scenario("while_waiting = block; BLOCK(); NOTHING();")

    def test_timed_out_request_stays_queued(self):
        self.run_scenario("""
            NOTHING(); NOTHING(); assert(posts == 1);
            while_waiting = block; BLOCK(); assert(posts == 1);""")

    def test_data_between_two_reads(self):
        self.run_scenario("""
            NOTHING(); block(); BLOCK(); assert(posts == 1); NOTHING();""")

    def test_data_just_after_the_timeout(self):
        self.run_scenario("after_timeout = block; NOTHING(); BLOCK();")

    def test_data_between_reads_of_different_sizes(self):
        self.run_scenario("""
            NOTHING(); block(); expect(65536, 512, "block");
            expect(65536, ERROR_TIMEOUT, "");
            while_waiting = block; BLOCK();""")

    def test_data_just_before_the_cancel(self):
        self.run_scenario("""
            NOTHING(); before_cancel = block;
            expect(65536, 512, "block");""")

    def test_data_that_does_not_fit_is_kept(self):
        self.run_scenario("""
            expect(65536, ERROR_TIMEOUT, ""); arrive("long", 1024);
            expect(512, 512, "long"); expect(512, 512, "");
            NOTHING(); while_waiting = block; BLOCK();""")

    def test_request_cut_into_packets(self):
        """macOS sends 512 bytes as a packet of 384 and one of 128."""
        self.run_scenario("""
            while_waiting = first_part; after_wait = second_part;
            assert(receive_data(out, 512, 1000) == 0);
            assert(!strcmp(out, "first") && !strcmp(out + 384, "second"));
            NOTHING();""")

    def test_packet_with_the_start_of_the_next_request(self):
        self.run_scenario("""
            while_waiting = first_part; after_wait = overlapping;
            assert(receive_data(out, 512, 1000) == 0);
            assert(!strcmp(out, "first") && !strcmp(out + 384, "second"));
            expect(512, 384, "next"); NOTHING();""")

    def test_kept_data_from_before_a_replug_is_dropped(self):
        self.run_scenario("""
            expect(65536, ERROR_TIMEOUT, ""); arrive("long", 1024);
            expect(512, 512, "long"); replug(); NOTHING();""")

    def test_empty_packet_and_failure_between_two_reads(self):
        self.run_scenario("""
            NOTHING(); empty(); expect(512, 0, "");
            NOTHING(); failure(); expect(512, -3, "");
            while_waiting = block; BLOCK();""")

    def test_data_from_before_a_replug_is_dropped(self):
        self.run_scenario("""
            NOTHING(); block(); replug(); NOTHING();
            while_waiting = block; BLOCK();""")

    def test_unplugged_while_waiting(self):
        self.run_scenario("""
            while_waiting = unplug; expect(512, ERROR_NOT_CONNECTED, "");
            expect(512, ERROR_NOT_CONNECTED, "");
            attach(); while_waiting = block; BLOCK();""")

    def test_replugged_while_waiting(self):
        self.run_scenario("""
            while_waiting = replug; expect(512, ERROR_NOT_CONNECTED, "");
            NOTHING(); while_waiting = block; BLOCK();""")

    def test_data_from_before_a_replug_with_vitastream(self):
        self.run_scenario("""
            shared = 1; shared_connected = is_link_up;
            NOTHING(); block();
            link_up = 0; vitacompanion_usb_connection_lost(); link_up = 1;
            NOTHING(); while_waiting = block; BLOCK();""")


class UsbSendTests(unittest.TestCase):
    def test_every_piece_ends_with_a_short_packet(self):
        """macOS shows nothing to programs before a short packet."""
        code = r"""
#include <assert.h>
#include <string.h>
#define BLOCK_SIZE 512
static unsigned char stream[8192];
static unsigned int sent, last;
static int send_all(const void *data, unsigned int size)
{
    if (size)
    {
        memcpy(stream + sent, data, size);
        sent += size;
        last = size;
    }
    return 0;
}
""" + function(USER_SOURCE.read_text(encoding="utf-8"), "send_piece") + r"""
int main(void)
{
    static const unsigned int sizes[] = {1, 511, 512, 513, 5119, 5120};
    unsigned char data[5120];
    unsigned int i;

    for (i = 0; i < sizeof(data); ++i)
        data[i] = i * 7 + i / 256;
    for (i = 0; i < sizeof(sizes) / sizeof(sizes[0]); ++i)
    {
        sent = last = 0;
        assert(send_piece(data, sizes[i]) == 0);
        assert(sent == sizes[i] && !memcmp(stream, data, sent));
        assert(last % BLOCK_SIZE != 0);
    }
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = pathlib.Path(directory) / "send.c"
            program = pathlib.Path(directory) / "send"
            source.write_text(code, encoding="utf-8")
            subprocess.run([os.environ.get("CC", "cc"), "-std=gnu99", "-Wall",
                            str(source), "-o", str(program)], check=True)
            subprocess.run([str(program)], check=True)


class UsbBufferTests(unittest.TestCase):
    def test_allocation_and_send_limit(self):
        kernel = SOURCE.read_text(encoding="utf-8")
        user = USER_SOURCE.read_text(encoding="utf-8")
        code = r"""
#include <assert.h>
#include <stdint.h>
#include <string.h>
#include <vitacompanion_kernel.h>

#define BUFFER_SIZE VITACOMPANION_USB_MAX_TRANSFER
#define SCE_KERNEL_ALLOC_MEMBLOCK_ATTR_PHYCONT 1
#define SCE_KERNEL_ALLOC_MEMBLOCK_ATTR_HAS_ALIGNMENT 2
#define WRITE_TIMEOUT_US 1000
typedef int SceUID;
typedef struct { unsigned int size, attr, alignment; }
    SceKernelAllocMemBlockKernelOpt;

static SceUID rx_uid = -1, tx_uid = -1;
static unsigned char *rx_buffer, *tx_buffer;
static unsigned char blocks[2][BUFFER_SIZE];
static unsigned int sizes[2];
static int calls, live, fail_alloc = -1, fail_base = -1;

static int ksceKernelAllocMemBlock(const char *name, unsigned int type,
    unsigned int size, SceKernelAllocMemBlockKernelOpt *opt)
{
    int index = calls++;

    (void)name;
    assert(type == 0x10208006 && opt->alignment == 0x1000 && opt->attr == 3);
    if (index == fail_alloc)
        return -5;
    sizes[index] = size;
    live++;
    return index; /* 0 is a valid UID here */
}
static int ksceKernelGetMemBlockBase(SceUID uid, void **base)
{
    if (uid == fail_base)
        return -6;
    *base = blocks[uid];
    return 0;
}
static int ksceKernelFreeMemBlock(SceUID uid)
{
    assert(uid >= 0);
    live--;
    return 0;
}

static unsigned char sent[3 * VITACOMPANION_USB_MAX_SEND];
static unsigned int total;
int vitaCompanionKernelUsbWrite(const void *data, unsigned int size,
    unsigned int timeout_us)
{
    (void)timeout_us;
    assert(size > 0 && size <= VITACOMPANION_USB_MAX_SEND);
    memcpy(sent + total, data, size);
    total += size;
    return size;
}
""" + "\n".join(function(kernel, name) for name in (
            "alloc_buffer", "free_buffers", "alloc_buffers")) + \
            function(user, "send_all") + r"""
static void fails(int alloc, int base, int error)
{
    calls = 0;
    fail_alloc = alloc;
    fail_base = base;
    assert(alloc_buffers() == error);
    assert(live == 0 && rx_uid == -1 && tx_uid == -1);
}
int main(void)
{
    static unsigned char data[2 * VITACOMPANION_USB_MAX_SEND + 1];
    unsigned int i;

    fails(0, -1, -5);
    fails(1, -1, -5);
    fails(-1, 0, -6);
    fails(-1, 1, -6);

    calls = 0;
    fail_base = -1;
    assert(alloc_buffers() == 0 && alloc_buffers() == 0);
    assert(calls == 2 && live == 2);
    assert(rx_buffer == blocks[0] && tx_buffer == blocks[1]);
    assert(sizes[0] == BUFFER_SIZE && sizes[1] == VITACOMPANION_USB_MAX_SEND);
    free_buffers();
    free_buffers();
    assert(live == 0);

    for (i = 0; i < sizeof(data); ++i)
        data[i] = i * 7 + i / 256;
    assert(send_all(data, sizeof(data)) == 0);
    assert(total == sizeof(data) && !memcmp(sent, data, total));
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = pathlib.Path(directory) / "buffers.c"
            program = pathlib.Path(directory) / "buffers"
            source.write_text(code, encoding="utf-8")
            subprocess.run([os.environ.get("CC", "cc"), "-std=gnu99", "-Wall",
                            "-I", str(ROOT / "include"), str(source),
                            "-o", str(program)], check=True)
            subprocess.run([str(program)], check=True)

    def test_kernel_refuses_more_than_the_send_buffer(self):
        write = function(SOURCE.read_text(encoding="utf-8"),
                         "vitaCompanionKernelUsbWrite")
        self.assertIn("size > VITACOMPANION_USB_MAX_SEND", write)


class UsbCommandTests(unittest.TestCase):
    def test_longest_response_fits(self):
        """cmd_handle writes up to CMD_RES_MAX bytes, whoever calls it."""
        code = r"""
#include <assert.h>
#include <stdlib.h>
#include <string.h>
#include <vitacompanion_kernel.h>
#include "cmd.h"
#include "cmd_definitions.h"
#include "command_limits.h"

typedef struct { char text[480]; } usb_request;

static struct
{
    unsigned char data[VITACOMPANION_USB_MAX_TRANSFER];
    unsigned char guard[CMD_RES_MAX];
} memory;
static unsigned char *chunk = memory.data;
static int replies;

static void long_response(char **args, size_t count, char *response)
{
    (void)args;
    (void)count;
    memset(response, 'x', CMD_RESPONSE_MAX - 1);
    response[CMD_RESPONSE_MAX - 1] = '\0';
}
const cmd_definition *cmd_get_definition(char *name)
{
    static const cmd_definition definition = {
        .name = "long", .executor = long_response};

    return strcmp(name, "long") ? NULL : &definition;
}
static int send_data_reply(const usb_request *request, const void *data,
    unsigned int size)
{
    (void)request;
    assert(data == chunk);
    assert(size == CMD_RES_MAX - 1 && strlen(data) == size);
    replies++;
    return 0;
}
""" + function(USER_SOURCE.read_text(encoding="utf-8"), "do_command") + r"""
int main(void)
{
    static const usb_request request = {"long; long"};
    unsigned int i;

    memset(memory.guard, 0xA5, sizeof(memory.guard));
    do_command(&request);
    assert(replies == 1);
    for (i = 0; i < sizeof(memory.guard); ++i)
        assert(memory.guard[i] == 0xA5);
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            source = pathlib.Path(directory) / "command.c"
            program = pathlib.Path(directory) / "command"
            source.write_text(code, encoding="utf-8")
            subprocess.run([os.environ.get("CC", "cc"), "-std=gnu99", "-Wall",
                            "-I", str(ROOT / "src"), "-I",
                            str(ROOT / "include"), str(source),
                            str(ROOT / "src" / "cmd_dispatch.c"),
                            str(ROOT / "src" / "parser.c"),
                            "-o", str(program)], check=True)
            subprocess.run([str(program)], check=True)


class UsbAutoTests(unittest.TestCase):
    def test_setting_and_old_file(self):
        source = USER_SOURCE.read_text(encoding="utf-8")
        code = r"""
#include <assert.h>
#include <string.h>
#define CONFIG_KEY "usb"
#define OLD_AUTO_FILE "old"
typedef struct { int unused; } SceIoStat;
static const char *saved;
static int old_file;
static int config_get(const char *key, char *value, size_t capacity)
{
    assert(!strcmp(key, "usb") && capacity >= 16);
    if (!saved)
        return -1;
    strcpy(value, saved);
    return 0;
}
static int sceIoGetstat(const char *path, SceIoStat *stat)
{
    (void)stat;
    assert(!strcmp(path, "old"));
    return old_file ? 0 : -1;
}
static int automatic;
""" + function(source, "usb_is_automatic") + r"""
static int read_again(void)
{
    automatic = -1;
    return usb_is_automatic();
}
int main(void)
{
    assert(!read_again());
    old_file = 1;
    /* Only read once. */
    assert(!usb_is_automatic());
    assert(read_again());
    saved = "manual";
    assert(!read_again());
    old_file = 0;
    saved = "auto";
    assert(read_again());
    saved = "?";
    assert(!read_again());
    return 0;
}
"""
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "auto.c"
            program = pathlib.Path(directory) / "auto"
            path.write_text(code, encoding="utf-8")
            subprocess.run([os.environ.get("CC", "cc"), "-std=gnu99", "-Wall",
                            str(path), "-o", str(program)], check=True)
            subprocess.run([str(program)], check=True)


if __name__ == "__main__":
    unittest.main()
