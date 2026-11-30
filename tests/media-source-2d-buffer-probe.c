/* LGPL-2.1-or-later. Checks the video sample buffers of the winegstreamer
 * media source (0217). It writes a small uncompressed AVI, opens it with the
 * GStreamer byte stream handler, selects NV12 through a source reader and
 * reads the first frame. The unpatched source hands out plain memory
 * buffers, which answer E_NOINTERFACE for IMF2DBuffer.
 *
 *   media-source-2d-buffer-probe.exe off             expects plain buffers;
 *                                                    prints both checksums
 *   media-source-2d-buffer-probe.exe on [SUM64 SUM66] expects
 *                                                    MediaSource2DBuffers = 1:
 *                                                    64x64 frames have
 *                                                    IMF2DBuffer; the sums
 *                                                    printed by off must match
 *
 * In both modes a 66x64 frame, whose GStreamer row stride (68) differs from
 * the packed stride of mfplat's 2D buffer, must stay a plain buffer. For a 2D
 * buffer the linear view must match the rows read through Lock2D and the
 * contiguous length must equal the current length. The checksum covers the
 * visible bytes of each row of the linear view at its stride, leaving out the
 * row padding, whose content is not defined. Does not cover other formats,
 * audio streams, seeking or media type changes during playback. The AVI file
 * is deleted on exit. */
#define COBJMACROS
#include <windows.h>
#include <initguid.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mfreadwrite.h>
#include <mferror.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

DEFINE_GUID(CLSID_GStreamerByteStreamHandler, 0x317df618, 0x5e5a, 0x468a, 0x9f, 0x15, 0xd8, 0x27, 0xa9, 0xa0, 0x81, 0x62);
DEFINE_GUID(IID_IMFByteStreamHandler, 0xbb420aa4, 0x765b, 0x4a1f, 0x91, 0xfe, 0xd6, 0xa8, 0xa1, 0x43, 0x92, 0x4c);

/* Not declared by the MinGW headers. */
typedef struct handler { const struct handler_vtbl *lpVtbl; } IMFByteStreamHandler;
struct handler_vtbl
{
    HRESULT (WINAPI *QueryInterface)(IMFByteStreamHandler *, REFIID, void **);
    ULONG (WINAPI *AddRef)(IMFByteStreamHandler *);
    ULONG (WINAPI *Release)(IMFByteStreamHandler *);
    HRESULT (WINAPI *BeginCreateObject)(IMFByteStreamHandler *, IMFByteStream *, const WCHAR *, DWORD,
            IPropertyStore *, IUnknown **, IMFAsyncCallback *, IUnknown *);
    HRESULT (WINAPI *EndCreateObject)(IMFByteStreamHandler *, IMFAsyncResult *, MF_OBJECT_TYPE *, IUnknown **);
};

static int failures, passes;

#define CHECK(condition, ...) do { if (!(condition)) { \
    printf("FAIL: "); printf(__VA_ARGS__); printf(" (line %d)\n", __LINE__); \
    ++failures; } else ++passes; } while (0)

static void put32(FILE *f, DWORD v) { fwrite(&v, 4, 1, f); }
static void put16(FILE *f, WORD v) { fwrite(&v, 2, 1, f); }
static void fourcc(FILE *f, const char *s) { fwrite(s, 1, 4, f); }

/* An uncompressed 24-bit AVI of three frames with a gradient. */
static BOOL write_avi(const char *path, int width, int height)
{
    const DWORD frames = 3, row = (width * 3 + 3) & ~3, frame = row * height;
    const DWORD strl = 4 + 8 + 56 + 8 + 40, hdrl = 4 + 8 + 56 + 8 + strl;
    const DWORD movi = 4 + frames * (8 + frame), idx1 = frames * 16;
    FILE *f = fopen(path, "wb");
    DWORD i, x;

    if (!f) return FALSE;
    fourcc(f, "RIFF"); put32(f, 4 + 8 + hdrl + 8 + movi + 8 + idx1); fourcc(f, "AVI ");
    fourcc(f, "LIST"); put32(f, hdrl); fourcc(f, "hdrl");
    fourcc(f, "avih"); put32(f, 56);
    put32(f, 100000); put32(f, frame * 10); put32(f, 0); put32(f, 0x10 /* AVIF_HASINDEX */);
    put32(f, frames); put32(f, 0); put32(f, 1); put32(f, frame);
    put32(f, width); put32(f, height); put32(f, 0); put32(f, 0); put32(f, 0); put32(f, 0);
    fourcc(f, "LIST"); put32(f, strl); fourcc(f, "strl");
    fourcc(f, "strh"); put32(f, 56);
    fourcc(f, "vids"); fourcc(f, "DIB "); put32(f, 0); put16(f, 0); put16(f, 0); put32(f, 0);
    put32(f, 1); put32(f, 10); put32(f, 0); put32(f, frames); put32(f, frame); put32(f, ~0u); put32(f, 0);
    put16(f, 0); put16(f, 0); put16(f, width); put16(f, height);
    fourcc(f, "strf"); put32(f, 40);
    put32(f, 40); put32(f, width); put32(f, height); put16(f, 1); put16(f, 24);
    put32(f, BI_RGB); put32(f, frame); put32(f, 0); put32(f, 0); put32(f, 0); put32(f, 0);
    fourcc(f, "LIST"); put32(f, movi); fourcc(f, "movi");
    for (i = 0; i < frames; ++i)
    {
        fourcc(f, "00db"); put32(f, frame);
        for (x = 0; x < frame; ++x) fputc((x * 7 + i * 40) & 0xff, f);
    }
    fourcc(f, "idx1"); put32(f, idx1);
    for (i = 0; i < frames; ++i)
    {
        fourcc(f, "00db"); put32(f, 0x10 /* AVIIF_KEYFRAME */); put32(f, 4 + i * (8 + frame)); put32(f, frame);
    }
    fclose(f);
    return TRUE;
}

