/* LGPL-2.1-or-later. Check for 0496: a thread stopped while it maps a page of msync objects.
 * A process maps a page when it first uses an object on it, with a lock held while it asks wineserver
 * for the page. Before 0496 a thread could be suspended or terminated there and keep the lock; the next
 * thread that needed another page then waited for ever, or was aborted.
 *   suspend    suspend a thread that keeps using objects on new pages, read its context, use an object
 *              on a new page here, resume it
 *   terminate  terminate such a thread, then use an object on a new page here
 * "ok" and exit code 0 on success; a deadlock is reported after 20 seconds with exit code 1. When the
 * lock's owner is gone macOS may kill the process instead.
 *   x86_64-w64-mingw32-gcc -O2 -Wall -Werror -o msync-suspend-probe64.exe msync-suspend-probe.c
 *   i686-w64-mingw32-gcc -O2 -Wall -Werror -o msync-suspend-probe32.exe msync-suspend-probe.c
 * Run it with WINEMSYNC=1; without msync it tests nothing. */
#include <windows.h>
#include <stdio.h>
#include <string.h>

#define PER_PAGE 1024  /* 16 KB, 16 bytes for each object */
#define PAGES 64

static HANDLE events[PAGES];  /* one on each page */
static volatile LONG next_page, stops;

static BOOL use_new_page(void)
{
    LONG page = InterlockedIncrement( &next_page ) - 1;

    if (page >= PAGES) return FALSE;
    SetEvent( events[page] );
    return TRUE;
}

static DWORD WINAPI worker( void *arg )
{
    while (use_new_page()) {}
    Sleep( INFINITE );  /* do not get terminated while exiting: that can leave the loader lock held */
    return 0;
}

static DWORD WINAPI watchdog( void *arg )
{
    Sleep( 20000 );
    printf( "FAILED deadlock after %ld stops, page %ld\n", stops, next_page );
    fflush( stdout );
    TerminateProcess( GetCurrentProcess(), 1 );
    return 0;
}

int main( int argc, char **argv )
{
    BOOL terminate = argc == 2 && !strcmp( argv[1], "terminate" );
    HANDLE thread = NULL;
    CONTEXT context;
    int i;

    if (!terminate && (argc != 2 || strcmp( argv[1], "suspend" ))) return 2;
    for (i = 0; i < PAGES * PER_PAGE; i++)
    {
        HANDLE event = CreateEventW( NULL, TRUE, FALSE, NULL );
        if (!event) return 2;
        if (i % PER_PAGE) continue;
        events[i / PER_PAGE] = event;
        /* Fails, but ntdll now knows the object of the handle: the first use below makes no server call,
         * at the end of which the thread would always be suspended. */
        ReleaseSemaphore( event, 1, NULL );
    }
    CloseHandle( CreateThread( NULL, 0, watchdog, NULL, 0, NULL ));

    for (;;)
    {
        LONG page = next_page;

        if (page >= PAGES) break;
        if (!thread) thread = CreateThread( NULL, 0, worker, NULL, 0, NULL );
        while (next_page == page) YieldProcessor();  /* it is running */
        for (i = 0; i < stops % 16 * 20; i++) YieldProcessor();
        if (terminate)
        {
            TerminateThread( thread, 0 );
            WaitForSingleObject( thread, INFINITE );
            CloseHandle( thread );
            thread = NULL;
        }
        else
        {
            SuspendThread( thread );
            context.ContextFlags = CONTEXT_CONTROL;
            GetThreadContext( thread, &context );  /* waits until it is suspended */
        }
        use_new_page();
        if (thread) ResumeThread( thread );
        InterlockedIncrement( &stops );
    }
    printf( "%ld stops\nok\n", stops );
    return stops < 10;  /* too few to say anything */
}
