/* LGPL-2.1-or-later. Checks regular file transfers of 2 GiB and more (0213).
 * ReadFile and WriteFile take a DWORD length, but macOS fails a read or write
 * larger than INT_MAX bytes with EINVAL, which the unpatched ntdll passes on.
 * Each length is written and read back with its data verified through
 * overlapped I/O with an event, a completion port, a synchronous handle's file
 * pointer, an explicit offset on a synchronous handle, append-only handles and
 * FILE_WRITE_TO_END_OF_FILE; short reads around EOF, ReadFileEx, a buffer that
 * is not accessible to its end and write-watched buffers (also while another
 * thread resets the watch) are checked too.
 *
 *   large-file-io-probe.exe [DIR]        all of the above; needs 4.5 GB of
 *                                        memory and 5 GB of disk in DIR
 *   large-file-io-probe.exe full DIR     DIR must be on a volume with between
 *                                        1 and 2 GiB free: a write of 0x7fffffff,
 *                                        which is not split, must fail; one of
 *                                        0x80000001 fails after its first part:
 *                                        overlapped the request must fail, but
 *                                        with the file pointer it may return the
 *                                        bytes written, pointer included
 *
 * Lengths of 0x7fffffff must also pass on the unpatched ntdll. Does
 * not cover EINTR, media errors, pipes, sockets or devices, nor 32-bit
 * processes. The file is deleted on exit. */
#include <windows.h>
#include <winternl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(condition, ...) do { if (!(condition)) { \
    printf("FAIL: "); printf(__VA_ARGS__); printf(" (line %d, error %lu)\n", __LINE__, GetLastError()); \
    ++failures; } else ++passes; } while (0)

#define OFFSET 0x10007ull

static int failures, passes;
static char path[MAX_PATH];
static BYTE *buffer;

static void fill(BYTE *data, SIZE_T size, ULONGLONG seed)
{
    ULONGLONG value;
    SIZE_T i;

    for (i = 0; i + 8 <= size; i += 8)
    {
        value = (seed + i) * 0x9e3779b97f4a7c15ull;
        memcpy(data + i, &value, 8);
    }
    for (; i < size; i++) data[i] = (BYTE)(seed + i);
}

static BOOL verify(const BYTE *data, SIZE_T size, ULONGLONG seed)
{
    ULONGLONG value;
    SIZE_T i;

    for (i = 0; i + 8 <= size; i += 8)
    {
        value = (seed + i) * 0x9e3779b97f4a7c15ull;
        if (memcmp(data + i, &value, 8)) break;
    }
    for (; i < size; i++) if (data[i] != (BYTE)(seed + i)) break;
    if (i < size) printf("  data differs at %#llx of %#llx\n", (ULONGLONG)i, (ULONGLONG)size);
    return i == size;
}

static HANDLE open_file(DWORD access, DWORD disposition, DWORD flags)
{
    HANDLE file = CreateFileA(path, access, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, disposition, flags, NULL);

    if (file == INVALID_HANDLE_VALUE)
    {
        printf("cannot open %s: %lu\n", path, GetLastError());
        exit(2);
    }
    return file;
}

static ULONGLONG file_size(HANDLE file)
{
    LARGE_INTEGER size = {{0}};

    GetFileSizeEx(file, &size);
    return size.QuadPart;
}

static ULONGLONG file_pos(HANDLE file)
{
    LARGE_INTEGER zero = {{0}}, pos = {{0}};

    SetFilePointerEx(file, zero, &pos, FILE_CURRENT);
    return pos.QuadPart;
}

static void set_pos(HANDLE file, ULONGLONG offset)
{
    LARGE_INTEGER pos;

    pos.QuadPart = offset;
    SetFilePointerEx(file, pos, NULL, FILE_BEGIN);
}

static void set_size(HANDLE file, ULONGLONG size)
{
    set_pos(file, size);
    SetEndOfFile(file);
}

static void set_offset(OVERLAPPED *ov, HANDLE event, ULONGLONG offset)
{
    memset(ov, 0, sizeof(*ov));
    ov->Offset = (DWORD)offset;
    ov->OffsetHigh = (DWORD)(offset >> 32);
    ov->hEvent = event;
}

