/* LGPL-2.1-or-later. Check for FEX 0006, i386 programs on the arm64 build: data pages while DEP is
 * turned off and on again. While it is off FEX may translate code from any readable page and write-protects
 * the page to see changes. Before 0006 it kept that protection when DEP was turned on, and the next write to
 * the page was an access violation.
 *   i686-w64-mingw32-gcc -O2 -Wall -Werror -o dep-toggle-probe.exe dep-toggle-probe.c
 * Run each mode under a time limit:
 *   write          DEP on, then write to the page, from the program and in a system call; also after code
 *                  that ends at the page before it has run, for which the decoder looks at the page
 *   reuse          release such pages, read-write and read-only, and allocate the addresses again as code,
 *                  which must still notice when it is changed, and as data
 *   race <rounds>  threads write to write-protected pages while DEP is turned on
 *   protect <rounds>  the same, with all threads writing to the same pages, which are made read-write once
 *                  more right after DEP is turned on
 *   guard          a guard page and a write-copy page keep their protection. Run it with and without
 *                  WINE_SIMULATE_WRITECOPY=1, with which Wine can't tell FEX's protection from the program's
 * Exit code 0 and "ok" on success. "reuse", and "guard" with that variable, pass without 0006 too: they guard
 * what 0006 adds. */
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define PAGE 0x1000
#define HOST_PAGE 0x4000
#define THREADS 6
#define PER_THREAD 16

static LONG (WINAPI *set_info)( HANDLE, ULONG, void *, ULONG );
static volatile ULONG_PTR expect_fault = -1;
static volatile LONG go, done;
static unsigned char *race_pages;
static BOOL protect;

static void fail( const char *what, ULONG_PTR a, ULONG_PTR b )
{
    printf( "FAILED %s %lx %lx\n", what, (unsigned long)a, (unsigned long)b );
    fflush( stdout );
    TerminateProcess( GetCurrentProcess(), 1 );
}

static LONG CALLBACK handler( EXCEPTION_POINTERS *ptrs )
{
    EXCEPTION_RECORD *rec = ptrs->ExceptionRecord;

    if (rec->ExceptionCode == STATUS_GUARD_PAGE_VIOLATION && expect_fault == STATUS_GUARD_PAGE_VIOLATION)
    {
        expect_fault = -1;
        return EXCEPTION_CONTINUE_EXECUTION;
    }
    if (rec->ExceptionCode != EXCEPTION_ACCESS_VIOLATION) return EXCEPTION_CONTINUE_SEARCH;
    if (rec->ExceptionInformation[0] != expect_fault)
        fail( "access violation (type, address)", rec->ExceptionInformation[0], rec->ExceptionInformation[1] );
    expect_fault = -1;
    if (rec->ExceptionInformation[0] == EXCEPTION_WRITE_FAULT) return EXCEPTION_CONTINUE_EXECUTION;
    ptrs->ContextRecord->Eip = *(DWORD *)ptrs->ContextRecord->Esp;  /* return to the caller */
    ptrs->ContextRecord->Esp += 4;
    ptrs->ContextRecord->Eax = 0;
    return EXCEPTION_CONTINUE_EXECUTION;
}

static void set_dep( BOOL on )
{
    ULONG flags = on ? 1 : 2;  /* MEM_EXECUTE_OPTION_DISABLE, _ENABLE */
    LONG status = set_info( GetCurrentProcess(), 0x22 /* ProcessExecuteFlags */, &flags, sizeof(flags) );

    if (status) fail( "NtSetInformationProcess", status, on );
}

static void put_code( unsigned char *p, int value )
{
    p[0] = 0xb8;  /* mov eax,value; ret */
    memcpy( p + 1, &value, 4 );
    p[5] = 0xc3;
}

static void run( unsigned char *p, int value )
{
    int ret = ((int (*)(void))p)();
    if (ret != value) fail( "code returned, expected", ret, value );
}

static void check_data( unsigned char *page, const char *what )
{
    static const int source = 0x1234567;
    SIZE_T size = 0;

    /* the system call first: it fails where a write of the program would only fault once */
    if (!ReadProcessMemory( GetCurrentProcess(), &source, page + 0x100, sizeof(source), &size ) ||
        size != sizeof(source) || memcmp( page + 0x100, &source, sizeof(source) ))
        fail( what, (ULONG_PTR)page, GetLastError() );
    *(volatile int *)(page + 0x200) = 1;
}