struct callback { IMFAsyncCallback iface; HANDLE event; IMFAsyncResult *result; };

static HRESULT WINAPI callback_QueryInterface(IMFAsyncCallback *iface, REFIID riid, void **out)
{
    if (IsEqualIID(riid, &IID_IMFAsyncCallback) || IsEqualIID(riid, &IID_IUnknown))
    {
        *out = iface;
        return S_OK;
    }
    *out = NULL;
    return E_NOINTERFACE;
}
static ULONG WINAPI callback_AddRef(IMFAsyncCallback *iface) { return 2; }
static ULONG WINAPI callback_Release(IMFAsyncCallback *iface) { return 1; }
static HRESULT WINAPI callback_GetParameters(IMFAsyncCallback *iface, DWORD *flags, DWORD *queue) { return E_NOTIMPL; }
static HRESULT WINAPI callback_Invoke(IMFAsyncCallback *iface, IMFAsyncResult *result)
{
    struct callback *callback = CONTAINING_RECORD(iface, struct callback, iface);
    callback->result = result;
    IMFAsyncResult_AddRef(result);
    SetEvent(callback->event);
    return S_OK;
}
static IMFAsyncCallbackVtbl callback_vtbl =
{
    callback_QueryInterface, callback_AddRef, callback_Release, callback_GetParameters, callback_Invoke,
};

static IMFMediaSource *open_source(const WCHAR *path)
{
    struct callback callback = {{&callback_vtbl}};
    IMFByteStreamHandler *handler;
    IMFMediaSource *source = NULL;
    MF_OBJECT_TYPE type;
    IMFByteStream *stream;
    IUnknown *object;

    if (FAILED(MFCreateFile(MF_ACCESSMODE_READ, MF_OPENMODE_FAIL_IF_NOT_EXIST, MF_FILEFLAGS_NONE, path, &stream)))
        return NULL;
    if (SUCCEEDED(CoCreateInstance(&CLSID_GStreamerByteStreamHandler, NULL, CLSCTX_INPROC_SERVER,
            &IID_IMFByteStreamHandler, (void **)&handler)))
    {
        callback.event = CreateEventW(NULL, FALSE, FALSE, NULL);
        if (SUCCEEDED(handler->lpVtbl->BeginCreateObject(handler, stream, path, MF_RESOLUTION_MEDIASOURCE,
                NULL, NULL, &callback.iface, NULL)) && !WaitForSingleObject(callback.event, 10000))
        {
            if (SUCCEEDED(handler->lpVtbl->EndCreateObject(handler, callback.result, &type, &object)))
            {
                IUnknown_QueryInterface(object, &IID_IMFMediaSource, (void **)&source);
                IUnknown_Release(object);
            }
            IMFAsyncResult_Release(callback.result);
        }
        CloseHandle(callback.event);
        handler->lpVtbl->Release(handler);
    }
    IMFByteStream_Release(stream);
    return source;
}