/* run an overlapped transfer with an event, expecting it to succeed with the given size */
static void overlapped(BOOL write, HANDLE file, BYTE *data, DWORD size, ULONGLONG offset, DWORD expect)
{
    HANDLE event = CreateEventW(NULL, TRUE, FALSE, NULL);
    DWORD count = 0xdeadbeef, wait;
    OVERLAPPED ov;
    BOOL ret;

    set_offset(&ov, event, offset);
    SetLastError(0xdeadbeef);
    ret = write ? WriteFile(file, data, size, NULL, &ov) : ReadFile(file, data, size, NULL, &ov);
    CHECK(ret || GetLastError() == ERROR_IO_PENDING, "overlapped %s of %#lx starts", write ? "write" : "read", size);
    if (ret || GetLastError() == ERROR_IO_PENDING)
    {
        wait = WaitForSingleObject(event, 60000);
        CHECK(wait == WAIT_OBJECT_0, "event is set (%lu)", wait);
        CHECK(!ov.Internal && ov.InternalHigh == expect, "status %#llx information %#llx, expected %#lx",
              (ULONGLONG)ov.Internal, (ULONGLONG)ov.InternalHigh, expect);
        ret = GetOverlappedResult(file, &ov, &count, FALSE);
        CHECK(ret && count == expect, "overlapped result %d, %#lx instead of %#lx", ret, count, expect);
    }
    CloseHandle(event);
}

static void test_overlapped(DWORD size)
{
    HANDLE file = open_file(GENERIC_READ | GENERIC_WRITE, CREATE_ALWAYS, FILE_FLAG_OVERLAPPED);
    ULONGLONG before = 0x1122334455667788ull, data = 0;
    OVERLAPPED ov;
    DWORD count;

    overlapped(TRUE, file, (BYTE *)&before, 8, OFFSET - 8, 8);
    fill(buffer, size, size);
    overlapped(TRUE, file, buffer, size, OFFSET, size);
    CHECK(file_size(file) == OFFSET + size, "size %#llx", file_size(file));
    memset(buffer, 0, size);
    overlapped(FALSE, file, buffer, size, OFFSET, size);
    CHECK(verify(buffer, size, size), "overlapped data of %#lx", size);
    overlapped(FALSE, file, (BYTE *)&data, 8, OFFSET - 8, 8);
    CHECK(data == before, "data before the write is kept");

    /* at and across EOF */
    buffer[size - 1] = 0x55;
    overlapped(FALSE, file, buffer, size, OFFSET + 1, size - 1);
    CHECK(buffer[size - 1] == 0x55, "nothing is written past the data read");
    set_offset(&ov, NULL, OFFSET + size);
    if (!ReadFile(file, buffer, size, NULL, &ov) && GetLastError() == ERROR_IO_PENDING)
        CHECK(!GetOverlappedResult(file, &ov, &count, TRUE) && GetLastError() == ERROR_HANDLE_EOF, "EOF when pending");
    else CHECK(GetLastError() == ERROR_HANDLE_EOF, "EOF");
    CloseHandle(file);
}

static void test_completion_port(DWORD size)
{
    HANDLE file = open_file(GENERIC_READ | GENERIC_WRITE, CREATE_ALWAYS, FILE_FLAG_OVERLAPPED);
    HANDLE port = CreateIoCompletionPort(file, NULL, 0x1234, 0);
    OVERLAPPED ov, *done;
    ULONG_PTR key;
    DWORD count;
    BOOL ret;
    int i;

    fill(buffer, size, 7);
    for (i = 0; i < 2; i++)
    {
        set_offset(&ov, NULL, OFFSET);
        if (i) memset(buffer, 0, size);
        ret = i ? ReadFile(file, buffer, size, NULL, &ov) : WriteFile(file, buffer, size, NULL, &ov);
        CHECK(ret || GetLastError() == ERROR_IO_PENDING, "%s of %#lx with a port", i ? "read" : "write", size);
        if (!ret && GetLastError() != ERROR_IO_PENDING) continue;
        done = NULL;
        count = 0;
        key = 0;
        ret = GetQueuedCompletionStatus(port, &count, &key, &done, 60000);
        CHECK(ret && count == size && key == 0x1234 && done == &ov, "completion %d, %#lx, %p", ret, count, done);
    }
    CHECK(verify(buffer, size, 7), "completion port data");
    CHECK(!GetQueuedCompletionStatus(port, &count, &key, &done, 0) && !done, "a single completion per transfer");
    CloseHandle(file);
    CloseHandle(port);
}

