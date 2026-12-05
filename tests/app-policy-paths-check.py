#!/usr/bin/env python3
"""Compile the patched image path table lookup against a deterministic registry stub.

Checks runeon_app_policy_paths_lookup() and the Unix-side
runeon_app_policy_paths_query() from include/wine/runeon_app_policy.h: the three
entry states (an entry that lists the policy, one that does not or is empty, no
entry), whole-path matching that ignores ASCII case only, a same-name image in
another directory, non-ASCII paths, malformed entries and tables, duplicate
entries, buffer growth and the size limit. It does not start Wine, does not
check that each module calls the lookup before its AppDefaults read (review the
patch for that), does not check the PE-side registry read, and does not touch a
prefix. Temporary C source and executable are removed when the check finishes.

usage: app-policy-paths-check.py SOURCE_ROOT
"""
from pathlib import Path
import subprocess
import sys
import tempfile

HARNESS = r'''
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define WINE_UNIX_LIB 1
typedef uint16_t WCHAR;
typedef uint32_t DWORD;
typedef uint32_t NTSTATUS;
typedef void *HANDLE;
typedef struct { uint16_t Length, MaximumLength; WCHAR *Buffer; } UNICODE_STRING;
typedef struct { DWORD TitleIndex, Type, DataLength; unsigned char Data[1]; } KEY_VALUE_PARTIAL_INFORMATION;
#define STATUS_SUCCESS 0
#define STATUS_NO_MEMORY 0xC0000017
#define STATUS_BUFFER_OVERFLOW 0x80000005
#define STATUS_OBJECT_NAME_NOT_FOUND 0xC0000034
#define REG_SZ 1
#define REG_MULTI_SZ 7
#define KeyValuePartialInformation 2
static int has_value, value_type, queries;
static unsigned char value[2 * 1024 * 1024 + 64];
static DWORD value_len;
static NTSTATUS NtQueryValueKey(HANDLE key, const UNICODE_STRING *name, int cls, void *buf, DWORD len, DWORD *res)
{
    KEY_VALUE_PARTIAL_INFORMATION *info = buf;
    DWORD need = offsetof(KEY_VALUE_PARTIAL_INFORMATION, Data) + value_len;
    queries++;
    if (name->Length != 10 || memcmp(name->Buffer, (const WCHAR[]){'P','a','t','h','s'}, 10))
        return STATUS_OBJECT_NAME_NOT_FOUND;
    if (!has_value) return STATUS_OBJECT_NAME_NOT_FOUND;
    *res = need;
    if (len < need) return STATUS_BUFFER_OVERFLOW;
    info->TitleIndex = 0; info->Type = value_type; info->DataLength = value_len;
    memcpy(info->Data, value, value_len);
    return STATUS_SUCCESS;
}
/* UTF-8 to UTF-16 for the BMP, enough for the paths below. */
static unsigned int widen(WCHAR *out, const char *in)
{
    const unsigned char *p = (const unsigned char *)in;
    unsigned int n = 0;
    while (*p)
    {
        if (*p < 0x80) out[n++] = *p++;
        else if ((*p & 0xe0) == 0xc0) { out[n++] = ((p[0] & 0x1f) << 6) | (p[1] & 0x3f); p += 2; }
        else { out[n++] = ((p[0] & 0x0f) << 12) | ((p[1] & 0x3f) << 6) | (p[2] & 0x3f); p += 3; }
    }
    out[n] = 0;
    return n;
}
/* Build a REG_MULTI_SZ from '|'-separated entries: "a|b" -> "a\0b\0\0". */
static void set_table(const char *entries)
{
    WCHAR *w = (WCHAR *)value; unsigned int n = 0;
    char part[4096];
    const char *p = entries;
    while (*p)
    {
        const char *bar = strchr(p, '|');
        size_t len = bar ? (size_t)(bar - p) : strlen(p);
        memcpy(part, p, len); part[len] = 0;
        n += widen(w + n, part) + 1;
        p += len + (bar ? 1 : 0);
    }
    w[n++] = 0;
    has_value = 1; value_type = REG_MULTI_SZ; value_len = n * 2;
}
'''

