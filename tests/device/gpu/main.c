/*
 * Crashes the GPU on purpose, 5 seconds after it starts: see the test plan in
 * docs/auto-power-on.md. The GPU has to split a scene that does not fit in the
 * parameter buffer, and to keep the depth buffer in memory meanwhile. With
 * DEPTH_STENCIL_HACK, vitaGL gives it no memory for that.
 */
#include <psp2/gxm.h>
#include <psp2/io/fcntl.h>
#include <psp2/kernel/processmgr.h>
#include <psp2/kernel/threadmgr.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <vitaGL.h>

#define START_DELAY_US (5 * 1000 * 1000)
#define TIME_LIMIT_US (60 * 1000 * 1000)
#define PARAMETER_BUFFER_STEP (256 * 1024)
#define LOG_FILE "ux0:data/vctest_gpu.txt"
#define TRIANGLES 20000
#define DRAWS 50

static void log_line(const char *step, unsigned int value)
{
    char line[64];
    int size = snprintf(line, sizeof(line), "%s: 0x%X\n", step, value);
    SceUID file = sceIoOpen(LOG_FILE, SCE_O_WRONLY | SCE_O_CREAT |
        SCE_O_APPEND, 0666);

    if (file >= 0)
    {
        sceIoWrite(file, line, size);
        sceIoClose(file);
    }
}

static void display_callback(const void *data)
{
    (void)data;
}

/* vitaGL does not check whether sceGxm accepts the size. */
static unsigned int smallest_parameter_buffer(void)
{
    SceGxmInitializeParams parameters = {
        .displayQueueMaxPendingCount = 1,
        .displayQueueCallback = display_callback,
        .displayQueueCallbackDataSize = 4};
    unsigned int size;
    int result = 0;

    for (size = PARAMETER_BUFFER_STEP;
        size < SCE_GXM_DEFAULT_PARAMETER_BUFFER_SIZE;
        size += PARAMETER_BUFFER_STEP)
    {
        parameters.parameterBufferSize = size;
        result = sceGxmInitialize(&parameters);
        if (result >= 0)
        {
            sceGxmTerminate();
            return size;
        }
    }
    log_line("sceGxmInitialize", result);
    return size;
}

int main(void)
{
    float *vertices = malloc(TRIANGLES * 9 * sizeof(float));
    unsigned int size;
    unsigned int frames = 0;
    uint64_t start;
    GLuint buffer;
    int i;

    sceIoRemove(LOG_FILE);
    size = smallest_parameter_buffer();
    log_line("parameter buffer", size);
    vglSetParamBufferSize(size);
    log_line("vglInit", vglInit(0x800000));
    glClearColor(0.f, 0.3f, 0.f, 1.f);
    glClear(GL_COLOR_BUFFER_BIT);
    vglSwapBuffers(GL_FALSE);
    sceKernelDelayThread(START_DELAY_US);

    /* Small, and all over the screen at different depths. */
    for (i = 0; i < TRIANGLES; ++i)
    {
        float *v = &vertices[i * 9];
        float x = (float)(rand() % 2000) / 1000.f - 1.f;
        float y = (float)(rand() % 2000) / 1000.f - 1.f;
        float z = (float)(rand() % 2000) / 1000.f - 1.f;

        v[0] = x;
        v[1] = y;
        v[3] = x + 0.05f;
        v[4] = y;
        v[6] = x;
        v[7] = y + 0.05f;
        v[2] = v[5] = v[8] = z;
    }

    glGenBuffers(1, &buffer);
    glBindBuffer(GL_ARRAY_BUFFER, buffer);
    glBufferData(GL_ARRAY_BUFFER, TRIANGLES * 9 * sizeof(float), vertices,
        GL_STATIC_DRAW);
    glMatrixMode(GL_PROJECTION);
    glLoadIdentity();
    glMatrixMode(GL_MODELVIEW);
    glLoadIdentity();
    glEnable(GL_DEPTH_TEST);
    glEnable(GL_STENCIL_TEST);
    glStencilFunc(GL_ALWAYS, 1, 0xFF);
    glStencilOp(GL_KEEP, GL_KEEP, GL_REPLACE);
    glEnableClientState(GL_VERTEX_ARRAY);
    glColor4f(1.f, 0.5f, 0.f, 1.f);

    start = sceKernelGetProcessTimeWide();
    while (sceKernelGetProcessTimeWide() - start < TIME_LIMIT_US)
    {
        glClear(GL_COLOR_BUFFER_BIT | GL_DEPTH_BUFFER_BIT |
            GL_STENCIL_BUFFER_BIT);
        glVertexPointer(3, GL_FLOAT, 0, NULL);
        for (i = 0; i < DRAWS; ++i)
            glDrawArrays(GL_TRIANGLES, 0, TRIANGLES * 3);
        vglSwapBuffers(GL_FALSE);
        if (!frames++)
            log_line("first frame sent, GL error", glGetError());
    }
    log_line("no crash, frames", frames);
    return 0;
}
