"""Runs the whole FTP server on this computer, with clients that go silent."""
import ftplib
import os
import pathlib
import socket
import subprocess
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor" / "libftpvita"
SOURCES = ("ftpvita.c", "ftpvita_io.c", "ftpvita_path.c",
           "ftpvita_protocol.c", "transfer_pool.c")
MAX_CLIENTS = 8

HEADERS = ("types.h", "kernel/threadmgr.h", "kernel/sysmem.h", "io/fcntl.h",
           "io/dirent.h", "io/stat.h", "net/net.h", "net/netctl.h", "rtc.h")

FAKE_HEADER = r"""
#pragma once
#include <arpa/inet.h>
#include <limits.h>
#include <netinet/in.h>
#include <stddef.h>
#include <stdint.h>
#include <sys/socket.h>
#include <sys/types.h>

typedef int SceUID;
typedef unsigned int SceSize;
typedef struct sockaddr SceNetSockaddr;
typedef struct sockaddr_in SceNetSockaddrIn;
typedef struct in_addr SceNetInAddr;
typedef struct { int l_onoff, l_linger; } SceNetLinger;
typedef struct { void *memory; int size, flags; } SceNetInitParam;
typedef struct { char ip_address[16]; } SceNetCtlInfo;
typedef struct { int year, month, day, hour, minute, second; } SceDateTime;
typedef struct { int st_mode; long long st_size; SceDateTime st_mtime; } SceIoStat;
typedef struct { SceIoStat d_stat; char d_name[256]; } SceIoDirent;

enum {
    SCE_NET_AF_INET = AF_INET, SCE_NET_SOCK_STREAM = SOCK_STREAM,
    SCE_NET_INADDR_ANY = 0, SCE_NET_SOL_SOCKET = 0xFFFF,
    SCE_NET_SO_LINGER = 0x80, SCE_NET_SO_SNDTIMEO = 0x1005,
    SCE_NET_SO_RCVTIMEO = 0x1006, SCE_NET_SO_NBIO = 0x1100,
    SCE_NET_SOCKET_ABORT_FLAG_RCV_PRESERVATION = 1,
    SCE_NET_SOCKET_ABORT_FLAG_SND_PRESERVATION = 2,
    SCE_NETCTL_INFO_GET_IP_ADDRESS = 15,
    SCE_KERNEL_MEMBLOCK_TYPE_USER_RW = 0, SCE_SEEK_SET = 0,
    SCE_O_RDONLY = 1, SCE_O_RDWR = 3, SCE_O_APPEND = 0x100,
    SCE_O_CREAT = 0x200, SCE_O_TRUNC = 0x400, SCE_S_IFDIR = 0x1000
};
#define SCE_S_ISDIR(mode) ((mode) == SCE_S_IFDIR)
#define SCE_NET_ERROR_EINTR 0x80410104
#define SCE_NET_ERROR_EIO 0x80410105
#define SCE_NET_ERROR_EAGAIN 0x80410123
#define SCE_NET_ERROR_ENOTCONN 0x80410139
#define SCE_NET_ERROR_ETIMEDOUT 0x8041013C
#define SCE_NET_ERROR_ENOTINIT 0x804101C8
#define sceNetHtonl(x) htonl(x)
#define sceNetHtons(x) htons(x)
#define sceNetInetNtop inet_ntop
#define sceNetInetPton inet_pton

int sceNetSocket(const char *, int, int, int);
int sceNetBind(int, const SceNetSockaddr *, unsigned int);
int sceNetListen(int, int);
int sceNetAccept(int, SceNetSockaddr *, unsigned int *);
int sceNetConnect(int, const SceNetSockaddr *, unsigned int);
int sceNetGetsockname(int, SceNetSockaddr *, unsigned int *);
int sceNetRecv(int, void *, unsigned int, int);
int sceNetSend(int, const void *, unsigned int, int);
int sceNetSetsockopt(int, int, int, const void *, unsigned int);
int sceNetSocketAbort(int, int);
int sceNetSocketClose(int);
int sceNetShowNetstat(void);
int sceNetInit(SceNetInitParam *);
int sceNetTerm(void);
int sceNetCtlInit(void);
void sceNetCtlTerm(void);
int sceNetCtlInetGetInfo(int, SceNetCtlInfo *);
SceUID sceKernelCreateThread(const char *, int (*)(SceSize, void *), int,
    SceSize, int, int, const void *);
int sceKernelStartThread(SceUID, SceSize, void *);
int sceKernelDeleteThread(SceUID);
int sceKernelExitDeleteThread(int);
int sceKernelWaitThreadEnd(SceUID, int *, unsigned int *);
int sceKernelDelayThread(unsigned int);
long long sceKernelGetSystemTimeWide(void);
SceUID sceKernelCreateMutex(const char *, int, int, const void *);
int sceKernelDeleteMutex(SceUID);
int sceKernelLockMutex(SceUID, int, unsigned int *);
int sceKernelUnlockMutex(SceUID, int);
SceUID sceKernelAllocMemBlock(const char *, int, SceSize, void *);
int sceKernelGetMemBlockBase(SceUID, void **);
int sceKernelFreeMemBlock(SceUID);
SceUID sceIoOpen(const char *, int, int);
int sceIoClose(SceUID);
int sceIoRead(SceUID, void *, SceSize);
int sceIoWrite(SceUID, const void *, SceSize);
long sceIoLseek32(SceUID, long, int);
int sceIoRemove(const char *);
int sceIoRename(const char *, const char *);
int sceIoMkdir(const char *, int);
int sceIoRmdir(const char *);
int sceIoGetstat(const char *, SceIoStat *);
SceUID sceIoDopen(const char *);
int sceIoDread(SceUID, SceIoDirent *);
int sceIoDclose(SceUID);
int sceRtcGetCurrentClockLocalTime(SceDateTime *);
"""