static void test_sync(DWORD size)
{
    HANDLE file = open_file(GENERIC_READ | GENERIC_WRITE, CREATE_ALWAYS, 0);
    OVERLAPPED ov;
    DWORD count;
    BOOL ret;

    /* file pointer */
    fill(buffer, size, 1);
    set_pos(file, OFFSET);
    count = 0xdeadbeef;
    ret = WriteFile(file, buffer, size, &count, NULL);
    CHECK(ret && count == size, "synchronous write of %#lx: %d, %#lx", size, ret, count);
    CHECK(file_pos(file) == OFFSET + size, "pointer after the write: %#llx", file_pos(file));
    memset(buffer, 0, size);
    set_pos(file, OFFSET);
    count = 0xdeadbeef;
    ret = ReadFile(file, buffer, size, &count, NULL);
    CHECK(ret && count == size, "synchronous read of %#lx: %d, %#lx", size, ret, count);
    CHECK(file_pos(file) == OFFSET + size, "pointer after the read: %#llx", file_pos(file));
    CHECK(verify(buffer, size, 1), "synchronous data of %#lx", size);
    count = 0xdeadbeef;
    ret = ReadFile(file, buffer, size, &count, NULL);
    CHECK(ret && !count, "synchronous read at EOF: %d, %#lx", ret, count);
    CHECK(file_pos(file) == OFFSET + size, "pointer after EOF: %#llx", file_pos(file));
    set_pos(file, OFFSET + 5);
    ret = ReadFile(file, buffer, size, &count, NULL);
    CHECK(ret && count == size - 5 && file_pos(file) == OFFSET + size, "synchronous read across EOF: %d, %#lx", ret, count);

    /* explicit offset */
    set_pos(file, 3);
    set_offset(&ov, NULL, OFFSET);
    memset(buffer, 0, size);
    ret = ReadFile(file, buffer, size, &count, &ov);
    CHECK(ret && count == size && file_pos(file) == OFFSET + size, "read at offset: %d, %#lx", ret, count);
    CHECK(verify(buffer, size, 1), "data read at offset");
    set_pos(file, 3);
    set_offset(&ov, NULL, OFFSET + 1);
    fill(buffer, size, 2);
    ret = WriteFile(file, buffer, size, &count, &ov);
    CHECK(ret && count == size && file_pos(file) == OFFSET + size + 1, "write at offset: %d, %#lx", ret, count);
    set_offset(&ov, NULL, OFFSET + 1);
    memset(buffer, 0, size);
    ret = ReadFile(file, buffer, size, &count, &ov);
    CHECK(ret && count == size && verify(buffer, size, 2), "data written at offset");

    /* a buffer that ends in an inaccessible page */
    set_pos(file, 9);
    SetLastError(0);
    ret = ReadFile(file, buffer + 0x100000000ull - size, size + 1u, &count, NULL);
    if (size + 1u) CHECK(!ret && GetLastError() == ERROR_NOACCESS && file_pos(file) == 9, "inaccessible read buffer");
    ret = WriteFile(file, buffer + 0x100000000ull - size, size + 1u, &count, NULL);
    if (size + 1u) CHECK(!ret && GetLastError() == ERROR_INVALID_USER_BUFFER && file_pos(file) == 9, "inaccessible write buffer");
    CHECK(WriteFile(file, buffer, 0, &count, NULL) && !count, "empty write");
    CHECK(ReadFile(file, buffer, 0, &count, NULL) && !count, "empty read");
    CloseHandle(file);
}

static void test_append(DWORD size)
{
    HANDLE file = open_file(GENERIC_WRITE, CREATE_ALWAYS, 0);
    OVERLAPPED ov;
    DWORD count;
    BOOL ret;

    WriteFile(file, "12345", 5, &count, NULL);
    CloseHandle(file);
    fill(buffer, size, 3);
    file = open_file(FILE_APPEND_DATA | SYNCHRONIZE, OPEN_EXISTING, 0);
    ret = WriteFile(file, buffer, size, &count, NULL);
    CHECK(ret && count == size, "append of %#lx: %d, %#lx", size, ret, count);
    CloseHandle(file);

    file = open_file(GENERIC_READ | GENERIC_WRITE, OPEN_EXISTING, FILE_FLAG_OVERLAPPED);
    CHECK(file_size(file) == 5ull + size, "size after append %#llx", file_size(file));
    memset(buffer, 0, size);
    overlapped(FALSE, file, buffer, size, 5, size);
    CHECK(verify(buffer, size, 3), "appended data");
    set_size(file, 5);
    overlapped(TRUE, file, buffer, size, ~0ull, size);
    CHECK(file_size(file) == 5ull + size, "size after FILE_WRITE_TO_END_OF_FILE %#llx", file_size(file));
    memset(buffer, 0, size);
    overlapped(FALSE, file, buffer, size, 5, size);
    CHECK(verify(buffer, size, 3), "FILE_WRITE_TO_END_OF_FILE data");
    overlapped(FALSE, file, buffer, 5, 0, 5);
    CHECK(!memcmp(buffer, "12345", 5), "start of the file");
    CloseHandle(file);

    file = open_file(GENERIC_READ | GENERIC_WRITE, OPEN_EXISTING, 0);
    set_offset(&ov, NULL, ~0ull);
    ret = WriteFile(file, buffer, 1, &count, &ov);
    CHECK(ret && count == 1 && file_pos(file) == 6ull + size, "synchronous write to the end: %d, %#llx", ret, file_pos(file));
    CloseHandle(file);
}

