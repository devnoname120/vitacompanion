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


if __name__ == "__main__":
    unittest.main()
