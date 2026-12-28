/* LGPL-2.1-or-later. msync wait probe for 0137-0143, 0174 and 0175: leak and throughput.
 * leak <seconds>: four threads wait for any of a never-signalled event and a
 * semaphore two threads keep releasing. A wait that gives up during
 * registration (0138) or whose second object is already signalled (0137)
 * used to leave a server node on the never-signalled event; once the pool of
 * 0x80000 nodes runs out, wineserver prints "msync: warn: node memory pool
 * exhausted" on every registration and its memory grows. Read the wineserver
 * stderr and RSS; the probe itself only prints wait counts.
 * ring <handoffs>: eight threads pass an auto-reset event around.
 * multi <wakeups>: eight threads wait for any of two events, woken one by one.
 * ring and multi print elapsed milliseconds for comparison between runtimes.
 * exit <rounds>: each round starts a child whose 100 threads make an alertable
 * wait for any of 63 events and which then exits, killing them in the wait.
 * Those threads never unregister, so 120 rounds exhaust the pool. Before 0175
 * wineserver printed the warning for every later registration (243757 lines
 * in one run); with it, once. Nodes a dead process leaves stay leaked; 0174
 * only drains indexes whose last reference goes, which this does not show.
 * abandon <ms>: waits for all of a set with an abandoned mutex, with that
 * timeout, on x64 and x86. It ends at once with WAIT_ABANDONED_0 and the caller
 * owns the mutex; if another object is not signalled it times out. Before 0489
 * the wait used a whole core and never returned: then the mode says so and
 * exits with 1. The same waits run once more alertable.
 * Run every mode under one wineserver with WINEMSYNC=1 from its first command.
 *   x86_64-w64-mingw32-gcc -O2 -Wall -Werror -o msync-wait-probe64.exe msync-wait-probe.c
 *   i686-w64-mingw32-gcc -O2 -Wall -Werror -o msync-wait-probe32.exe msync-wait-probe.c
 * A lost wake-up shows only as a hang: run it under an external timeout.
 * It does not separate the effect of each patch, and does not cover
 * single-object waits on semaphores or manual events, or a mutex abandoned
 * during a wait for all. */
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define THREADS 8

static HANDLE never_event, busy_sem, stop_event;
static volatile LONG stop_flag;
static volatile LONG64 wait_count;

static DWORD WINAPI leak_waiter(void *arg)
{
    HANDLE objs[2] = { never_event, busy_sem };
    (void)arg;
    while (!stop_flag)
    {
        WaitForMultipleObjects(2, objs, FALSE, 50);
        InterlockedIncrement64(&wait_count);
    }
    return 0;
}

static DWORD WINAPI leak_producer(void *arg)
{
    (void)arg;
    while (!stop_flag)
    {
        ReleaseSemaphore(busy_sem, 1, NULL);
        SwitchToThread();
    }
    return 0;
}

static int run_leak(int seconds)
{
    HANDLE threads[6];
    int i;
    never_event = CreateEventW(NULL, FALSE, FALSE, NULL);
    busy_sem = CreateSemaphoreW(NULL, 0, 0x7fffffff, NULL);
    for (i = 0; i < 4; i++) threads[i] = CreateThread(NULL, 0, leak_waiter, NULL, 0, NULL);
    for (; i < 6; i++) threads[i] = CreateThread(NULL, 0, leak_producer, NULL, 0, NULL);
    for (i = 0; i < seconds; i++)
    {
        Sleep(1000);
        printf("t=%d waits=%lld\n", i + 1, (long long)wait_count);
    }
    stop_flag = 1;
    WaitForMultipleObjects(6, threads, TRUE, INFINITE);
    printf("leak seconds=%d waits=%lld\n", seconds, (long long)wait_count);
    return 0;
}

static HANDLE ring_events[THREADS];
static LONG ring_total, ring_target;
static volatile LONG ring_done;

