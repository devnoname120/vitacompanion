/*
 * USB protocol. See docs/usb.md. Every request is one 512-byte block, every
 * reply starts with a 32-byte block carrying the sequence number of the
 * request. All host data is padded to 512 bytes, and all console data ends
 * with a short packet, so that neither side ever waits for more.
 *
 * Console data is acknowledged piece by piece, with at most two pieces in
 * flight: the Windows serial driver silently drops whatever does not fit in
 * its buffer, of which only 12 KiB are usable.
 */
#include <vitacompanion_kernel.h>

#include <psp2/io/dirent.h>
#include <psp2/io/fcntl.h>
#include <psp2/io/stat.h>
#include <psp2/kernel/threadmgr.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <taihen.h>

#include "cmd.h"
#include "command_limits.h"
#include "config.h"
#include "usb.h"

#define BLOCK_SIZE 512
#define CHUNK_SIZE VITACOMPANION_USB_MAX_TRANSFER
#define REPLY_SIZE 32
#define PIECE_SIZE (10 * BLOCK_SIZE)
#define PIECES_IN_FLIGHT 2
#define GET_CHUNK_SIZE (12 * PIECE_SIZE)
#define DATA_TIMEOUT_US (5 * 1000 * 1000)
#define WRITE_TIMEOUT_US (15 * 1000 * 1000)
#define CONFIG_KEY "usb"
/* Up to version 1.13, this file existed if the connection starts at boot. */
#define OLD_AUTO_FILE "ur0:tai/vitacompanion_usb.txt"
#define VIDEO_PLUGIN "ur0:tai/vitastream.skprx"
#define AUTO_DELAY_MS 15000

#define REQUEST_MAGIC 0x31554356 /* VCU1 */
#define ACK_MAGIC 0x31414356     /* VCA1 */
#define REPLY_MAGIC 0x31524356   /* VCR1 */

enum
{
    OP_PING,
    OP_COMMAND,
    OP_GET,
    OP_PUT,
    OP_LIST,
    OP_STAT,
    OP_MKDIR,
    OP_DELETE,
    OP_RENAME
};

typedef struct
{
    uint32_t magic;
    uint32_t sequence;
    uint32_t op;
    uint32_t reserved;
    uint64_t size;
    uint64_t offset;
    char text[BLOCK_SIZE - 32]; /* NUL-terminated; rename holds two strings */
} usb_request;

typedef struct
{
    uint32_t magic;
    uint32_t sequence;
    int32_t result;
    uint32_t reserved;
    uint64_t size;
    uint64_t reserved2;
} usb_reply;

typedef char request_size_check[sizeof(usb_request) == BLOCK_SIZE ? 1 : -1];
typedef char reply_size_check[sizeof(usb_reply) == REPLY_SIZE ? 1 : -1];
typedef char response_size_check[CHUNK_SIZE >= CMD_RES_MAX ? 1 : -1];

extern volatile int run;

static SceUID usb_thid = -1;
static unsigned char *chunk;
static int pieces_in_flight;
static volatile int video_requested;

static int send_all(const void *data, unsigned int size)
{
    const unsigned char *bytes = data;

    while (size > 0)
    {
        unsigned int part = size < VITACOMPANION_USB_MAX_SEND ? size :
            VITACOMPANION_USB_MAX_SEND;
        int result = vitaCompanionKernelUsbWrite(bytes, part,
            WRITE_TIMEOUT_US);

        if (result < 0)
            return result;
        bytes += part;
        size -= part;
    }
    return 0;
}

static int send_reply(const usb_request *request, int result, uint64_t size)
{
    usb_reply reply = {0};

    reply.magic = REPLY_MAGIC;
    reply.sequence = request->sequence;
    reply.result = result;
    reply.size = size;
    pieces_in_flight = 0;
    return send_all(&reply, sizeof(reply));
}

/* The host may cut what it sends into packets of any size (macOS does). */
static int receive_data(void *data, unsigned int size,
    unsigned int timeout_us)
{
    unsigned char *bytes = data;
    unsigned int used = 0;

    while (used < size)
    {
        int result = vitaCompanionKernelUsbRead(bytes + used, size - used,
            timeout_us);

        if (result < 0)
            return result;
        used += result;
    }
    return 0;
}

