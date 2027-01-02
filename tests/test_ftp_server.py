"""Runs the FTP server thread against fake sockets and threads."""
import os
import pathlib
import re
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor" / "libftpvita"

HARNESS = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define PATH_MAX 1024
#define FTP_PORT 1337
#define FTP_DEFAULT_PATH "/"
#define THREAD_STACK_SIZE (16 * 1024)
#define CONTROL_SOCKET_SEND_TIMEOUT_US 0
#define CONTROL_SOCKET_IDLE_TIMEOUT_US 0
#define SCE_NET_AF_INET 0
#define SCE_NET_SOCK_STREAM 0
#define SCE_NET_INADDR_ANY 0
#define UNUSED(x) (void)(x)
#define INFO(...) ((void)0)
#define DEBUG(...) ((void)0)
#define sceNetHtonl(x) (x)
#define sceNetHtons(x) (x)

typedef int SceUID;
typedef unsigned int SceSize;
typedef struct { int unused; } SceNetSockaddr;
typedef struct {
    int sin_family;
    struct { unsigned int s_addr; } sin_addr;
    unsigned short sin_port;
} SceNetSockaddrIn;
"""

FAKES = r"""
static int server_sockfd = -1;
static volatile int server_stopping;
static volatile int server_start_state;
static unsigned int next_client_id;

static int no_memory;       /* thread creations that fail from now on */
static int created, started, deleted;
static int ready = -1;      /* created, but neither started nor deleted */
static int delays, accepts, closed, stop_on_delay;
static int list_full, malloc_fails, start_fails;

static void *test_malloc(size_t size)
{
    return malloc_fails ? NULL : malloc(size);
}
#define malloc test_malloc

static int client_thread(SceSize args, void *argp)
{
    (void)args;
    (void)argp;
    return 0;
}
static SceUID sceKernelCreateThread(const char *name,
    int (*entry)(SceSize, void *), int priority, SceSize stack, int attr,
    int affinity, const void *option)
{
    (void)name; (void)priority; (void)attr; (void)affinity; (void)option;
    assert(entry == client_thread && stack == THREAD_STACK_SIZE);
    assert(ready < 0);
    if (no_memory > 0)
    {
        no_memory--;
        return -1;
    }
    ready = 100 + created++;
    return ready;
}
static int sceKernelStartThread(SceUID thread, SceSize size, void *argument)
{
    assert(thread == ready && size == sizeof(void *) && argument);
    if (start_fails)
        return -1;
    ready = -1;
    started++;
    return 0;
}
static int sceKernelDeleteThread(SceUID thread)
{
    assert(thread == ready);
    ready = -1;
    deleted++;
    return 0;
}
static int sceKernelExitDeleteThread(int result) { return result; }
static int sceKernelDelayThread(unsigned int duration)
{
    (void)duration;
    if (++delays == stop_on_delay)
        server_stopping = 1;
    return 0;
}

static int sceNetSocket(const char *name, int domain, int type, int protocol)
{
    (void)name; (void)domain; (void)type; (void)protocol;
    return 5;
}
static int sceNetBind(int s, const SceNetSockaddr *address, unsigned int size)
{
    (void)s; (void)address; (void)size;
    return 0;
}
static int sceNetListen(int s, int backlog)
{
    (void)s; (void)backlog;
    return 0;
}
static int sceNetSocketClose(int s)
{
    (void)s;
    closed++;
    return 0;
}
static int sceNetSend(int s, const void *data, unsigned int size, int flags)
{
    (void)s; (void)data; (void)flags;
    return size;
}
static int ftpvita_send_all(int (*send)(int, const void *, unsigned int, int),
    int s, const char *data, unsigned int size, int flags)
{
    return send(s, data, size, flags);
}
static const char *sceNetInetNtop(int family, const void *from, char *to,
    unsigned int size)
{
    (void)family; (void)from; (void)size;
    to[0] = '\0';
    return to;
}
static void socket_set_timeouts(int s, int send, int receive)
{
    (void)s; (void)send; (void)receive;
}
static int client_list_add_or_evict(ftpvita_client_info_t *client)
{
    (void)client;
    return !list_full;
}
static int client_list_delete(ftpvita_client_info_t *client)
{
    (void)client;
    return 1;
}
static int sceNetAccept(int s, SceNetSockaddr *address, unsigned int *size)
{
    (void)s; (void)address; (void)size;
    assert(ready >= 0); /* never wait for a client without its thread */
    list_full = malloc_fails = start_fails = 0;
    return on_accept(++accepts);
}
"""


def between(source, start, end):
    return source[source.index(start):source.index(end)]


class FtpServerTests(unittest.TestCase):
    def run_scenario(self, on_accept, main):
        header = (VENDOR / "ftpvita.h").read_text(encoding="utf-8")
        source = (VENDOR / "ftpvita.c").read_text(encoding="utf-8")
        server = re.search(r"^static int server_thread\(.*?^\}", source,
                           re.M | re.S).group(0)
        code = "\n".join((
            HARNESS,
            between(header, "#define FTPVITA_EOL", "typedef void (*cmd_"),
            "static int on_accept(int call);",
            FAKES,
            "static int on_accept(int call)\n{\n" + on_accept + "\n}",
            server,
            "int main(void)\n{\n" + main + "\nreturn 0;\n}\n"))
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "server.c"
            program = pathlib.Path(directory) / "server"
            path.write_text(code, encoding="utf-8")
            subprocess.run([os.environ.get("CC", "cc"), "-std=gnu99", "-Wall",
                            str(path), "-o", str(program)], check=True)
            result = subprocess.run([str(program)], capture_output=True,
                                    text=True, timeout=30)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_next_client_always_has_its_thread(self):
        self.run_scenario("""
            switch (call) {
            case 1: /* there was no memory for the thread at first */
                assert(delays == 3 && created == 1);
                return 10;
            case 2: /* the first client took it: there is another one */
                assert(started == 1 && created == 2);
                malloc_fails = 1;
                return 11;
            case 3: /* refused clients leave it for the next one */
                assert(closed == 1 && created == 2 && deleted == 0);
                list_full = 1;
                return 12;
            case 4:
                assert(closed == 2 && created == 2 && deleted == 0);
                return -1;
            case 5: /* so do failures to accept */
                assert(created == 2 && deleted == 0);
                start_fails = 1;
                return 13;
            case 6:
                assert(closed == 3 && created == 3 && deleted == 1);
                no_memory = 2;
                return 14;
            case 7:
                assert(started == 2 && created == 4 && no_memory == 0);
                server_stopping = 1;
                return -1;
            }
            assert(0);
            return -1;""", """
            no_memory = 3;
            server_thread(0, NULL);
            assert(accepts == 7 && server_start_state == 1);
            assert(ready < 0 && created == started + deleted);""")

    def test_stop_while_there_is_no_memory(self):
        self.run_scenario("assert(0); return -1;", """
            no_memory = 1000;
            stop_on_delay = 5;
            server_thread(0, NULL);
            assert(delays == 5 && accepts == 0 && created == 0);""")


if __name__ == "__main__":
    unittest.main()
