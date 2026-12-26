/* LGPL-2.1-or-later. Check for 0488, arm64 build only: a thread that is suspended
 * while it runs macOS code a PE module called directly (as D3DMetal calls Metal)
 * goes on there. Without 0488 it is sent to the x64 emulator, and with FEX the program
 * crashes or hangs.
 *   clang -arch arm64 -shared -O2 -Wall -Werror -o hostcode.so suspend-host-code-probe.c
 *   arm64ec-w64-mingw32-clang -O2 -Wall -Werror -o suspend-host-code.exe suspend-host-code-probe.c -lntdll
 * Put both in one directory and run "suspend-host-code.exe CASE" once for each case,
 * under a time limit:
 *   spin       suspend and resume a thread in a loop of the library
 *   sleep      the same while it sleeps in a system call of macOS
 *   write      as spin, and write the context that was read back unchanged
 *   move       set another Rip while the thread is in the library: it goes there
 * spin and write also check the registers that an x64 context has no room for.
 * Exit code 0 and "ok" on success. It does not cover D3DMetal itself, nor a program
 * that changes other registers but not Rip. */
#ifndef _WIN32

#include <stdint.h>
#include <time.h>

/* x13, x14, x23, x24, x28 and v16 to v31 keep their values until *stop is set */
static int spin( volatile int *stop )
{
    uint64_t bad;

    __asm__ volatile( ".irp n,13,14,23,24,28\n\tmov x\\n, #\\n\n\t.endr\n\t"
                      ".irp n,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31\n\tmovi v\\n\\().16b, #\\n\n\t.endr\n"
                      "1:\tldr w9, [%1]\n\tcbz w9, 1b\n\t"
                      "mov %0, xzr\n\t.irp n,13,14,23,24,28\n\t"
                      "sub x9, x\\n, #\\n\n\torr %0, %0, x9\n\t.endr\n\t"
                      ".irp n,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31\n\t"
                      "movi v0.16b, #\\n\n\teor v0.16b, v0.16b, v\\n\\().16b\n\tumaxv b0, v0.16b\n\t"
                      "fmov w9, s0\n\torr %0, %0, x9\n\t.endr"
                      : "=&r" (bad) : "r" (stop)
                      : "x9", "x13", "x14", "x23", "x24", "x28", "cc", "memory", "v0", "v16", "v17", "v18", "v19",
                        "v20", "v21", "v22", "v23", "v24", "v25", "v26", "v27", "v28", "v29", "v30", "v31" );
    return bad ? 2 : 1;
}

static int sleeping( volatile int *stop )
{
    struct timespec ts = { 0, 5000000 };

    while (!*stop) nanosleep( &ts, NULL );
    return 1;
}

__attribute__((visibility("default"))) void * const __wine_unix_call_funcs[] = { spin, sleeping };

#else

#include <windows.h>
#include <stdio.h>
#include <string.h>

struct unicode_string { USHORT len, max; WCHAR *buffer; };
NTSYSAPI LONG NTAPI NtQueryVirtualMemory( HANDLE, const void *, int, void *, SIZE_T, SIZE_T * );
#define MemoryWineLoadUnixLibByName 1002

static void *host_func;
static volatile int stop, entered;

/* a plain call: the compiler's own would take the address for x64 code */
static int call_host( void *func, volatile int *arg )
{
    register void *x0 __asm__("x0") = (void *)arg;
    register void *x9 __asm__("x9") = func;

    __asm__ volatile( "blr x9" : "+r" (x0), "+r" (x9) : : "x1", "x2", "x3", "x4", "x5", "x6", "x7", "x8", "x10", "x11",
                      "x12", "x15", "x16", "x17", "x30", "cc", "memory", "v0", "v1", "v2", "v3", "v4", "v5", "v6", "v7" );
    return (int)(INT_PTR)x0;
}

static DWORD WINAPI worker( void *arg )
{
    entered = 1;
    return call_host( host_func, &stop );
}

static void moved(void)
{
    ExitThread( 77 );
}

static int fail( const char *what )
{
    printf( "FAIL %s, error %lu\n", what, GetLastError() );
    return 1;
}

int main( int argc, char **argv )
{
    static WCHAR path[MAX_PATH + 16] = L"\\??\\";
    const char *name = argc > 1 ? argv[1] : "";
    BOOL move = !strcmp( name, "move" ), write = !strcmp( name, "write" );
    struct unicode_string str;
    UINT64 lib[2];  /* handle and call table */
    DWORD i, code, inside = 0, rounds = move ? 1 : 3000;
    CONTEXT ctx;
    HANDLE thread;

    setvbuf( stdout, NULL, _IONBF, 0 );
    if (!move && !write && strcmp( name, "spin" ) && strcmp( name, "sleep" )) return fail( "usage: spin|sleep|write|move" );
    GetModuleFileNameW( NULL, path + 4, MAX_PATH );
    wcscpy( wcsrchr( path, '\\' ) + 1, L"hostcode.so" );
    str.buffer = path;
    str.len = wcslen( path ) * sizeof(WCHAR);
    str.max = str.len + sizeof(WCHAR);
    if (NtQueryVirtualMemory( GetCurrentProcess(), &str, MemoryWineLoadUnixLibByName, lib, sizeof(lib), NULL ))
        return fail( "hostcode.so did not load" );
    host_func = ((void **)(ULONG_PTR)lib[1])[!strcmp( name, "sleep" )];

    if (!(thread = CreateThread( NULL, 0, worker, NULL, 0, NULL ))) return fail( "CreateThread" );
    while (!entered) Sleep( 1 );
    Sleep( 50 );
    for (i = 0; i < rounds; i++)
    {
        if (SuspendThread( thread ) == ~0u) return fail( "SuspendThread" );
        ctx.ContextFlags = CONTEXT_FULL;
        if (!GetThreadContext( thread, &ctx )) return fail( "GetThreadContext" );
        if (ctx.Rip - (ULONG_PTR)host_func < 0x1000) inside++;
        if (move)
        {
            ctx.Rip = (ULONG_PTR)moved;
            ctx.Rsp = (ctx.Rsp - 0x1000) & ~15;  /* moved() is ARM64EC code */
        }
        if ((move || write) && !SetThreadContext( thread, &ctx )) return fail( "SetThreadContext" );
        if (ResumeThread( thread ) == ~0u) return fail( "ResumeThread" );
        YieldProcessor();
        if (WaitForSingleObject( thread, move ? 5000 : 0 ) != (move ? WAIT_OBJECT_0 : WAIT_TIMEOUT))
            return fail( "the thread did not go on where it should" );
    }
    stop = 1;
    if (WaitForSingleObject( thread, 5000 )) return fail( "the thread did not end" );
    GetExitCodeThread( thread, &code );
    printf( "%s: %lu suspends, %lu with Rip in the library, thread result %lu\n", name, rounds, inside, code );
    if (code == 2) return fail( "registers changed" );
    if (code != (move ? 77 : 1) || (strcmp( name, "sleep" ) && inside != rounds)) return fail( "wrong result" );
    printf( "ok\n" );
    return 0;
}

#endif