static int wait_acknowledgement(void)
{
    static uint32_t block[BLOCK_SIZE / sizeof(uint32_t)];
    int result = receive_data(block, BLOCK_SIZE, DATA_TIMEOUT_US);

    if (result < 0)
        return result;
    if (block[0] != ACK_MAGIC)
        return -1;
    pieces_in_flight--;
    return 0;
}

/*
 * The host may keep what it received to itself until a short packet comes
 * (macOS does), and it only acknowledges what it saw: always end with one.
 */
static int send_piece(const unsigned char *data, unsigned int size)
{
    unsigned int last = size % BLOCK_SIZE == 0 ? 1 : 0;
    int result = send_all(data, size - last);

    if (result >= 0 && last)
        result = send_all(data + size - last, last);
    return result;
}

static int send_stream(const unsigned char *data, unsigned int size)
{
    int result = 0;

    while (result >= 0 && size > 0)
    {
        unsigned int part = size < PIECE_SIZE ? size : PIECE_SIZE;

        if (pieces_in_flight == PIECES_IN_FLIGHT)
            result = wait_acknowledgement();
        if (result >= 0)
            result = send_piece(data, part);
        pieces_in_flight++;
        data += part;
        size -= part;
    }
    return result;
}

/* Ends a data stream, with a short packet if the last one was full. */
static int send_end(uint64_t size)
{
    const char pad = 0;
    int result = 0;

    if (size != 0 && size % BLOCK_SIZE == 0)
        result = send_all(&pad, 1);
    while (result >= 0 && pieces_in_flight > 0)
        result = wait_acknowledgement();
    return result;
}

static int send_data_reply(const usb_request *request, const void *data,
    unsigned int size)
{
    int result = send_reply(request, 0, size);

    if (result >= 0 && size > 0)
        result = send_stream(data, size);
    if (result >= 0)
        result = send_end(size);
    return result;
}

static void do_command(const usb_request *request)
{
    char command[sizeof(request->text) + 1];
    /* cmd_handle writes up to CMD_RES_MAX bytes. */
    char *response = (char *)chunk;

    memcpy(command, request->text, sizeof(request->text));
    command[sizeof(request->text)] = '\0';
    response[0] = '\0';
    cmd_handle(command, strlen(command), response);
    send_data_reply(request, response, strlen(response));
}

static void do_get(const usb_request *request)
{
    SceIoStat stat;
    uint64_t left;
    uint64_t size;
    int result;
    SceUID fd;

    result = sceIoGetstat(request->text, &stat);
    if (result < 0)
    {
        send_reply(request, result, 0);
        return;
    }
    fd = sceIoOpen(request->text, SCE_O_RDONLY, 0);
    if (fd < 0)
    {
        send_reply(request, fd, 0);
        return;
    }
    size = (uint64_t)stat.st_size > request->offset ?
        (uint64_t)stat.st_size - request->offset : 0;
    if (request->size != 0 && size > request->size)
        size = request->size;
    if (request->offset != 0)
        sceIoLseek(fd, request->offset, SCE_SEEK_SET);

    result = send_reply(request, 0, size);
    for (left = size; result >= 0 && left > 0;)
    {
        int wanted = left < GET_CHUNK_SIZE ? (int)left : GET_CHUNK_SIZE;
        int got = sceIoRead(fd, chunk, wanted);

        /* The size was already announced: pad if the file shrank. */
        if (got < 0)
            got = 0;
        if (got < wanted)
            memset(chunk + got, 0, wanted - got);
        result = send_stream(chunk, wanted);
        left -= wanted;
    }
    if (result >= 0)
        send_end(size);
    sceIoClose(fd);
}