static DWORD WINAPI ring_thread(void *arg)
{
    int me = (int)(INT_PTR)arg;
    while (1)
    {
        WaitForSingleObject(ring_events[me], INFINITE);
        if (ring_done) { SetEvent(ring_events[(me + 1) % THREADS]); return 0; }
        if (InterlockedIncrement(&ring_total) >= ring_target) ring_done = 1;
        SetEvent(ring_events[(me + 1) % THREADS]);
    }
}

static int run_ring(int handoffs)
{
    HANDLE threads[THREADS];
    LARGE_INTEGER f, a, b;
    int i;
    ring_target = handoffs;
    for (i = 0; i < THREADS; i++) ring_events[i] = CreateEventW(NULL, FALSE, FALSE, NULL);
    for (i = 0; i < THREADS; i++) threads[i] = CreateThread(NULL, 0, ring_thread, (void *)(INT_PTR)i, 0, NULL);
    QueryPerformanceFrequency(&f);
    QueryPerformanceCounter(&a);
    SetEvent(ring_events[0]);
    WaitForMultipleObjects(THREADS, threads, TRUE, INFINITE);
    QueryPerformanceCounter(&b);
    printf("ring handoffs=%d ms=%.1f\n", handoffs, (b.QuadPart - a.QuadPart) * 1000.0 / f.QuadPart);
    return 0;
}

static HANDLE multi_events[THREADS], multi_ack;

static DWORD WINAPI multi_thread(void *arg)
{
    HANDLE objs[2] = { stop_event, multi_events[(int)(INT_PTR)arg] };
    while (WaitForMultipleObjects(2, objs, FALSE, INFINITE) == WAIT_OBJECT_0 + 1)
        SetEvent(multi_ack);
    return 0;
}

static int run_multi(int wakeups)
{
    HANDLE threads[THREADS];
    LARGE_INTEGER f, a, b;
    int i;
    stop_event = CreateEventW(NULL, TRUE, FALSE, NULL);
    multi_ack = CreateEventW(NULL, FALSE, FALSE, NULL);
    for (i = 0; i < THREADS; i++) multi_events[i] = CreateEventW(NULL, FALSE, FALSE, NULL);
    for (i = 0; i < THREADS; i++) threads[i] = CreateThread(NULL, 0, multi_thread, (void *)(INT_PTR)i, 0, NULL);
    Sleep(100);
    QueryPerformanceFrequency(&f);
    QueryPerformanceCounter(&a);
    for (i = 0; i < wakeups; i++)
    {
        SetEvent(multi_events[i % THREADS]);
        WaitForSingleObject(multi_ack, INFINITE);
    }
    QueryPerformanceCounter(&b);
    SetEvent(stop_event);
    WaitForMultipleObjects(THREADS, threads, TRUE, INFINITE);
    printf("multi wakeups=%d ms=%.1f\n", wakeups, (b.QuadPart - a.QuadPart) * 1000.0 / f.QuadPart);
    return 0;
}

#define EXIT_OBJS 63
#define EXIT_THREADS 100

static HANDLE exit_events[EXIT_OBJS];

static DWORD WINAPI exit_waiter(void *arg)
{
    (void)arg;
    WaitForMultipleObjectsEx(EXIT_OBJS, exit_events, FALSE, INFINITE, TRUE);
    return 0;
}

static int run_exit_child(void)
{
    int i;
    for (i = 0; i < EXIT_OBJS; i++) exit_events[i] = CreateEventW(NULL, TRUE, FALSE, NULL);
    for (i = 0; i < EXIT_THREADS; i++) CloseHandle(CreateThread(NULL, 0, exit_waiter, NULL, 0, NULL));
    Sleep(300);
    ExitProcess(0);
}