HOST = r"""
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>
#include <unistd.h>
#include "ftpvita.h"

static int net(ssize_t result)
{
    if (result >= 0)
        return (int)result;
    return (int)(errno == EAGAIN || errno == EWOULDBLOCK ?
        SCE_NET_ERROR_EAGAIN : SCE_NET_ERROR_EIO);
}
int sceNetSocket(const char *name, int domain, int type, int protocol)
{
    int one = 1, s = socket(domain, type, protocol);
    (void)name;
    setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
    return net(s);
}
int sceNetBind(int s, const SceNetSockaddr *a, unsigned int n) { return net(bind(s, a, n)); }
int sceNetListen(int s, int n) { return net(listen(s, n)); }
/* A Vita accept is not known to stop after SO_RCVTIMEO: here it does not. */
int sceNetAccept(int s, SceNetSockaddr *a, unsigned int *n)
{
    struct timeval none = {0, 0};
    setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &none, sizeof(none));
    return net(accept(s, a, n));
}
int sceNetConnect(int s, const SceNetSockaddr *a, unsigned int n) { return net(connect(s, a, n)); }
int sceNetGetsockname(int s, SceNetSockaddr *a, unsigned int *n) { return net(getsockname(s, a, n)); }
int sceNetRecv(int s, void *b, unsigned int n, int f) { return net(recv(s, b, n, f)); }
int sceNetSend(int s, const void *b, unsigned int n, int f) { return net(send(s, b, n, f)); }
int sceNetSetsockopt(int s, int level, int option, const void *value, unsigned int size)
{
    int number = *(const int *)value;
    struct timeval time = {number / 1000000, number % 1000000};
    (void)level; (void)size;
    if (option == SCE_NET_SO_SNDTIMEO)
        return net(setsockopt(s, SOL_SOCKET, SO_SNDTIMEO, &time, sizeof(time)));
    if (option == SCE_NET_SO_RCVTIMEO)
        return net(setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &time, sizeof(time)));
    if (option == SCE_NET_SO_NBIO)
        return net(fcntl(s, F_SETFL, number ? O_NONBLOCK : 0));
    return 0;
}
int sceNetSocketAbort(int s, int flags) { (void)flags; return net(shutdown(s, SHUT_RD)); }
int sceNetSocketClose(int s) { return net(close(s)); }
int sceNetShowNetstat(void) { return 0; }
int sceNetInit(SceNetInitParam *p) { (void)p; return 0; }
int sceNetTerm(void) { return 0; }
int sceNetCtlInit(void) { return 0; }
void sceNetCtlTerm(void) { }
int sceNetCtlInetGetInfo(int code, SceNetCtlInfo *info)
{
    (void)code;
    strcpy(info->ip_address, "127.0.0.1");
    return 0;
}

static struct thread {
    int (*entry)(SceSize, void *);
    void *argument;
    SceSize size;
} threads[256];
static int thread_count;
SceUID sceKernelCreateThread(const char *name, int (*entry)(SceSize, void *),
    int priority, SceSize stack, int attr, int affinity, const void *option)
{
    (void)name; (void)priority; (void)stack; (void)attr; (void)affinity; (void)option;
    if (thread_count == 256)
        abort();
    threads[thread_count].entry = entry;
    return thread_count++;
}
static void *run_thread(void *argument)
{
    struct thread *thread = argument;
    thread->entry(thread->size, thread->argument);
    return NULL;
}
int sceKernelStartThread(SceUID id, SceSize size, void *argument)
{
    pthread_t thread;
    threads[id].size = size;
    threads[id].argument = malloc(size + 1);
    if (size)
        memcpy(threads[id].argument, argument, size);
    return -pthread_create(&thread, NULL, run_thread, &threads[id]);
}
int sceKernelDeleteThread(SceUID id) { (void)id; return 0; }
int sceKernelExitDeleteThread(int result) { return result; }
int sceKernelWaitThreadEnd(SceUID id, int *s, unsigned int *t) { (void)id; (void)s; (void)t; return 0; }
int sceKernelDelayThread(unsigned int us) { return usleep(us); }
long long sceKernelGetSystemTimeWide(void)
{
    struct timeval now;
    gettimeofday(&now, NULL);
    return now.tv_sec * 1000000LL + now.tv_usec;
}

static pthread_mutex_t mutexes[4] = {PTHREAD_MUTEX_INITIALIZER,
    PTHREAD_MUTEX_INITIALIZER, PTHREAD_MUTEX_INITIALIZER, PTHREAD_MUTEX_INITIALIZER};
static int mutex_count;
SceUID sceKernelCreateMutex(const char *n, int a, int c, const void *o)
{ (void)n; (void)a; (void)c; (void)o; return mutex_count++; }
int sceKernelDeleteMutex(SceUID id) { (void)id; return 0; }
int sceKernelLockMutex(SceUID id, int c, unsigned int *t)
{ (void)c; (void)t; return -pthread_mutex_lock(&mutexes[id]); }
int sceKernelUnlockMutex(SceUID id, int c) { (void)c; return -pthread_mutex_unlock(&mutexes[id]); }
SceUID sceKernelAllocMemBlock(const char *n, int t, SceSize s, void *o)
{ (void)n; (void)t; (void)s; (void)o; return -1; }
int sceKernelGetMemBlockBase(SceUID id, void **base) { (void)id; (void)base; return -1; }
int sceKernelFreeMemBlock(SceUID id) { (void)id; return 0; }

SceUID sceIoOpen(const char *p, int f, int m) { (void)p; (void)f; (void)m; return -1; }
int sceIoClose(SceUID id) { (void)id; return 0; }
int sceIoRead(SceUID id, void *b, SceSize n) { (void)id; (void)b; (void)n; return -1; }
int sceIoWrite(SceUID id, const void *b, SceSize n) { (void)id; (void)b; (void)n; return -1; }
long sceIoLseek32(SceUID id, long o, int w) { (void)id; (void)o; (void)w; return -1; }
int sceIoRemove(const char *p) { (void)p; return -1; }
int sceIoRename(const char *a, const char *b) { (void)a; (void)b; return -1; }
int sceIoMkdir(const char *p, int m) { (void)p; (void)m; return -1; }
int sceIoRmdir(const char *p) { (void)p; return -1; }
int sceIoGetstat(const char *p, SceIoStat *stat)
{
    (void)p;
    memset(stat, 0, sizeof(*stat));
    stat->st_mode = SCE_S_IFDIR;
    return 0;
}
SceUID sceIoDopen(const char *p) { (void)p; return -1; }
int sceIoDread(SceUID id, SceIoDirent *e) { (void)id; (void)e; return 0; }
int sceIoDclose(SceUID id) { (void)id; return 0; }
int sceRtcGetCurrentClockLocalTime(SceDateTime *t) { memset(t, 0, sizeof(*t)); return 0; }

int main(void)
{
    char ip[16];
    unsigned short port;
    signal(SIGPIPE, SIG_IGN);
    ftpvita_set_file_buf_size(64 * 1024);
    if (ftpvita_init_existing_network(ip, &port) < 0)
        return 1;
    ftpvita_add_device("ux0:");
    puts("ready");
    fflush(stdout);
    getchar(); /* until the test closes it */
    return 0;
}
"""