/* sizes around the parts a large read may be split into; the file is sparse */
static void test_eof(DWORD size)
{
    static const ULONGLONG sizes[] = {1, 100, 0x3fffffff, 0x40000000, 0x40000001, 0x7fffffff, 0x80000000, 0x80000001};
    HANDLE file, sync;
    DWORD count, expect;
    unsigned int i;
    BOOL ret;

    for (i = 0; i < ARRAYSIZE(sizes); i++)
    {
        file = open_file(GENERIC_READ | GENERIC_WRITE, CREATE_ALWAYS, FILE_FLAG_OVERLAPPED);
        sync = open_file(GENERIC_READ | GENERIC_WRITE, OPEN_EXISTING, 0);
        set_size(sync, sizes[i]);
        expect = (DWORD)min(sizes[i], size);
        overlapped(FALSE, file, buffer, size, 0, expect);
        set_pos(sync, 0);
        ret = ReadFile(sync, buffer, size, &count, NULL);
        CHECK(ret && count == expect && file_pos(sync) == expect, "read of %#lx from %#llx: %d, %#lx",
              size, sizes[i], ret, count);
        set_pos(sync, sizes[i] + 10);
        ret = ReadFile(sync, buffer, size, &count, NULL);
        CHECK(ret && !count && file_pos(sync) == sizes[i] + 10, "read beyond EOF: %d, %#lx", ret, count);
        CloseHandle(sync);
        CloseHandle(file);
    }
}

static DWORD apc_error, apc_count, apc_calls;

static void CALLBACK apc(DWORD error, DWORD count, OVERLAPPED *ov)
{
    (void)ov;
    apc_error = error;
    apc_count = count;
    ++apc_calls;
}

static void test_apc(DWORD size)
{
    HANDLE file = open_file(GENERIC_READ | GENERIC_WRITE, CREATE_ALWAYS, FILE_FLAG_OVERLAPPED);
    OVERLAPPED ov;

    set_size(file, size);
    set_offset(&ov, NULL, 0);
    apc_error = apc_count = 0xdeadbeef;
    apc_calls = 0;
    CHECK(ReadFileEx(file, buffer, size, &ov, apc), "ReadFileEx of %#lx", size);
    SleepEx(1000, TRUE);
    CHECK(apc_calls == 1 && !apc_error && apc_count == size, "APC: %lu calls, error %lu, %#lx",
          apc_calls, apc_error, apc_count);
    CloseHandle(file);
}

static volatile LONG stop_thread;
static BYTE *watched;
static SIZE_T watched_size;

static DWORD WINAPI reset_thread(void *arg)
{
    (void)arg;
    while (!stop_thread) ResetWriteWatch(watched, watched_size);
    return 0;
}

static void test_write_watch(DWORD size)
{
    HANDLE file = open_file(GENERIC_READ | GENERIC_WRITE, CREATE_ALWAYS, FILE_FLAG_OVERLAPPED), thread;
    ULONG_PTR count, pages = ((SIZE_T)size + 0xfff) >> 12;
    void **addresses = malloc(pages * sizeof(*addresses));
    ULONG granularity;
    DWORD ret;

    watched_size = pages << 12;
    watched = VirtualAlloc(NULL, watched_size, MEM_RESERVE | MEM_COMMIT | MEM_WRITE_WATCH, PAGE_READWRITE);
    if (!watched || !addresses)
    {
        CHECK(FALSE, "allocate write watch buffer");
        exit(2);
    }
    /* write in parts the unpatched ntdll accepts, so that the reads are tested on their own */
    fill(watched, size, 4);
    overlapped(TRUE, file, watched, 0x40000000, 0, 0x40000000);
    overlapped(TRUE, file, watched + 0x40000000, size - 0x40000000, 0x40000000, size - 0x40000000);

    memset(watched, 0, size);
    ResetWriteWatch(watched, watched_size);
    overlapped(FALSE, file, watched, size, 0, size);
    count = pages;
    ret = GetWriteWatch(0, watched, watched_size, addresses, &count, &granularity);
    CHECK(!ret && count == pages, "%#llx of %#llx pages watched", (ULONGLONG)count, (ULONGLONG)pages);
    CHECK(verify(watched, size, 4), "write watch data");

    memset(watched, 0, size);
    stop_thread = 0;
    thread = CreateThread(NULL, 0, reset_thread, NULL, 0, NULL);
    overlapped(FALSE, file, watched, size, 0, size);
    stop_thread = 1;
    WaitForSingleObject(thread, INFINITE);
    CloseHandle(thread);
    CHECK(verify(watched, size, 4), "data read while the watch is reset");
    VirtualFree(watched, 0, MEM_RELEASE);
    free(addresses);
    CloseHandle(file);
}

