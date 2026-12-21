/*
 * Synchronous Source Reader read-ahead probe.
 *
 * Reads an interleaved file (audio and video) with one thread through a
 * synchronous IMFSourceReader, keeping the audio stream up to LEAD seconds
 * ahead of the video stream, as games that pre-buffer audio do. A watchdog
 * reports a read that does not return within TIMEOUT seconds.
 *
 * Usage: mf-source-reader-interleave-probe.exe FILE [LEAD] [TIMEOUT]
 * Exit status: 0 when both streams reach their end, 2 on a stalled read,
 * 1 on any other failure.
 *
 * It covers the media source the system picks for FILE and the decoders the
 * reader inserts; it does not check sample contents or timing accuracy. Audio
 * is read first, so a stall before the first video read shows no video.
 *
 * A test file (30 s, 1024x576, about 35 Mbit/s) can be made with GStreamer:
 *   gst-launch-1.0 avmux_asf name=m ! filesink location=interleave.wmv \
 *     videotestsrc pattern=snow num-buffers=750 \
 *     ! video/x-raw,width=1024,height=576,framerate=25/1 ! videoconvert \
 *     ! avenc_wmv2 ! identity single-segment=true ! queue ! m. \
 *     audiotestsrc num-buffers=1300 samplesperbuffer=1024 \
 *     ! audio/x-raw,rate=44100,channels=2 ! audioconvert \
 *     ! avenc_wmav2 bitrate=320000 ! identity single-segment=true ! queue ! m.
 * (asfmux keeps the video encoder's 1000-hour timestamp offset.)
 */

#define COBJMACROS
#include <stdio.h>
#include <stdlib.h>
#include <windows.h>
#include <mfapi.h>
#include <mfidl.h>
#include <mfreadwrite.h>

static const WCHAR *file_path;
static double lead_seconds = 5.0;
static volatile LONGLONG audio_time = -1, video_time = -1, max_lead;
static volatile LONG audio_count, video_count, reading_audio;

static DWORD WINAPI read_thread(void *arg)
{
    BOOL audio_eos = FALSE, video_eos = FALSE;
    LONGLONG lead = (LONGLONG)(lead_seconds * 10000000.0);
    IMFSourceReader *reader;
    HRESULT hr;

    (void)arg;
    if (FAILED(hr = MFCreateSourceReaderFromURL(file_path, NULL, &reader)))
    {
        printf("MFCreateSourceReaderFromURL failed, hr %#lx\n", hr);
        return 1;
    }
    IMFSourceReader_SetStreamSelection(reader, MF_SOURCE_READER_ALL_STREAMS, FALSE);
    if (FAILED(hr = IMFSourceReader_SetStreamSelection(reader, MF_SOURCE_READER_FIRST_AUDIO_STREAM, TRUE))
            || FAILED(hr = IMFSourceReader_SetStreamSelection(reader, MF_SOURCE_READER_FIRST_VIDEO_STREAM, TRUE)))
    {
        printf("Selecting the first audio and video streams failed, hr %#lx\n", hr);
        IMFSourceReader_Release(reader);
        return 1;
    }

    while (!audio_eos || !video_eos)
    {
        BOOL audio = !audio_eos && (video_eos || audio_time < video_time + lead);
        DWORD index, flags = 0;
        IMFSample *sample = NULL;
        LONGLONG time = 0;

        reading_audio = audio;
        hr = IMFSourceReader_ReadSample(reader, audio ? MF_SOURCE_READER_FIRST_AUDIO_STREAM
                : MF_SOURCE_READER_FIRST_VIDEO_STREAM, 0, &index, &flags, &time, &sample);
        if (FAILED(hr))
        {
            printf("ReadSample(%s) failed, hr %#lx\n", audio ? "audio" : "video", hr);
            IMFSourceReader_Release(reader);
            return 1;
        }
        if (sample)
            IMFSample_Release(sample);
        if (flags & MF_SOURCE_READERF_ENDOFSTREAM)
        {
            if (audio) audio_eos = TRUE;
            else video_eos = TRUE;
            continue;
        }
        if (!sample)
            continue;
        if (audio)
        {
            audio_time = time;
            InterlockedIncrement(&audio_count);
        }
        else
        {
            video_time = time;
            InterlockedIncrement(&video_count);
        }
        if (audio_time - max(video_time, 0) > max_lead)
            max_lead = audio_time - max(video_time, 0);
    }

    IMFSourceReader_Release(reader);
    return 0;
}

int main(void)
{
    double timeout_seconds = 30.0;
    DWORD wait, code = 1;
    WCHAR **argv;
    HANDLE thread;
    int argc;

    setvbuf(stdout, NULL, _IONBF, 0);
    argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    if (!argv || argc < 2)
    {
        printf("usage: mf-source-reader-interleave-probe.exe FILE [LEAD] [TIMEOUT]\n");
        return 1;
    }
    file_path = argv[1];
    if (argc > 2) lead_seconds = _wtof(argv[2]);
    if (argc > 3) timeout_seconds = _wtof(argv[3]);

    if (FAILED(CoInitializeEx(NULL, COINIT_MULTITHREADED)) || FAILED(MFStartup(MF_VERSION, MFSTARTUP_FULL)))
    {
        printf("Media Foundation startup failed\n");
        return 1;
    }
    if (!(thread = CreateThread(NULL, 0, read_thread, NULL, 0, NULL)))
        return 1;

    /* A stalled read blocks in the reader for good, so report it from here
     * and end the process without shutting Media Foundation down. */
    for (;;)
    {
        LONG audio = audio_count, video = video_count;

        wait = WaitForSingleObject(thread, (DWORD)(timeout_seconds * 1000.0));
        if (wait != WAIT_TIMEOUT)
            break;
        if (audio == audio_count && video == video_count)
        {
            printf("STALL reading %s: audio %ld samples to %.3f s, video %ld samples to %.3f s, max lead %.3f s\n",
                    reading_audio ? "audio" : "video", audio_count, audio_time / 1e7,
                    video_count, video_time / 1e7, max_lead / 1e7);
            TerminateProcess(GetCurrentProcess(), 2);
        }
    }
    GetExitCodeThread(thread, &code);
    printf("%s: audio %ld samples to %.3f s, video %ld samples to %.3f s, max lead %.3f s (asked %.3f s)\n",
            code ? "FAIL" : "PASS", audio_count, audio_time / 1e7, video_count, video_time / 1e7,
            max_lead / 1e7, lead_seconds);
    MFShutdown();
    return code;
}