static void do_put(const usb_request *request)
{
    char temporary[sizeof(request->text) + 8];
    uint64_t left;
    int result;
    SceUID fd;

    snprintf(temporary, sizeof(temporary), "%s.part", request->text);
    fd = sceIoOpen(temporary, SCE_O_WRONLY | SCE_O_CREAT | SCE_O_TRUNC, 0777);
    if (fd < 0)
    {
        send_reply(request, fd, 0);
        return;
    }
    /* The host sends nothing until it gets this. */
    result = send_reply(request, 0, 0);
    for (left = request->size; result >= 0 && left > 0;)
    {
        unsigned int part = left < CHUNK_SIZE ? (unsigned int)left :
            CHUNK_SIZE;
        unsigned int padded = (part + BLOCK_SIZE - 1) & ~(BLOCK_SIZE - 1);
        unsigned int written = 0;

        result = receive_data(chunk, padded, DATA_TIMEOUT_US);
        while (result >= 0 && written < part)
        {
            int count = sceIoWrite(fd, chunk + written, part - written);

            if (count <= 0)
                result = count < 0 ? count : -1;
            else
                written += count;
        }
        left -= part;
    }
    sceIoClose(fd);

    if (result >= 0)
    {
        sceIoRemove(request->text);
        result = sceIoRename(temporary, request->text);
    }
    else
        sceIoRemove(temporary);
    send_reply(request, result < 0 ? result : 0, 0);
}

static void do_list(const usb_request *request)
{
    unsigned int capacity = 16 * 1024;
    unsigned int used = 0;
    char *list;
    int result = 0;
    SceUID dir = sceIoDopen(request->text);

    if (dir < 0)
    {
        send_reply(request, dir, 0);
        return;
    }
    list = malloc(capacity);
    while (list)
    {
        SceIoDirent entry;
        char line[320];
        int length;

        memset(&entry, 0, sizeof(entry));
        result = sceIoDread(dir, &entry);
        if (result <= 0)
            break;
        length = snprintf(line, sizeof(line), "%c\t%lld\t%s\n",
            SCE_S_ISDIR(entry.d_stat.st_mode) ? 'd' : 'f',
            (long long)entry.d_stat.st_size, entry.d_name);
        if (length < 0 || length >= (int)sizeof(line))
            continue;
        if (used + length > capacity)
        {
            char *bigger = realloc(list, capacity * 2);

            if (!bigger)
            {
                result = -1;
                break;
            }
            list = bigger;
            capacity *= 2;
        }
        memcpy(list + used, line, length);
        used += length;
    }
    sceIoDclose(dir);
    if (!list || result < 0)
        send_reply(request, result < 0 ? result : -1, 0);
    else
        send_data_reply(request, list, used);
    free(list);
}

static void handle_request(usb_request *request)
{
    SceIoStat stat;
    size_t first;
    int result;

    request->text[sizeof(request->text) - 1] = '\0';
    switch (request->op)
    {
    case OP_PING:
        send_reply(request, 0, 0);
        break;
    case OP_COMMAND:
        do_command(request);
        break;
    case OP_GET:
        do_get(request);
        break;
    case OP_PUT:
        do_put(request);
        break;
    case OP_LIST:
        do_list(request);
        break;
    case OP_STAT:
        result = sceIoGetstat(request->text, &stat);
        if (result >= 0)
            result = SCE_S_ISDIR(stat.st_mode) ? 1 : 0;
        send_reply(request, result, result == 0 ? stat.st_size : 0);
        break;
    case OP_MKDIR:
        send_reply(request, sceIoMkdir(request->text, 0777), 0);
        break;
    case OP_DELETE:
        result = sceIoGetstat(request->text, &stat);
        if (result >= 0)
            result = SCE_S_ISDIR(stat.st_mode) ?
                sceIoRmdir(request->text) : sceIoRemove(request->text);
        send_reply(request, result, 0);
        break;
    case OP_RENAME:
        first = strlen(request->text) + 1;
        if (first >= sizeof(request->text))
            send_reply(request, -1, 0);
        else
            send_reply(request, sceIoRename(request->text,
                request->text + first), 0);
        break;
    default:
        send_reply(request, -1, 0);
        break;
    }
}

static int automatic = -1; /* not read yet */

int usb_is_automatic(void)
{
    char value[16];
    SceIoStat stat;

    if (automatic < 0)
        automatic = config_get(CONFIG_KEY, value, sizeof(value)) >= 0 ?
            !strcmp(value, "auto") : sceIoGetstat(OLD_AUTO_FILE, &stat) >= 0;
    return automatic;
}

/*
 * vitastream takes over the USB port for its video and audio, and shares it
 * with this plugin. It stays loaded until the next reboot.
 */