/* Returns TRUE when the first NV12 frame came in a 2D buffer. */
static BOOL read_frame(const char *name, const WCHAR *path, int width, int height, DWORD *sum)
{
    IMFMediaSource *source = open_source(path);
    BYTE *data, *scanline0;
    IMFSourceReader *reader;
    IMFMediaBuffer *buffer;
    IMFMediaType *type;
    IMF2DBuffer *buffer_2d = NULL;
    DWORD flags, length, contiguous, stride, i, y;
    IMFSample *sample = NULL;
    LONGLONG time;
    LONG pitch;
    HRESULT hr;

    CHECK(source != NULL, "%s: no GStreamer media source", name);
    if (!source) return FALSE;
    hr = MFCreateSourceReaderFromMediaSource(source, NULL, &reader);
    CHECK(hr == S_OK, "%s: source reader hr %#lx", name, hr);
    if (FAILED(hr)) goto done;
    MFCreateMediaType(&type);
    IMFMediaType_SetGUID(type, &MF_MT_MAJOR_TYPE, &MFMediaType_Video);
    IMFMediaType_SetGUID(type, &MF_MT_SUBTYPE, &MFVideoFormat_NV12);
    hr = IMFSourceReader_SetCurrentMediaType(reader, MF_SOURCE_READER_FIRST_VIDEO_STREAM, NULL, type);
    IMFMediaType_Release(type);
    CHECK(hr == S_OK, "%s: NV12 hr %#lx", name, hr);
    hr = IMFSourceReader_ReadSample(reader, MF_SOURCE_READER_FIRST_VIDEO_STREAM, 0, NULL, &flags, &time, &sample);
    CHECK(hr == S_OK && sample, "%s: ReadSample hr %#lx, flags %#lx", name, hr, flags);
    if (sample && SUCCEEDED(IMFSample_GetBufferByIndex(sample, 0, &buffer)))
    {
        IMFMediaBuffer_GetCurrentLength(buffer, &length);
        if (SUCCEEDED(IMFMediaBuffer_QueryInterface(buffer, &IID_IMF2DBuffer, (void **)&buffer_2d)))
        {
            CHECK(length == width * height * 3 / 2, "%s: current length %lu", name, length);
            IMF2DBuffer_GetContiguousLength(buffer_2d, &contiguous);
            CHECK(contiguous == length, "%s: contiguous length %lu, current %lu", name, contiguous, length);
            hr = IMF2DBuffer_Lock2D(buffer_2d, &scanline0, &pitch);
            CHECK(hr == S_OK && pitch >= width, "%s: Lock2D hr %#lx, pitch %ld", name, hr, pitch);
            if (SUCCEEDED(hr))
            {
                BYTE *rows = malloc(length);
                for (y = 0; y < height * 3 / 2; ++y) memcpy(rows + y * width, scanline0 + y * pitch, width);
                IMF2DBuffer_Unlock2D(buffer_2d);
                if (SUCCEEDED(IMFMediaBuffer_Lock(buffer, &data, NULL, NULL)))
                {
                    CHECK(!memcmp(rows, data, length), "%s: linear view differs from the 2D rows", name);
                    IMFMediaBuffer_Unlock(buffer);
                }
                free(rows);
            }
        }
        if (SUCCEEDED(IMFMediaBuffer_Lock(buffer, &data, NULL, &length)))
        {
            /* NV12: luma rows, then half as many chroma rows, at one stride */
            stride = length / (height * 3 / 2);
            CHECK(stride >= width && length == stride * (height * 3 / 2), "%s: length %lu", name, length);
            for (y = 0; y < height * 3 / 2 && stride >= width; ++y)
                for (i = 0; i < width; ++i) *sum = *sum * 31 + data[y * stride + i];
            IMFMediaBuffer_Unlock(buffer);
        }
        printf("%s: %s buffer, checksum %08lx\n", name, buffer_2d ? "2D" : "plain", *sum);
        if (buffer_2d) IMF2DBuffer_Release(buffer_2d);
        IMFMediaBuffer_Release(buffer);
    }
    if (sample) IMFSample_Release(sample);
    IMFSourceReader_Release(reader);
done:
    IMFMediaSource_Shutdown(source);
    IMFMediaSource_Release(source);
    return buffer_2d != NULL;
}

int main(int argc, char **argv)
{
    char dir[MAX_PATH], path[MAX_PATH + 16];
    WCHAR pathW[MAX_PATH];
    int on = argc > 1 && !strcmp(argv[1], "on");
    DWORD sum64 = 0, sum66 = 0;
    BOOL is_2d;

    if (argc < 2 || (strcmp(argv[1], "on") && strcmp(argv[1], "off")))
    {
        printf("usage: %s off | on [SUM64 SUM66]\n", argv[0]);
        return 2;
    }
    CoInitializeEx(NULL, COINIT_MULTITHREADED);
    MFStartup(MF_VERSION, MFSTARTUP_FULL);
    GetTempPathA(ARRAYSIZE(dir), dir);

    snprintf(path, sizeof(path), "%sms2db-64.avi", dir);
    MultiByteToWideChar(CP_ACP, 0, path, -1, pathW, ARRAYSIZE(pathW));
    CHECK(write_avi(path, 64, 64), "write %s", path);
    is_2d = read_frame("64x64", pathW, 64, 64, &sum64);
    CHECK(is_2d == on, "64x64: 2D buffer %d, expected %d", is_2d, on);
    DeleteFileA(path);

    snprintf(path, sizeof(path), "%sms2db-66.avi", dir);
    MultiByteToWideChar(CP_ACP, 0, path, -1, pathW, ARRAYSIZE(pathW));
    CHECK(write_avi(path, 66, 64), "write %s", path);
    is_2d = read_frame("66x64", pathW, 66, 64, &sum66);
    CHECK(!is_2d, "66x64: 2D buffer, expected a plain buffer");
    if (on && argc > 3)
    {
        CHECK(sum64 == strtoul(argv[2], NULL, 16), "64x64: checksum %08lx, off gave %s", sum64, argv[2]);
        CHECK(sum66 == strtoul(argv[3], NULL, 16), "66x64: checksum %08lx, off gave %s", sum66, argv[3]);
    }
    DeleteFileA(path);

    MFShutdown();
    CoUninitialize();
    printf("%s: %d passed, %d failed\n", on ? "on" : "off", passes, failures);
    return !!failures;
}