MAIN = r'''
static int failures;
static void check(const char *name, const char *exe, const char *policy, int want)
{
    WCHAR path[512], pol[64];
    UNICODE_STRING image;
    unsigned int n = widen(path, exe);
    int got;
    widen(pol, policy);
    image.Length = n * 2; image.MaximumLength = image.Length + 2; image.Buffer = path;
    got = runeon_app_policy_paths_query((HANDLE)1, &image, pol);
    if (got != want) { printf("FAIL %s: want %d got %d\n", name, want, got); failures++; }
    else printf("pass %s\n", name);
}
int main(void)
{
    const char *a = "C:\\Games\\A\\Game.exe", *b = "L:\\SteamLibrary\\common\\B\\Game.exe";

    has_value = 0;
    check("no table: legacy decides", a, "Q", -1);
    set_table("L:\\SteamLibrary\\common\\B\\Game.exe=Q,R");
    check("B listed policy", b, "Q", 1);
    check("B second listed policy", b, "R", 1);
    check("B unlisted policy is off, legacy not consulted", b, "P", 0);
    check("same name in another directory: legacy decides", a, "Q", -1);
    check("ASCII case is ignored", "l:\\STEAMLIBRARY\\Common\\b\\GAME.EXE", "Q", 1);
    check("policy names ignore ASCII case", b, "q", 1);
    check("prefix of the path is not the image", "L:\\SteamLibrary\\common\\B\\Game.ex", "Q", -1);
    check("longer path is not the image", "L:\\SteamLibrary\\common\\B\\Game.exe2", "Q", -1);
    check("directory itself is not the image", "L:\\SteamLibrary\\common\\B", "Q", -1);
    check("Z: alias of the same file is another path", "Z:\\Volumes\\Ext\\SteamLibrary\\common\\B\\Game.exe", "Q", -1);
    set_table("L:\\SteamLibrary\\common\\B\\Game.exe=QQ,RQ");
    check("whole names only", b, "Q", 0);
    set_table("L:\\SteamLibrary\\common\\B\\Game.exe=");
    check("empty list turns every policy off", b, "Q", 0);
    check("empty list leaves other images alone", a, "Q", -1);
    set_table("L:\\SteamLibrary\\common\\B\\Game.exe=,Q,");
    check("empty list items are skipped", b, "Q", 1);
    set_table("C:\\\xe6\xb8\xb8\xe6\x88\x8f\\\xe4\xb8\xad\xe6\x96\x87\\Game.exe=Q");
    check("non-ASCII path matches exactly", "C:\\\xe6\xb8\xb8\xe6\x88\x8f\\\xe4\xb8\xad\xe6\x96\x87\\Game.exe", "Q", 1);
    set_table("C:\\\xc3\x84"
        "pfel\\Game.exe=Q");
    check("non-ASCII case is not folded", "C:\\\xc3\xa4"
        "pfel\\Game.exe", "Q", -1);
    set_table("C:\\Games\\A\\Game.exe=Q|c:\\games\\a\\game.exe=Q");
    check("two entries for one image: empty list", a, "Q", 0);
    set_table("bogus|C:/Games/A/Game.exe=Q|C:\\Games\\A\\Game.exe=Q=R|C:\\Games\\A\\=Q|Game.exe=Q|\\\\server\\s\\Game.exe=Q|C:\\Games\\A\\Game.exe=Q");
    check("malformed entries do not hide a later one", a, "Q", 1);
    set_table("bogus|C:/Games/A/Game.exe=Q|C:\\Games\\A\\Game.exe=Q=R|1:\\Games\\A\\Game.exe=Q|C:Games\\A\\Game.exe=Q");
    check("malformed entries are not entries", a, "Q", -1);
    set_table("C:\\Games\\A\\Game.exe=Q");
    value_len -= 1;
    check("odd byte length rejects the table", a, "Q", -1);
    set_table("C:\\Games\\A\\Game.exe=Q");
    value_len -= 4;
    check("missing terminator rejects the table", a, "Q", -1);
    set_table("C:\\Games\\A\\Game.exe=Q");
    value_type = REG_SZ;
    check("wrong type rejects the table", a, "Q", -1);
    set_table("");
    value_len = 2;
    check("empty table: legacy decides", a, "Q", -1);
    set_table("C:\\Games\\A\\Game.exe=Q");
    value_len = 0;
    check("zero-length value: legacy decides", a, "Q", -1);
    {
        /* entries before the match make the value need a grown buffer */
        static char big[700 * 1024];
        size_t n = 0;
        while (n < 200 * 1024) n += (size_t)snprintf(big + n, sizeof(big) - n, "C:\\Other\\%06zu\\Game.exe=P|", n);
        strcpy(big + n, "C:\\Games\\A\\Game.exe=Q");
        set_table(big);
        queries = 0;
        check("table larger than the first buffer", a, "Q", 1);
        if (queries < 2) { printf("FAIL buffer did not grow\n"); failures++; }
        while (n < 600 * 1024) n += (size_t)snprintf(big + n, sizeof(big) - n, "C:\\Other\\%07zu\\Game.exe=P|", n);
        strcpy(big + n, "C:\\Games\\A\\Game.exe=Q");
        set_table(big);
        check("table above 1 MiB is ignored", a, "Q", -1);
    }
    if (failures) { printf("%d failure(s)\n", failures); return 1; }
    return 0;
}
'''


def main():
    if len(sys.argv) != 2:
        raise SystemExit(f'usage: {sys.argv[0]} SOURCE_ROOT')
    header = Path(sys.argv[1]).resolve(strict=True) / 'include/wine/runeon_app_policy.h'
    source = header.read_text(encoding='utf-8')
    if '#define RUNEON_APP_POLICY_PATHS_PROTOCOL "runeon-app-policy-paths-1"' not in source:
        raise SystemExit('image path table protocol marker missing')
    with tempfile.TemporaryDirectory(prefix='app-policy-paths-check-') as tmp:
        c = Path(tmp) / 'check.c'
        binary = Path(tmp) / 'check'
        c.write_text(HARNESS + source + MAIN, encoding='utf-8')
        subprocess.run(['cc', '-std=gnu11', '-Wall', '-Werror', '-Wno-unused-function',
                        str(c), '-o', str(binary)], check=True)
        result = subprocess.run([str(binary)], text=True, capture_output=True)
    print(result.stdout, end='')
    if result.returncode:
        raise SystemExit('image path table check failed')
    print('image path table checks passed')


if __name__ == '__main__':
    main()