static void start_video(void)
{
    static int loaded; /* (once per boot: loading it again over the running one is not safe) */

    sceKernelDelayThread(500 * 1000); /* let the reply go out */
    vitaCompanionKernelUsbStop();
    if (!loaded && taiLoadStartKernelModule(VIDEO_PLUGIN, 0, NULL, 0) >= 0)
        loaded = 1;
    sceKernelDelayThread(1000 * 1000);
    vitaCompanionKernelUsbStart();
}

static int usb_thread(unsigned int args, void *argp)
{
    static usb_request request;

    (void)args;
    (void)argp;

    if (usb_is_automatic())
    {
        int waited;

        /* Let the shell finish its own USB setup first. */
        for (waited = 0; run && waited < AUTO_DELAY_MS; waited += 500)
            sceKernelDelayThread(500 * 1000);
        if (run)
            vitaCompanionKernelUsbStart();
    }

    while (run)
    {
        int result;

        if (video_requested)
        {
            video_requested = 0;
            start_video();
        }
        if (vitaCompanionKernelUsbState() !=
            (VITACOMPANION_USB_ACTIVE | VITACOMPANION_USB_CONNECTED))
        {
            sceKernelDelayThread(250 * 1000);
            continue;
        }
        /* An incomplete request is dropped after a second of silence. */
        result = receive_data(&request, BLOCK_SIZE, 1000 * 1000);
        if (result >= 0 && request.magic == REQUEST_MAGIC)
        {
            if (!chunk)
                chunk = malloc(CHUNK_SIZE);
            if (chunk)
                handle_request(&request);
            else
                send_reply(&request, -1, 0);
        }
        else if (result < 0 && result != VITACOMPANION_USB_ERROR_TIMEOUT)
            sceKernelDelayThread(100 * 1000);
    }
    return 0;
}

int usb_start(void)
{
    char value[16];
    int result;

    /* Not needed anymore: config_start has added it to the settings. */
    if (config_get(CONFIG_KEY, value, sizeof(value)) >= 0)
        sceIoRemove(OLD_AUTO_FILE);

    usb_thid = sceKernelCreateThread("vitacompanion_usb_thread", usb_thread,
        0x40, 0x10000, 0, 0, NULL);
    if (usb_thid < 0)
        return usb_thid;
    result = sceKernelStartThread(usb_thid, 0, NULL);
    if (result < 0)
    {
        sceKernelDeleteThread(usb_thid);
        usb_thid = -1;
    }
    return result;
}

void usb_end(void)
{
    if (usb_thid < 0)
        return;
    vitaCompanionKernelUsbStop();
    sceKernelWaitThreadEnd(usb_thid, NULL, NULL);
    sceKernelDeleteThread(usb_thid);
    usb_thid = -1;
    free(chunk);
    chunk = NULL;
}

void cmd_usb(char **arg_list, size_t arg_count, char *res_msg)
{
    const char *action = arg_list[1];
    int result = 0;

    (void)arg_count;
    if (!strcmp(action, "on"))
        result = vitaCompanionKernelUsbStart();
    else if (!strcmp(action, "off"))
        result = vitaCompanionKernelUsbStop();
    else if (!strcmp(action, "auto") || !strcmp(action, "manual"))
    {
        result = config_set(CONFIG_KEY, action);
        if (result >= 0)
        {
            automatic = !strcmp(action, "auto");
            sceIoRemove(OLD_AUTO_FILE);
        }
    }
    else if (!strcmp(action, "video"))
    {
        SceIoStat stat;

        result = sceIoGetstat(VIDEO_PLUGIN, &stat);
        if (result >= 0)
        {
            video_requested = 1;
            strcpy(res_msg, "Starting video.\n");
            return;
        }
    }
    else if (strcmp(action, "status"))
    {
        strcpy(res_msg,
            "Error: Expected on, off, auto, manual, video or status.\n");
        return;
    }

    if (result < 0)
        snprintf(res_msg, 64, "Error: 0x%08X\n", (unsigned int)result);
    else
    {
        int state = vitaCompanionKernelUsbState();

        snprintf(res_msg, 128, "USB %s, %s, starts %s.\n",
            state & VITACOMPANION_USB_ACTIVE ? "on" : "off",
            state & VITACOMPANION_USB_CONNECTED ?
                "connected" : "not connected",
            usb_is_automatic() ? "at boot" : "manually");
    }
}