class FtpClientTests(unittest.TestCase):
    def start(self, **settings):
        """Starts a server; the settings replace its constants."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = pathlib.Path(directory.name)
        (root / "fake.h").write_text(FAKE_HEADER, encoding="utf-8")
        for name in HEADERS:
            header = root / "psp2" / name
            header.parent.mkdir(parents=True, exist_ok=True)
            header.write_text('#include "fake.h"\n', encoding="utf-8")
        (root / "sys").mkdir()
        (root / "sys" / "syslimits.h").write_text(
            "#ifndef PATH_MAX\n#define PATH_MAX 1024\n#endif\n",
            encoding="utf-8")
        (root / "host.c").write_text(HOST, encoding="utf-8")
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        settings = {"FTP_PORT": self.port, "FTPVITA_ENABLE_LOGGING": 0,
                    **settings}
        subprocess.run([os.environ.get("CC", "cc"), "-std=gnu99", "-w", "-g",
                        "-fsanitize=address,undefined", "-pthread",
                        *(f"-D{key}={value}" for key, value in settings.items()),
                        "-I", str(root), "-I", str(VENDOR),
                        str(root / "host.c"),
                        *(str(VENDOR / name) for name in SOURCES),
                        "-o", str(root / "server")], check=True)
        server = subprocess.Popen([str(root / "server")], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, text=True)
        self.addCleanup(self.stop, server)
        self.assertEqual("ready\n", server.stdout.readline())

    def stop(self, server):
        server.communicate("\n", timeout=10)
        self.assertEqual(0, server.returncode)

    def connect(self):
        """A client that got the greeting."""
        client = ftplib.FTP(timeout=5)
        self.addCleanup(client.close)
        client.connect("127.0.0.1", self.port)
        return client

    def assert_gone(self, client):
        with self.assertRaises((EOFError, OSError, ftplib.error_temp)):
            client.voidcmd("NOOP")

    def test_silent_clients_make_room_for_a_new_one(self):
        self.start(CLIENT_EVICT_SECONDS=1)
        silent = [self.connect() for _ in range(MAX_CLIENTS)]
        time.sleep(2.5)
        for client in silent[1:]:
            client.voidcmd("NOOP")
        time.sleep(2.5)
        silent[2].voidcmd("NOOP")
        # The one that has been silent for the longest goes, and only that one.
        self.connect().voidcmd("NOOP")
        for client in silent[1:]:
            client.voidcmd("NOOP")
        self.assert_gone(silent[0])

    def test_a_client_that_was_just_active_is_not_replaced(self):
        self.start(CLIENT_EVICT_SECONDS=60)
        clients = [self.connect() for _ in range(MAX_CLIENTS)]
        with self.assertRaisesRegex(ftplib.error_temp, "421 Too many"):
            self.connect()
        for client in clients:
            client.voidcmd("NOOP")
        clients[0].quit()
        time.sleep(0.2)
        self.connect().voidcmd("NOOP")

    def test_idle_client_is_disconnected(self):
        self.start(CONTROL_SOCKET_IDLE_TIMEOUT_US=1500000)
        client = self.connect()
        for _ in range(3):
            time.sleep(0.8)
            client.voidcmd("NOOP")
        time.sleep(2)
        self.assert_gone(client)

    def test_passive_connection_that_never_comes(self):
        self.start(DATA_SOCKET_TIMEOUT_US=1000000)
        client = self.connect()
        client.sendcmd("EPSV")
        started = time.monotonic()
        client.putcmd("LIST")
        self.assertTrue(client.getresp().startswith("150"))
        with self.assertRaisesRegex(ftplib.error_temp, "^425"):
            client.getresp()
        self.assertGreater(time.monotonic() - started, 0.8)
        lines = []
        client.retrlines("LIST", lines.append)
        self.assertEqual(1, len(lines))

    def test_passive_connection_that_comes_late(self):
        self.start(DATA_SOCKET_TIMEOUT_US=3000000)
        client = self.connect()
        host, port = ftplib.parse229(client.sendcmd("EPSV"),
                                     client.sock.getpeername())
        client.putcmd("LIST")
        self.assertTrue(client.getresp().startswith("150"))
        time.sleep(0.5)
        with socket.create_connection((host, port), 5) as data:
            self.assertIn(b"ux0:", data.recv(1000))
        self.assertTrue(client.getresp().startswith("226"))


if __name__ == "__main__":
    unittest.main()
