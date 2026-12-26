#!/usr/bin/env python3
"""Compile the patched CrossArchitecture directory list against a registry stub.

Checks how is_crossarchitecture_route() in dlls/ntdll/loader.c reads the list:
value type, length and terminator, entry format, directory boundary, case, a value
that grows while it is read, and the size limit. It does not start Wine or load an
emulator. Temporary files are removed when the check finishes.

usage: emulator-route-check.py SOURCE_ROOT
"""
from pathlib import Path
import subprocess
import sys
import tempfile

HARNESS = r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned short WCHAR; typedef unsigned int ULONG; typedef int NTSTATUS, BOOL; typedef void *HANDLE;
#define TRUE 1
#define FALSE 0
typedef struct { unsigned short Length, MaximumLength; WCHAR *Buffer; } UNICODE_STRING;
typedef struct { ULONG TitleIndex, Type, DataLength; unsigned char Data[1]; } KEY_VALUE_PARTIAL_INFORMATION;
typedef struct { const UNICODE_STRING *name; } OBJECT_ATTRIBUTES;
#define RTL_CONSTANT_STRING(s) { sizeof(s) - 2, sizeof(s), (WCHAR *)s }
#define InitializeObjectAttributes(a,n,f,r,s) ((a)->name = (n))
#define KEY_READ 0
#define REG_SZ 1
#define REG_MULTI_SZ 7
#define KeyValuePartialInformation 2
#define STATUS_BUFFER_OVERFLOW ((NTSTATUS)0x80000005)
#define STATUS_BUFFER_TOO_SMALL ((NTSTATUS)0xC0000023)
#define STATUS_OBJECT_NAME_NOT_FOUND ((NTSTATUS)0xC0000034)
#define WARN(...) ((void)0)
#define TRACE(...) ((void)0)
static struct { UNICODE_STRING ImagePathName; } params;
static struct { void *ProcessParameters; } peb;
static struct { void *Peb; } teb;
#define NtCurrentTeb() (&(struct { struct { typeof(params) *ProcessParameters; } *Peb; }){ (void *)&peb })
static WCHAR value[600000]; static ULONG value_size, value_type; static int has_value, grow, blocks;
static NTSTATUS RtlOpenCurrentUser( int access, HANDLE *key ) { *key = 0; return 0; }
static NTSTATUS NtOpenKey( HANDLE *key, int access, OBJECT_ATTRIBUTES *attr ) { *key = 0; return 0; }
static NTSTATUS NtClose( HANDLE key ) { return 0; }
static HANDLE GetProcessHeap(void) { return 0; }
static void *RtlAllocateHeap( HANDLE heap, int flags, ULONG size ) { blocks++; return malloc( size ); }
static int RtlFreeHeap( HANDLE heap, int flags, void *ptr ) { if (ptr) blocks--; free( ptr ); return 1; }
static NTSTATUS NtQueryValueKey( HANDLE key, const UNICODE_STRING *name, int class, void *out, ULONG size, ULONG *ret )
{
    KEY_VALUE_PARTIAL_INFORMATION *info = out;
    ULONG need = 12 + value_size;
    if (!has_value) return STATUS_OBJECT_NAME_NOT_FOUND;
    *ret = need;
    if (size < need) { if (grow) { grow = 0; value_size += 2; } return size < 12 ? STATUS_BUFFER_TOO_SMALL : STATUS_BUFFER_OVERFLOW; }
    info->TitleIndex = 0; info->Type = value_type; info->DataLength = value_size;
    memcpy( info->Data, value, value_size );
    return 0;
}
static size_t len16( const WCHAR *s ) { size_t n = 0; while (s[n]) n++; return n; }
static const WCHAR *chr16( const WCHAR *s, WCHAR c ) { for (; *s; s++) if (*s == c) return s; return NULL; }
static WCHAR low( WCHAR c ) { return c >= 'A' && c <= 'Z' ? c + 32 : c; }
static int cmp16( const WCHAR *a, const WCHAR *b, size_t n ) { for (; n; n--, a++, b++) if (low(*a) != low(*b)) return 1; return 0; }
#define _wcsnicmp cmp16
@SOURCE@
/* '|' in a list stands for the null between entries; the final null is separate */
static int route( const char *image, const char *list, int final_null, ULONG type )
{
    static WCHAR path[600];
    size_t i, n = strlen( list );
    int ret;
    for (i = 0; image[i]; i++) path[i] = image[i];
    params.ImagePathName.Buffer = path; params.ImagePathName.Length = i * 2;
    path[i] = 'x';  /* the image path need not end with a null */
    for (i = 0; i < n; i++) value[i] = list[i] == '|' ? 0 : list[i];
    if (final_null) value[n++] = 0;
    value_size = n * 2; value_type = type; has_value = 1;
    ret = is_crossarchitecture_route();
    assert( !blocks );
    return ret;
}
#define YES(i,l) assert( route( i, l, 1, REG_MULTI_SZ ) )
#define NO(i,l) assert( !route( i, l, 1, REG_MULTI_SZ ) )
int main(void)
{
    const char *game = "C:\\Games\\Alpha\\bin\\a.exe";
    peb.ProcessParameters = &params;
    assert( !is_crossarchitecture_route() );
    YES( game, "C:\\Games\\Alpha|" ); YES( game, "c:\\gAMES\\alpha|" ); YES( game, "D:\\x|C:\\Games\\Alpha\\bin|" );
    NO( game, "" ); NO( game, "|" ); NO( game, "D:\\x|" );
    NO( "C:\\Games\\Alpha2\\a.exe", "C:\\Games\\Alpha|" ); NO( "C:\\Games\\Alpha", "C:\\Games\\Alpha|" );
    NO( game, "C:\\|" ); NO( game, "C:|" ); NO( game, "Games|" ); NO( game, "C:\\Games\\Alpha\\|" ); NO( game, "C:\\Games/Alpha|" );
    NO( game, "C:\\Games\\Alpha=apple|" );
    YES( game, "bad|C:\\Games\\Alpha\\|C:\\Games\\Alpha|" );
    NO( game, "|C:\\Games\\Alpha|" );  /* an empty entry ends the list */
    assert( !route( game, "C:\\Games\\Alpha", 0, REG_MULTI_SZ ) );
    assert( !route( game, "C:\\Games\\Alpha|", 1, REG_SZ ) );
    grow = 1; YES( game, "C:\\Games\\Alpha|" ); assert( !grow );
    value_size = 600000 * 2; value_type = REG_MULTI_SZ; assert( !is_crossarchitecture_route() ); assert( !blocks );
    value_size = 0; assert( !is_crossarchitecture_route() );
    value_size = 5; assert( !is_crossarchitecture_route() ); assert( !blocks );
    puts( "emulator route checks passed" );
    return 0;
}
'''


def main() -> int:
    source = (Path(sys.argv[1]) / "dlls/ntdll/loader.c").read_text(encoding="utf-8", errors="surrogateescape")
    limit = source[source.index("#define EMULATOR_ROUTES_MAX_SIZE"):].split("\n", 1)[0]
    start = source.index("static BOOL is_crossarchitecture_route(void)")
    body = source[start:source.index("\n}\n", start) + 3]
    # the C library's own work on 32-bit characters and are poisoned with -fshort-wchar
    body = body.replace("wcslen(", "len16(").replace("wcschr(", "chr16(")
    with tempfile.TemporaryDirectory(prefix="runeon-emulator-route-") as directory:
        code, program = Path(directory, "check.c"), Path(directory, "check")
        code.write_text(HARNESS.replace("@SOURCE@", limit + "\n" + body))
        subprocess.run(["cc", "-fshort-wchar", "-fsanitize=address,undefined", "-w", "-o", str(program), str(code)], check=True)
        subprocess.run([str(program)], check=True, timeout=60)
    return 0


if __name__ == "__main__":
    sys.exit(main())
