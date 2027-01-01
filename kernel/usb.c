/*
 * USB transport: exposes the console as a CDC ACM serial port, which Windows,
 * macOS and Linux support without extra drivers. This file only moves bytes;
 * the protocol lives in the user module.
 *
 * Nothing is touched at boot: the stock USB (MTP) driver is only replaced when
 * vitaCompanionKernelUsbStart is called.
 */
#include <vitacompanion_kernel.h>

#include "input_wake.h"
#include "usb.h"

#include <psp2kern/kernel/cpu.h>
#include <psp2kern/kernel/sysmem.h>
#include <psp2kern/kernel/sysmem/data_transfers.h>
#include <psp2kern/kernel/threadmgr.h>
#include <psp2kern/udcd.h>
#include <string.h>
#include <taihen.h>

#define DRIVER_NAME "VITACOMPANION"
#define USB_PID 0x1338
#define STOCK_MTP_PID 0x4E4
#define BUFFER_SIZE VITACOMPANION_USB_MAX_TRANSFER
#define PACKET_SIZE 512

#define EP_NOTIFY 1
#define EP_OUT 2
#define EP_IN 3

#define EVENT_RX 1
#define EVENT_TX 2

#define ERROR_NOT_CONNECTED VITACOMPANION_USB_ERROR_NOT_CONNECTED
#define ERROR_TIMEOUT VITACOMPANION_USB_ERROR_TIMEOUT

static SceUdcdEndpoint endpoints[4] = {
    {USB_ENDPOINT_OUT, 0, 0, 0},
    {USB_ENDPOINT_IN, EP_NOTIFY, 0, 0},
    {USB_ENDPOINT_OUT, EP_OUT, 0, 0},
    {USB_ENDPOINT_IN, EP_IN, 0, 0},
};

static SceUdcdInterface interface = {-1, 0, 2};

static SceUdcdStringDescriptor string_product = {
    2 + 2 * 13, USB_DT_STRING,
    {'V', 'i', 't', 'a', 'C', 'o', 'm', 'p', 'a', 'n', 'i', 'o', 'n'}};
static SceUdcdStringDescriptor string_serial = {
    2 + 2 * 8, USB_DT_STRING, {'V', 'C', 'O', 'M', 'P', 'U', 'S', 'B'}};

/* CDC functional descriptors: header, call management, ACM, union. */
static unsigned char cdc_descriptors[] = {
    5, 0x24, 0x00, 0x10, 0x01,
    5, 0x24, 0x01, 0x00, 1,
    4, 0x24, 0x02, 0x02,
    5, 0x24, 0x06, 0, 1,
};

#define CONFIG_LENGTH (USB_DT_CONFIG_SIZE + 2 * USB_DT_INTERFACE_SIZE + \
    3 * USB_DT_ENDPOINT_SIZE + sizeof(cdc_descriptors))