static unsigned char *alloc( void *addr, SIZE_T size, DWORD prot )
{
    unsigned char *p = VirtualAlloc( addr, size, MEM_RESERVE | MEM_COMMIT, prot );
    if (!p || (addr && p != addr)) fail( "VirtualAlloc", (ULONG_PTR)p, GetLastError() );
    return p;
}

static void test_write(void)
{
    unsigned char *p = alloc( NULL, 4 * PAGE, PAGE_READWRITE );
    unsigned char *q = alloc( NULL, 2 * PAGE, PAGE_READWRITE );
    ULONG_PTR raised[2] = { EXCEPTION_WRITE_FAULT };
    DWORD old;

    set_dep( FALSE );
    put_code( p + PAGE, 1 );
    put_code( p + 3 * PAGE, 2 );
    put_code( q, 3 );
    run( p + PAGE, 1 );
    run( p + 3 * PAGE, 2 );
    run( q, 3 );
    set_dep( TRUE );
    *(volatile int *)(q + 0x200) = 1;
    check_data( p + PAGE, "write in a system call" );
    check_data( p + 3 * PAGE, "write in a system call" );

    /* code up to the end of the page before */
    put_code( p + PAGE - 6, 4 );
    if (!VirtualProtect( p, PAGE, PAGE_EXECUTE_READ, &old )) fail( "VirtualProtect", GetLastError(), 0 );
    run( p + PAGE - 6, 4 );
    check_data( p + PAGE, "write next to code" );
    put_code( p + 3 * PAGE - 6, 5 );
    if (!VirtualProtect( p + 2 * PAGE, PAGE, PAGE_EXECUTE_READWRITE, &old )) fail( "VirtualProtect", GetLastError(), 0 );
    run( p + 3 * PAGE - 6, 5 );
    check_data( p + 3 * PAGE, "write next to writable code" );

    /* It is data and does not run. Neither that fault nor one the program raises itself is retried. */
    expect_fault = EXCEPTION_EXECUTE_FAULT;
    ((int (*)(void))(p + PAGE))();
    if (expect_fault != -1) fail( "data ran with DEP on", 0, 0 );
    raised[1] = (ULONG_PTR)p + PAGE;
    expect_fault = EXCEPTION_WRITE_FAULT;
    RaiseException( EXCEPTION_ACCESS_VIOLATION, 0, 2, raised );
    if (expect_fault != -1) fail( "raised exception got lost", 0, 0 );
}

static void test_reuse(void)
{
    unsigned char *p[4];
    DWORD old;
    int i;

    set_dep( FALSE );
    for (i = 0; i < 4; i++)
    {
        p[i] = alloc( NULL, PAGE, PAGE_READWRITE );
        put_code( p[i], i );
        if (i & 1 && !VirtualProtect( p[i], PAGE, PAGE_READONLY, &old )) fail( "VirtualProtect", GetLastError(), 0 );
        run( p[i], i );
    }
    set_dep( TRUE );
    for (i = 0; i < 4; i++) if (!VirtualFree( p[i], 0, MEM_RELEASE )) fail( "VirtualFree", GetLastError(), 0 );
    for (i = 0; i < 2; i++)
    {
        int n;
        alloc( p[i], PAGE, PAGE_EXECUTE_READWRITE );
        for (n = 0; n < 20; n++)
        {
            put_code( p[i], 100 + n );
            run( p[i], 100 + n );
        }
    }
    for (i = 2; i < 4; i++) check_data( alloc( p[i], PAGE, PAGE_READWRITE ), "write to reused data" );
}

static void check_prot( void *page, DWORD prot, const char *what )
{
    MEMORY_BASIC_INFORMATION info;
    if (!VirtualQuery( page, &info, sizeof(info) ) || info.Protect != prot) fail( what, info.Protect, prot );
}