static void test_full(DWORD size)
{
    HANDLE file = open_file(GENERIC_READ | GENERIC_WRITE, CREATE_ALWAYS, 0), port;
    OVERLAPPED ov, *done;
    DWORD count;
    ULONG_PTR key;
    BOOL ret;

    printf("length %#lx, failures so far %d\n", size, failures);
    set_pos(file, 5);
    count = 0xdeadbeef;
    SetLastError(0);
    ret = WriteFile(file, buffer, size, &count, NULL);
    if (ret) CHECK(size > 0x7fffffff && count && count < size, "short synchronous write to a full disk: %#lx", count);
    else CHECK(GetLastError() == ERROR_DISK_FULL && !count, "synchronous write to a full disk: %#lx", count);
    CHECK(file_pos(file) == 5ull + count, "pointer after the write: %#llx", file_pos(file));
    printf("result %d, count %#lx, size %#llx\n", ret, count, file_size(file));
    set_size(file, 0);
    CloseHandle(file);

    file = open_file(GENERIC_READ | GENERIC_WRITE, CREATE_ALWAYS, FILE_FLAG_OVERLAPPED);
    port = CreateIoCompletionPort(file, NULL, 0x1234, 0);
    set_offset(&ov, CreateEventW(NULL, TRUE, TRUE, NULL), 5);
    SetLastError(0);
    ret = WriteFile(file, buffer, size, NULL, &ov);
    CHECK(!ret && GetLastError() == ERROR_DISK_FULL, "overlapped write to a full disk: %d", ret);
    CHECK(WaitForSingleObject(ov.hEvent, 0) == WAIT_TIMEOUT, "event is not set");
    /* Windows sends no packet for a request that fails at once; Wine sends one */
    ret = GetQueuedCompletionStatus(port, &count, &key, &done, 0);
    CHECK(!ret && (!done || (GetLastError() == ERROR_DISK_FULL && !count)), "completion %d, %p, %#lx", ret, done, count);
    CloseHandle(ov.hEvent);
    CloseHandle(port);
    CloseHandle(file);
}

int main(int argc, char **argv)
{
    static const DWORD sizes[] = {0x7fffffff, 0x80000000, 0x80000001, 0xffffffff};
    BOOL full = argc > 1 && !strcmp(argv[1], "full");
    const char *dir = argc > 1 + full ? argv[1 + full] : ".";
    unsigned int i;

    setvbuf(stdout, NULL, _IONBF, 0);
    if (snprintf(path, sizeof(path), "%s\\large-file-io-probe.tmp", dir) >= (int)sizeof(path)) return 2;
    /* reserved past the 4 GiB, so that the page after them is not accessible */
    buffer = VirtualAlloc(NULL, 0x100010000ull, MEM_RESERVE, PAGE_NOACCESS);
    if (!buffer || !VirtualAlloc(buffer, 0x100000000ull, MEM_COMMIT, PAGE_READWRITE))
    {
        printf("cannot allocate the buffer: %lu\n", GetLastError());
        return 2;
    }

    if (full)
    {
        test_full(0x7fffffff);
        test_full(0x80000001);
    }
    else
    {
        for (i = 0; i < ARRAYSIZE(sizes); i++)
        {
            printf("length %#lx, failures so far %d\n", sizes[i], failures);
            test_overlapped(sizes[i]);
            test_sync(sizes[i]);
            test_eof(sizes[i]);
            test_apc(sizes[i]);
        }
        for (i = 0; i < 3; i += 2)
        {
            printf("length %#lx, failures so far %d\n", sizes[i], failures);
            test_completion_port(sizes[i]);
            test_append(sizes[i]);
            test_write_watch(sizes[i]);
        }
    }
    DeleteFileA(path);
    printf("%d checks passed\n", passes);
    printf(failures ? "RESULT: FAIL (%d)\n" : "RESULT: PASS\n", failures);
    return failures ? 1 : 0;
}