#define DEFINE_SPEED(name, bulk_size, interval)                              \
    static SceUdcdDeviceDescriptor device_##name = {                         \
        USB_DT_DEVICE_SIZE, USB_DT_DEVICE, 0x200, 2, 0, 0, 64,               \
        0, 0, 0x100, 0, 2, 3, 1};                                            \
    static SceUdcdEndpointDescriptor endpoint_##name[4] = {                  \
        {USB_DT_ENDPOINT_SIZE, USB_DT_ENDPOINT, USB_ENDPOINT_IN | EP_NOTIFY, \
            USB_ENDPOINT_TYPE_INTERRUPT, 16, interval},                      \
        {USB_DT_ENDPOINT_SIZE, USB_DT_ENDPOINT, USB_ENDPOINT_OUT | EP_OUT,   \
            USB_ENDPOINT_TYPE_BULK, bulk_size, 0},                           \
        {USB_DT_ENDPOINT_SIZE, USB_DT_ENDPOINT, USB_ENDPOINT_IN | EP_IN,     \
            USB_ENDPOINT_TYPE_BULK, bulk_size, 0},                           \
        {0}};                                                                \
    static SceUdcdInterfaceDescriptor interface_##name[3] = {                \
        {USB_DT_INTERFACE_SIZE, USB_DT_INTERFACE, 0, 0, 1, 2, 2, 0, 0,       \
            &endpoint_##name[0], cdc_descriptors, sizeof(cdc_descriptors)},  \
        {USB_DT_INTERFACE_SIZE, USB_DT_INTERFACE, 1, 0, 2, 10, 0, 0, 0,      \
            &endpoint_##name[1], NULL, 0},                                   \
        {0}};                                                                \
    static SceUdcdInterfaceSettings settings_##name[2] = {                   \
        {&interface_##name[0], 0, 1}, {&interface_##name[1], 0, 1}};         \
    static SceUdcdConfigDescriptor config_desc_##name = {                    \
        USB_DT_CONFIG_SIZE, USB_DT_CONFIG, CONFIG_LENGTH, 2, 1, 0, 0x80,     \
        250, settings_##name, NULL, 0};                                      \
    static SceUdcdConfiguration config_##name = {                            \
        &config_desc_##name, settings_##name, interface_##name,              \
        endpoint_##name};

DEFINE_SPEED(high, 512, 9)
DEFINE_SPEED(full, 64, 16)

static SceUID event_flag = -1;
static SceUID usb_mutex = -1;
static SceUID rx_uid = -1;
static SceUID tx_uid = -1;
static unsigned char *rx_buffer;
static unsigned char *tx_buffer;

static int registered;
static int active;
static int last_error;
static volatile int connected;

/* The vitastream plugin, when loaded, owns the USB port and lends its own. */
static int shared;
static int (*shared_connected)(void);
static SceUdcdEndpoint *endpoint_out = &endpoints[EP_OUT];
static SceUdcdEndpoint *endpoint_in = &endpoints[EP_IN];

#define VITASTREAM_GET_ENDPOINTS_NID 0x0F80E8D3
#define VITASTREAM_IS_CONNECTED_NID 0x2E9897F1

int module_get_export_func(SceUID pid, const char *module_name,
    uint32_t library_nid, uint32_t function_nid, uintptr_t *function);

static SceUdcdDeviceRequest rx_request;
static SceUdcdDeviceRequest tx_request;
static SceUdcdDeviceRequest control_request;
/*
 * Queued and not handed out yet. Completion does not clear it: a request that
 * completes between two reads leaves EVENT_RX set for the next one.
 */
static int rx_posted;
static volatile int rx_stale; /* rx_posted belongs to a lost connection */
static unsigned int rx_posted_size;
static unsigned int rx_offset; /* received but not handed out yet */
static unsigned int rx_left;

static unsigned char line_coding[64] __attribute__((aligned(64))) = {
    0x00, 0xC2, 0x01, 0x00, 0, 0, 8};

static int control_transfer(int receive, int size)
{
    memset(&control_request, 0, sizeof(control_request));
    control_request.endpoint = &endpoints[0];
    control_request.data = line_coding;
    control_request.size = size;
    if (receive)
    {
        ksceKernelDcacheCleanInvalidateRange(line_coding,
            sizeof(line_coding));
        return ksceUdcdReqRecv(&control_request);
    }
    ksceKernelDcacheCleanRange(line_coding, sizeof(line_coding));
    return ksceUdcdReqSend(&control_request);
}

static int process_request(int recipient, int arg,
    SceUdcdEP0DeviceRequest *req, void *user_data)
{
    (void)recipient;
    (void)user_data;

    if (arg < 0)
        return -1;

    if ((req->bmRequestType & USB_CTRLTYPE_TYPE_MASK) ==
        USB_CTRLTYPE_TYPE_CLASS)
    {
        switch (req->bRequest)
        {
        case 0x20: /* SET_LINE_CODING */
            return control_transfer(1, req->wLength < 7 ? req->wLength : 7);
        case 0x21: /* GET_LINE_CODING */
            return control_transfer(0, req->wLength < 7 ? req->wLength : 7);
        case 0x22: /* SET_CONTROL_LINE_STATE */
        case 0x23: /* SEND_BREAK */
            return 0;
        default:
            return -1;
        }
    }
    return 0;
}

static int change_setting(int interface_number, int alternate, int bus)
{
    (void)interface_number;
    (void)alternate;
    (void)bus;
    return 0;
}

static int attach(int usb_version, void *user_data)
{
    (void)usb_version;
    (void)user_data;
    ksceUdcdClearFIFO(&endpoints[EP_OUT]);
    ksceUdcdClearFIFO(&endpoints[EP_IN]);
    connected = 1;
    return 0;
}

volatile int usb_input_lost;

static void detach(void *user_data)
{
    (void)user_data;
    connected = 0;
    rx_stale = 1;
    usb_input_lost = 1; /* (a button held when the cable went would stay held) */
    ksceUdcdReqCancelAll(&endpoints[EP_OUT]);
    ksceUdcdReqCancelAll(&endpoints[EP_IN]);
    ksceKernelSetEventFlag(event_flag, EVENT_RX | EVENT_TX);
}

static void configure(int usb_version, int desc_count,
    SceUdcdInterfaceSettings *settings, void *user_data)
{
    (void)usb_version;
    (void)desc_count;
    (void)settings;
    (void)user_data;
}

static int driver_start_stop(int size, void *args, void *user_data)
{
    (void)size;
    (void)args;
    (void)user_data;
    return 0;
}

static SceUdcdDriver driver = {
    .driverName = DRIVER_NAME,
    .numEndpoints = 4,
    .endpoints = endpoints,
    .interface = &interface,
    .descriptor_hi = &device_high,
    .configuration_hi = &config_high,
    .descriptor = &device_full,
    .configuration = &config_full,
    .stringDescriptorProduct = &string_product,
    .stringDescriptorSerial = &string_serial,
    .processRequest = process_request,
    .changeSetting = change_setting,
    .attach = attach,
    .detach = detach,
    .configure = configure,
    .start = driver_start_stop,
    .stop = driver_start_stop,
};

static void rx_complete(SceUdcdDeviceRequest *req)
{
    (void)req;
    ksceKernelSetEventFlag(event_flag, EVENT_RX);
}

static void tx_complete(SceUdcdDeviceRequest *req)
{
    (void)req;
    ksceKernelSetEventFlag(event_flag, EVENT_TX);
}

static int wait_event(unsigned int bit, unsigned int timeout_us)
{
    unsigned int bits;
    SceUInt32 timeout = timeout_us;

    return ksceKernelWaitEventFlag(event_flag, bit,
        SCE_EVENT_WAITOR | SCE_EVENT_WAITCLEAR_PAT, &bits, &timeout);
}

static int alloc_buffer(const char *name, unsigned int size, SceUID *uid,
    unsigned char **buffer)
{
    SceKernelAllocMemBlockKernelOpt opt;
    int result;

    memset(&opt, 0, sizeof(opt));
    opt.size = sizeof(opt);
    opt.attr = SCE_KERNEL_ALLOC_MEMBLOCK_ATTR_PHYCONT |
        SCE_KERNEL_ALLOC_MEMBLOCK_ATTR_HAS_ALIGNMENT;
    opt.alignment = 0x1000;
    /* Uncached, so that no cache maintenance is needed. */
    result = ksceKernelAllocMemBlock(name, 0x10208006, size, &opt);
    if (result < 0)
        return result;
    *uid = result;
    return ksceKernelGetMemBlockBase(*uid, (void **)buffer);
}

static void free_buffers(void)
{
    if (rx_uid >= 0)
        ksceKernelFreeMemBlock(rx_uid);
    if (tx_uid >= 0)
        ksceKernelFreeMemBlock(tx_uid);
    rx_uid = -1;
    tx_uid = -1;
}

/* Two blocks: a contiguous one may take the next power of two. */
static int alloc_buffers(void)
{
    int result;

    if (rx_uid >= 0)
        return 0;

    result = alloc_buffer("vitacompanion_usb_rx", BUFFER_SIZE, &rx_uid,
        &rx_buffer);
    if (result >= 0)
        result = alloc_buffer("vitacompanion_usb_tx",
            VITACOMPANION_USB_MAX_SEND, &tx_uid, &tx_buffer);
    if (result < 0)
        free_buffers();
    return result;
}

static void restore_stock(void)
{
    ksceUdcdDeactivate();
    ksceUdcdStop(DRIVER_NAME, 0, NULL);
    ksceUdcdStop("USBDeviceControllerDriver", 0, NULL);
    ksceUdcdStart("USBDeviceControllerDriver", 0, NULL);
    ksceUdcdStart("USB_MTP_Driver", 0, NULL);
    ksceUdcdActivate(STOCK_MTP_PID);
}

static int start_usb(void)
{
    int result = alloc_buffers();

    if (result < 0)
        return result;

    if (!registered)
    {
        result = ksceUdcdRegister(&driver);
        if (result < 0)
            return result;
        registered = 1;
    }

    rx_posted = 0;
    rx_left = 0;
    connected = 0;
    ksceKernelClearEventFlag(event_flag, 0);

    /* Some of the stock drivers may not be running: errors are expected. */
    ksceUdcdDeactivate();
    ksceUdcdStop("USB_MTP_Driver", 0, NULL);
    ksceUdcdStop("USBPSPCommunicationDriver", 0, NULL);
    ksceUdcdStop("USBSerDriver", 0, NULL);
    ksceUdcdStop("USBDeviceControllerDriver", 0, NULL);

    result = ksceUdcdStart("USBDeviceControllerDriver", 0, NULL);
    if (result < 0 && result != (int)SCE_UDCD_ERROR_ALREADY_DONE)
        goto fail;
    result = ksceUdcdStart(DRIVER_NAME, 0, NULL);
    if (result < 0)
        goto fail;
    result = ksceUdcdActivate(USB_PID);
    if (result < 0)
        goto fail;

    active = 1;
    return 0;

fail:
    restore_stock();
    return result;
}

static void stop_usb(void)
{
    active = 0;
    connected = 0;
    ksceUdcdReqCancelAll(&endpoints[EP_OUT]);
    ksceUdcdReqCancelAll(&endpoints[EP_IN]);
    ksceKernelSetEventFlag(event_flag, EVENT_RX | EVENT_TX);
    restore_stock();
}

/* The driver switch runs in a kernel thread, not in the caller's syscall. */
static int switch_thread(SceSize args, void *argp)
{
    (void)args;
    if (*(int *)argp)
        last_error = start_usb();
    else
    {
        stop_usb();
        last_error = 0;
    }
    return 0;
}

static int is_connected(void)
{
    return shared ? shared_connected() : connected;
}

int vitacompanion_usb_connected(void)
{
    return active && is_connected();
}

int vitacompanion_usb_active(void)
{
    return active;
}

void vitacompanion_usb_connection_lost(void)
{
    rx_stale = 1;
}

static int use_vitastream(void)
{
    int (*get_endpoints)(SceUdcdEndpoint **out, SceUdcdEndpoint **in);

    if (module_get_export_func(KERNEL_PID, "vitastream", TAI_ANY_LIBRARY,
            VITASTREAM_GET_ENDPOINTS_NID, (uintptr_t *)&get_endpoints) < 0 ||
        module_get_export_func(KERNEL_PID, "vitastream", TAI_ANY_LIBRARY,
            VITASTREAM_IS_CONNECTED_NID,
            (uintptr_t *)&shared_connected) < 0 ||
        alloc_buffers() < 0 ||
        get_endpoints(&endpoint_out, &endpoint_in) < 0)
        return 0;

    rx_posted = 0;
    rx_left = 0;
    ksceKernelClearEventFlag(event_flag, 0);
    shared = 1;
    active = 1;
    return 1;
}

static void leave_vitastream(void)
{
    active = 0;
    ksceUdcdReqCancelAll(endpoint_out);
    ksceUdcdReqCancelAll(endpoint_in);
    ksceKernelSetEventFlag(event_flag, EVENT_RX | EVENT_TX);
    shared = 0;
    endpoint_out = &endpoints[EP_OUT];
    endpoint_in = &endpoints[EP_IN];
}

static int run_switch(int enable)
{
    SceUID thread = ksceKernelCreateThread("vitacompanion_usb_switch",
        switch_thread, 0x40, 0x2000, 0, 0, NULL);
    int result;

    if (thread < 0)
        return thread;
    result = ksceKernelStartThread(thread, sizeof(enable), &enable);
    if (result >= 0)
        result = ksceKernelWaitThreadEnd(thread, NULL, NULL);
    ksceKernelDeleteThread(thread);
    return result < 0 ? result : last_error;
}

int vitaCompanionKernelUsbStart(void)
{
    uint32_t state;
    int result = 0;

    ENTER_SYSCALL(state);
    ksceKernelLockMutex(usb_mutex, 1, NULL);
    if (!active && !use_vitastream())
        result = run_switch(1);
    vitacompanion_input_wake();
    ksceKernelUnlockMutex(usb_mutex, 1);
    EXIT_SYSCALL(state);
    return result;
}

int vitaCompanionKernelUsbStop(void)
{
    uint32_t state;
    int result = 0;

    ENTER_SYSCALL(state);
    ksceKernelLockMutex(usb_mutex, 1, NULL);
    if (shared)
        leave_vitastream();
    else if (active)
        result = run_switch(0);
    vitacompanion_input_wake();
    ksceKernelUnlockMutex(usb_mutex, 1);
    EXIT_SYSCALL(state);
    return result;
}

int vitaCompanionKernelUsbState(void)
{
    return (active ? VITACOMPANION_USB_ACTIVE : 0) |
        (is_connected() ? VITACOMPANION_USB_CONNECTED : 0);
}

/* Takes back the queued request. Returns whether it had completed anyway. */
static int cancel_receive(void)
{
    ksceUdcdReqCancelAll(endpoint_out);
    rx_posted = 0;
    return wait_event(EVENT_RX, 100 * 1000) >= 0 &&
        rx_request.returnCode >= 0;
}

static void keep_received(void)
{
    int size = rx_request.transmitted;

    rx_offset = 0;
    rx_left = size > 0 ? size : 0;
    if (rx_left > rx_posted_size)
        rx_left = rx_posted_size;
}

/* Waits for the queued request, after queuing one if there is none. */
static int receive(unsigned int size, unsigned int timeout_us)
{
    int result;

    if (!rx_posted)
    {
        ksceKernelClearEventFlag(event_flag, ~EVENT_RX);
        memset(&rx_request, 0, sizeof(rx_request));
        rx_request.endpoint = endpoint_out;
        rx_request.data = rx_buffer;
        rx_request.attributes = SCE_UDCD_DEVICE_REQUEST_ATTR_PHYCONT;
        rx_request.size = size;
        rx_request.onComplete = rx_complete;
        rx_posted_size = size;
        rx_posted = 1;
        result = ksceUdcdReqRecv(&rx_request);
        if (result < 0)
        {
            rx_posted = 0;
            return result;
        }
    }

    if (wait_event(EVENT_RX, timeout_us) < 0)
        return ERROR_TIMEOUT;
    /* Detaching sets the event too: the next call drops the request. */
    if (!active || !is_connected() || rx_stale)
        return ERROR_NOT_CONNECTED;
    rx_posted = 0;
    if (rx_request.returnCode < 0)
        return rx_request.returnCode;
    keep_received();
    return 0;
}

/*
 * Receives up to size bytes of a stream: the host cuts it into packets as it
 * likes, and what does not fit is kept for the next call. A request that times
 * out stays queued and is picked up by the next call, even if it completes
 * before that call. Only one thread may read.
 */
int vitaCompanionKernelUsbRead(void *buffer, unsigned int size,
    unsigned int timeout_us)
{
    uint32_t state;
    int result;

    if (size == 0 || size > BUFFER_SIZE)
        return -1;

    ENTER_SYSCALL(state);
    result = ERROR_NOT_CONNECTED;
    if (!active)
        goto done;
    /* Before the connection check, so that a later detach is not missed. */
    if (rx_stale)
    {
        rx_stale = 0;
        rx_left = 0;
        if (rx_posted)
            cancel_receive();
    }
    if (!is_connected())
        goto done;

    if (rx_left == 0)
    {
        /* Whole packets: a longer one than the request has room for is lost. */
        unsigned int wanted = (size + PACKET_SIZE - 1) & ~(PACKET_SIZE - 1);

        if (rx_posted && rx_posted_size != wanted && cancel_receive())
            keep_received();
        if (rx_left == 0)
        {
            result = receive(wanted, timeout_us);
            if (result < 0)
                goto done;
        }
    }

    result = rx_left < size ? rx_left : size;
    if (result > 0)
    {
        int copied = ksceKernelCopyToUser(buffer, rx_buffer + rx_offset,
            result);

        if (copied < 0)
        {
            result = copied;
            goto done;
        }
        rx_offset += result;
        rx_left -= result;
    }
done:
    EXIT_SYSCALL(state);
    return result;
}

int vitaCompanionKernelUsbWrite(const void *buffer, unsigned int size,
    unsigned int timeout_us)
{
    uint32_t state;
    int result;

    if (size == 0 || size > VITACOMPANION_USB_MAX_SEND)
        return -1;

    ENTER_SYSCALL(state);
    result = ERROR_NOT_CONNECTED;
    if (!active || !is_connected())
        goto done;

    result = ksceKernelCopyFromUser(tx_buffer, buffer, size);
    if (result < 0)
        goto done;

    ksceKernelClearEventFlag(event_flag, ~EVENT_TX);
    memset(&tx_request, 0, sizeof(tx_request));
    tx_request.endpoint = endpoint_in;
    tx_request.data = tx_buffer;
    tx_request.attributes = SCE_UDCD_DEVICE_REQUEST_ATTR_PHYCONT;
    tx_request.size = size;
    tx_request.onComplete = tx_complete;
    result = ksceUdcdReqSend(&tx_request);
    if (result < 0)
        goto done;

    result = wait_event(EVENT_TX, timeout_us);
    if (result < 0)
    {
        ksceUdcdReqCancelAll(endpoint_in);
        wait_event(EVENT_TX, 100 * 1000);
        result = ERROR_TIMEOUT;
    }
    else if (!is_connected())
        result = ERROR_NOT_CONNECTED;
    else
        result = tx_request.returnCode < 0 ?
            tx_request.returnCode : (int)size;
done:
    EXIT_SYSCALL(state);
    return result;
}

int vitacompanion_usb_init(void)
{
    event_flag = ksceKernelCreateEventFlag("vitacompanion_usb_event",
        SCE_EVENT_WAITMULTIPLE, 0, NULL);
    if (event_flag < 0)
        return event_flag;
    usb_mutex = ksceKernelCreateMutex("vitacompanion_usb_mutex", 0, 0, NULL);
    if (usb_mutex < 0)
    {
        ksceKernelDeleteEventFlag(event_flag);
        event_flag = -1;
        return usb_mutex;
    }
    return 0;
}

void vitacompanion_usb_term(void)
{
    if (shared)
        leave_vitastream();
    else if (active)
        run_switch(0);
    if (registered)
        ksceUdcdUnregister(&driver);
    registered = 0;
    free_buffers();
    if (usb_mutex >= 0)
        ksceKernelDeleteMutex(usb_mutex);
    if (event_flag >= 0)
        ksceKernelDeleteEventFlag(event_flag);
    usb_mutex = -1;
    event_flag = -1;
}