static void test_guard(void)
{
    /* parts of 16 KB, a host page: code, a guard page next to it, space, a guard page, space */
    unsigned char *p = alloc( NULL, 5 * HOST_PAGE, PAGE_READWRITE ), *view;
    HANDLE section = CreateFileMappingW( INVALID_HANDLE_VALUE, NULL, PAGE_READWRITE, 0, PAGE, NULL );
    /* there FEX replaces the protection of the page next to the code when it protects it */
    int i, first = GetEnvironmentVariableA( "WINE_SIMULATE_WRITECOPY", NULL, 0 ) ? 3 : 1;
    DWORD old;

    if (!(view = MapViewOfFile( section, FILE_MAP_ALL_ACCESS, 0, 0, 0 ))) fail( "MapViewOfFile", GetLastError(), 0 );
    if (!VirtualProtect( view, PAGE, PAGE_WRITECOPY, &old )) fail( "VirtualProtect", GetLastError(), 0 );
    for (i = first; i < 4; i += 2)
        if (!VirtualProtect( p + i * HOST_PAGE, HOST_PAGE, PAGE_READWRITE | PAGE_GUARD, &old ))
            fail( "VirtualProtect", GetLastError(), 0 );
    put_code( p + HOST_PAGE - 6, 1 );
    set_dep( FALSE );
    run( p + HOST_PAGE - 6, 1 );  /* the decoder looks at the next page and has it write-protected */
    set_dep( TRUE );
    for (i = first; i < 4; i += 2)
    {
        check_prot( p + i * HOST_PAGE, PAGE_READWRITE | PAGE_GUARD, "protection of the guard page" );
        expect_fault = STATUS_GUARD_PAGE_VIOLATION;
        *(volatile int *)(p + i * HOST_PAGE + 0x200) = 1;
        if (expect_fault != -1) fail( "no guard fault", i, 0 );
        check_data( p + i * HOST_PAGE, "write to the former guard page" );
    }
    check_prot( view, PAGE_WRITECOPY, "protection of the write-copy page" );
}

static DWORD WINAPI writer( void *arg )
{
    unsigned char *pages = race_pages + (protect ? 0 : (ULONG_PTR)arg * PER_THREAD * PAGE);
    int count = protect ? THREADS * PER_THREAD : PER_THREAD;
    LONG round = 0;
    int i;

    for (;;)
    {
        while (go == round) YieldProcessor();
        round = go;
        for (i = 0; i < count; i++) ((volatile LONG *)(pages + i * PAGE + 0x200))[(ULONG_PTR)arg] = round;
        InterlockedIncrement( &done );
    }
    return 0;
}

static void test_race( int rounds )
{
    int i, n, round;
    DWORD old;

    race_pages = alloc( NULL, THREADS * PER_THREAD * PAGE, PAGE_READWRITE );
    for (i = 0; i < THREADS * PER_THREAD; i++) put_code( race_pages + i * PAGE, i );
    for (i = 0; i < THREADS; i++) CloseHandle( CreateThread( NULL, 0, writer, (void *)(ULONG_PTR)i, 0, NULL ));
    for (round = 1; round <= rounds; round++)
    {
        set_dep( FALSE );
        for (i = 0; i < THREADS * PER_THREAD; i++) run( race_pages + i * PAGE, i );
        done = 0;
        InterlockedExchange( &go, round );
        for (i = 0; i < round % 64 * 50; i++) YieldProcessor();
        set_dep( TRUE );
        if (protect && !VirtualProtect( race_pages, THREADS * PER_THREAD * PAGE, PAGE_READWRITE, &old ))
            fail( "VirtualProtect", GetLastError(), 0 );
        while (done < THREADS) SwitchToThread();
        for (i = 0; i < THREADS * PER_THREAD; i++)
            for (n = protect ? 0 : i / PER_THREAD; n < (protect ? THREADS : i / PER_THREAD + 1); n++)
                if (((LONG *)(race_pages + i * PAGE + 0x200))[n] != round) fail( "write lost in round", round, i );
    }
}

int main( int argc, char **argv )
{
    set_info = (void *)GetProcAddress( GetModuleHandleA( "ntdll.dll" ), "NtSetInformationProcess" );
    AddVectoredExceptionHandler( 1, handler );
    if (argc == 2 && !strcmp( argv[1], "write" )) test_write();
    else if (argc == 2 && !strcmp( argv[1], "reuse" )) test_reuse();
    else if (argc == 3 && !strcmp( argv[1], "race" )) test_race( atoi( argv[2] ));
    else if (argc == 3 && !strcmp( argv[1], "protect" )) { protect = TRUE; test_race( atoi( argv[2] )); }
    else if (argc == 2 && !strcmp( argv[1], "guard" )) test_guard();
    else return 2;
    puts( "ok" );
    return 0;
}