static int run_exit(int rounds)
{
    char self[MAX_PATH], cmd[MAX_PATH + 32];
    int i;
    GetModuleFileNameA(NULL, self, sizeof(self));
    snprintf(cmd, sizeof(cmd), "\"%s\" exit-child 1", self);
    for (i = 0; i < rounds; i++)
    {
        STARTUPINFOA si = { sizeof(si) };
        PROCESS_INFORMATION pi;
        if (!CreateProcessA(NULL, cmd, NULL, NULL, FALSE, 0, NULL, NULL, &si, &pi)) return 2;
        WaitForSingleObject(pi.hProcess, 30000);
        CloseHandle(pi.hThread);
        CloseHandle(pi.hProcess);
    }
    printf("exit rounds=%d\n", rounds);
    return 0;
}

static DWORD WINAPI abandon_mutex(void *mutex)
{
    WaitForSingleObject(mutex, INFINITE);
    return 0;  /* without ReleaseMutex() */
}

struct abandon_wait { HANDLE objs[2]; DWORD timeout, ret; BOOL alertable, owned; HANDLE mutex; };

static DWORD WINAPI abandon_waiter(void *arg)
{
    struct abandon_wait *wait = arg;
    wait->ret = WaitForMultipleObjectsEx(2, wait->objs, TRUE, wait->timeout, wait->alertable);
    wait->owned = ReleaseMutex(wait->mutex) && !ReleaseMutex(wait->mutex);
    return 0;
}

static int run_abandon(int timeout)
{
    static const char *const names[] = { "mutex first", "mutex last", "two mutexes", "other object not signalled" };
    int i, failed = 0;
    for (i = 0; i < 8; i++)
    {
        BOOL expect_timeout = (i % 4 == 3), alertable = (i >= 4), ok;
        struct abandon_wait wait = { .timeout = timeout, .alertable = alertable };
        HANDLE thread, mutex = CreateMutexW(NULL, FALSE, NULL);
        HANDLE other = i % 4 == 2 ? CreateMutexW(NULL, FALSE, NULL) : CreateEventW(NULL, TRUE, !expect_timeout, NULL);
        DWORD start;
        thread = CreateThread(NULL, 0, abandon_mutex, mutex, 0, NULL);
        WaitForSingleObject(thread, INFINITE);
        CloseHandle(thread);
        wait.mutex = mutex;
        wait.objs[i % 4 == 1] = mutex;
        wait.objs[i % 4 != 1] = other;
        start = GetTickCount();
        thread = CreateThread(NULL, 0, abandon_waiter, &wait, 0, NULL);
        if (WaitForSingleObject(thread, timeout + 3000))
        {
            printf("FAIL %s%s: the wait does not return\n", names[i % 4], alertable ? ", alertable" : "");
            ExitProcess(1);
        }
        ok = expect_timeout ? wait.ret == WAIT_TIMEOUT && !wait.owned : wait.ret == WAIT_ABANDONED_0 && wait.owned;
        printf("%s %s%s: %#lx after %lu ms\n", ok ? "ok" : "FAIL", names[i % 4], alertable ? ", alertable" : "",
               wait.ret, GetTickCount() - start);
        if (!ok) failed = 1;
        CloseHandle(thread);
        CloseHandle(mutex);
        CloseHandle(other);
    }
    return failed;
}

int main(int argc, char **argv)
{
    int n;
    setvbuf(stdout, NULL, _IONBF, 0);
    if (argc != 3 || (n = atoi(argv[2])) <= 0)
    {
        fprintf(stderr, "usage: msync-probe leak|ring|multi|exit|abandon <count>\n");
        return 2;
    }
    if (!strcmp(argv[1], "leak")) return run_leak(n);
    if (!strcmp(argv[1], "ring")) return run_ring(n);
    if (!strcmp(argv[1], "multi")) return run_multi(n);
    if (!strcmp(argv[1], "exit")) return run_exit(n);
    if (!strcmp(argv[1], "abandon")) return run_abandon(n);
    if (!strcmp(argv[1], "exit-child")) return run_exit_child();
    fprintf(stderr, "unknown mode %s\n", argv[1]);
    return 2;
}
