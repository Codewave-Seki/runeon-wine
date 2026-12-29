#!/usr/bin/env python3
"""Compile the patched mscoree subfolder search against a stub file system (0494).

use_program_subfolders(), find_program_subfolders(),
init_program_subfolders() and program_subfolders_search_hook_fn() are taken from the patched dlls/mscoree
and built with the system compiler, AddressSanitizer and
UndefinedBehaviorSanitizer. Cases: the path table decides before AppDefaults,
where only a REG_DWORD of four bytes and the value 1 turns the policy on, and
a REG_EXPAND_SZ is not expanded into the buffer; the policy off leaves the list NULL and
opens no folder; folders of two levels that hold a .dll are listed by name,
whatever order the file system gives; empty folders, folders without a .dll,
files, a third level, reparse points and folders whose search pattern does
not fit MAX_PATH are left out; of more than 64 folders the first 64 by name
stay; a truncated program path lists nothing; every search handle is closed.
The hook tries name.dll and name.exe folder by folder and nothing below, stops
at the first assembly, tries a path of 259 characters and skips one of 260,
ignores an assembly with a culture, and honours an override that turns
private paths off. It does not run Wine or
Mono: that Mono calls the hook after every other lookup is not covered here.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

PRELUDE = r'''
#define _GNU_SOURCE
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>
/* wchar_t is 32 bits wide here; the code under test counts characters only. */
typedef wchar_t WCHAR; typedef size_t SIZE_T; typedef int BOOL; typedef unsigned int DWORD;
typedef struct search *HANDLE;
typedef struct { DWORD dwFileAttributes; WCHAR cFileName[260]; } WIN32_FIND_DATAW;
typedef struct { const char *name, *culture; } MonoAssemblyName;
typedef struct { int unused; } MonoAssembly;
#define CDECL
#define FALSE 0
#define TRUE 1
#define CP_UTF8 65001
#define MAX_PATH 260
#define ARRAY_SIZE(x) (sizeof(x) / sizeof((x)[0]))
#define INVALID_HANDLE_VALUE ((HANDLE)-1)
#define FILE_ATTRIBUTE_DIRECTORY 0x10
#define FILE_ATTRIBUTE_REPARSE_POINT 0x400
#define ASSEMBLY_SEARCH_PRIVATEPATH 4
#define TRACE(...) do { } while (0)
#define wcsicmp wcscasecmp

static struct { WCHAR path[600]; DWORD attrs; } files[300];
static int file_count, open_searches, searches;
struct search { WCHAR dir[600]; BOOL dlls; int next; };

static void add(const WCHAR *path, DWORD attrs)
{
    assert(file_count < 300);
    wcscpy(files[file_count].path, path);
    files[file_count++].attrs = attrs;
}

static BOOL FindNextFileW(HANDLE find, WIN32_FIND_DATAW *data)
{
    while (find->next < file_count)
    {
        const WCHAR *path = files[find->next].path, *name = wcsrchr(path, '\\') + 1;
        size_t len = wcslen(name);

        data->dwFileAttributes = files[find->next++].attrs;
        if ((size_t)(name - path) != wcslen(find->dir) || wcsncmp(path, find->dir, name - path)) continue;
        if (find->dlls && (len < 4 || wcsicmp(name + len - 4, L".dll"))) continue;
        assert(len < 260);
        wcscpy(data->cFileName, name);
        return TRUE;
    }
    return FALSE;
}

static BOOL FindClose(HANDLE find)
{
    open_searches--;
    free(find);
    return TRUE;
}

static HANDLE FindFirstFileW(const WCHAR *pattern, WIN32_FIND_DATAW *data)
{
    HANDLE find = calloc(1, sizeof(*find));

    assert(wcslen(pattern) < MAX_PATH);
    searches++;
    open_searches++;
    wcscpy(find->dir, pattern);
    *(wcsrchr(find->dir, '\\') + 1) = 0;
    find->dlls = !wcscmp(wcsrchr(pattern, '\\'), L"\\*.dll");
    assert(find->dlls || !wcscmp(wcsrchr(pattern, '\\'), L"\\*"));
    if (FindNextFileW(find, data)) return find;
    FindClose(find);
    return INVALID_HANDLE_VALUE;
}

#define RUNEON_APP_POLICY_PATHS_PROTOCOL "runeon-app-policy-paths-1"
#define HKEY_CURRENT_USER 0
#define REG_SZ 1
#define REG_EXPAND_SZ 2
#define REG_DWORD 4
#define RRF_RT_REG_DWORD 0x18
#define RRF_NOEXPAND (1 << 28)
static int table_entry = -1;
static struct { BOOL present; int type; DWORD value, size; } reg;
static int runeon_app_policy_path(const WCHAR *value)
{
    assert(!wcscmp(value, L"MonoProgramSubfolders"));
    return table_entry;
}
static int RegGetValueW(int root, const WCHAR *key, const WCHAR *name, DWORD flags, DWORD *type, void *data, DWORD *size)
{
    assert(!wcscmp(key, L"Software\\Wine\\AppDefaults\\app.exe\\Runeon") && !wcscmp(name, L"MonoProgramSubfolders"));
    assert(*size == 4);
    if (!reg.present) return 2;
    /* as kernelbase: expanded first, with the byte count taken as characters */
    if (reg.type == REG_EXPAND_SZ && !(flags & RRF_NOEXPAND)) memset(data, 1, *size * 2);
    else memcpy(data, &reg.value, reg.size < 4 ? reg.size : 4);
    *size = reg.size;
    return reg.type == REG_DWORD || !(flags & RRF_RT_REG_DWORD) ? 0 : 1630;
}
static WCHAR **program_subfolders;

static int MultiByteToWideChar(int cp, DWORD flags, const char *src, int len, WCHAR *dst, int size)
{
    int i, count = strlen(src) + 1;
    if (count > size) return 0;
    for (i = 0; i < count; i++) dst[i] = src[i];
    return count;
}
static const char *mono_assembly_name_get_name(MonoAssemblyName *aname) { return aname->name; }
static const char *mono_assembly_name_get_culture(MonoAssemblyName *aname) { return aname->culture; }
static DWORD search_flags = 15;
static DWORD get_assembly_search_flags(MonoAssemblyName *aname) { return search_flags; }
static MonoAssembly assembly;
static WCHAR tried[300][MAX_PATH];
static int try_count, succeed_at = -1;
static MonoAssembly *mono_assembly_try_load(WCHAR *path)
{
    wcscpy(tried[try_count], path);
    return try_count++ == succeed_at ? &assembly : NULL;
}
'''

TESTS = r'''
#define DIR FILE_ATTRIBUTE_DIRECTORY

static void reset(void)
{
    int i;
    for (i = 0; program_subfolders && program_subfolders[i]; i++) free(program_subfolders[i]);
    free(program_subfolders);
    program_subfolders = NULL;
    file_count = searches = try_count = 0;
}

static int list(const WCHAR *program)
{
    int i = 0;
    table_entry = 1;
    init_program_subfolders(program);
    assert(!open_searches);
    if (!program_subfolders) return -1;
    while (program_subfolders[i]) i++;
    return i;
}

static MonoAssembly *find(const char *name, const char *culture)
{
    MonoAssemblyName aname = { name, culture };
    try_count = 0;
    return program_subfolders_search_hook_fn(&aname, NULL);
}

static void test_policy(void)
{
    static const WCHAR app[] = L"C:\\app\\app.exe";

    table_entry = -1;
    assert(!use_program_subfolders(app));
    reg.present = TRUE;
    reg.type = REG_DWORD;
    reg.value = 1;
    reg.size = 4;
    assert(use_program_subfolders(app));
    table_entry = 0;
    assert(!use_program_subfolders(app));
    table_entry = -1;
    reg.value = 2;
    assert(!use_program_subfolders(app));
    reg.value = 0;
    assert(!use_program_subfolders(app));
    reg.value = 1;
    reg.size = 2;
    assert(!use_program_subfolders(app));
    reg.size = 4;
    reg.type = REG_SZ;
    assert(!use_program_subfolders(app));
    reg.type = REG_EXPAND_SZ;
    assert(!use_program_subfolders(app));
    table_entry = 1;
    assert(use_program_subfolders(app));
    reg.present = FALSE;
    assert(use_program_subfolders(app));
}

static void test_list(void)
{
    static const WCHAR *expect[] = { L"C:\\app\\a", L"C:\\app\\a\\x", L"C:\\app\\B", L"C:\\app\\none\\deep", L"C:\\app\\z\\sub" };
    int i;

    add(L"C:\\app\\.", DIR);
    add(L"C:\\app\\..", DIR);
    add(L"C:\\app\\app.dll", 0);
    add(L"C:\\app\\z", DIR);
    add(L"C:\\app\\z\\readme.txt", 0);
    add(L"C:\\app\\z\\sub", DIR);
    add(L"C:\\app\\z\\sub\\one.DLL", 0);
    add(L"C:\\app\\B", DIR);
    add(L"C:\\app\\B\\two.dll", 0);
    add(L"C:\\app\\empty", DIR);
    add(L"C:\\app\\link", DIR | FILE_ATTRIBUTE_REPARSE_POINT);
    add(L"C:\\app\\link\\three.dll", 0);
    add(L"C:\\app\\a", DIR);
    add(L"C:\\app\\a\\.", DIR);
    add(L"C:\\app\\a\\..", DIR);
    add(L"C:\\app\\a\\four.dll", 0);
    add(L"C:\\app\\a\\x", DIR);
    add(L"C:\\app\\a\\x\\five.dll", 0);
    add(L"C:\\app\\none", DIR);
    add(L"C:\\app\\none\\deep", DIR);
    add(L"C:\\app\\none\\deep\\six.dll", 0);
    add(L"C:\\app\\none\\deep\\third", DIR);
    add(L"C:\\app\\none\\deep\\third\\seven.dll", 0);

    table_entry = 0;
    init_program_subfolders(L"C:\\app\\app.exe");
    assert(!program_subfolders && !searches);

    assert(list(L"C:\\app\\app.exe") == 5);
    for (i = 0; i < 5; i++) assert(!wcscmp(program_subfolders[i], expect[i]));
    reset();

    /* no subfolder, and a program in the root of a drive */
    assert(!list(L"C:\\app\\app.exe"));
    reset();
    add(L"C:\\lib", DIR);
    add(L"C:\\lib\\a.dll", 0);
    assert(list(L"C:\\app.exe") == 1 && !wcscmp(program_subfolders[0], L"C:\\lib"));
    reset();
}

static void test_bounds(void)
{
    WCHAR path[600], program[600];
    int i, len;

    /* more than 64, given in reverse */
    for (i = 99; i >= 0; i--)
    {
        swprintf(path, 600, L"C:\\app\\d%02d", i);
        add(path, DIR);
        wcscat(path, L"\\a.dll");
        add(path, 0);
    }
    assert(list(L"C:\\app\\app.exe") == 64);
    assert(!wcscmp(program_subfolders[0], L"C:\\app\\d00") && !wcscmp(program_subfolders[63], L"C:\\app\\d63"));
    reset();

    /* folder paths around the limit: "\*.dll" and the terminator still fit in 253 */
    for (len = 240; len < 262; len++)
    {
        wcscpy(path, L"C:\\app\\");
        for (i = 7; i < len; i++) path[i] = 'n';
        path[len] = 0;
        add(path, DIR);
        wcscat(path, L"\\a.dll");
        add(path, 0);
        assert(list(L"C:\\app\\app.exe") == (len <= 253));
        if (len <= 253)
        {
            /* 259 characters fit with the terminator, 260 do not */
            char name[32];
            memset(name, 'x', sizeof(name));
            name[259 - 4 - 1 - len] = 0;
            find(name, "");
            assert(try_count == 2 && wcslen(tried[0]) == 259 && wcslen(tried[1]) == 259);
            strcat(name, "x");
            find(name, "");
            assert(!try_count);
        }
        reset();
    }

    /* a long program folder, up to a path GetModuleFileNameW() has truncated */
    for (len = 240; len < 260; len++)
    {
        wcscpy(program, L"C:\\");
        for (i = 3; i < len - 2; i++) program[i] = 'p';
        wcscpy(program + len - 2, L"\\a");
        assert(list(program) == (len < 259 ? 0 : -1));
        reset();
    }
}

static void test_hook(void)
{
    static const WCHAR *expect[] =
        { L"C:\\app\\a\\n.dll", L"C:\\app\\a\\n.exe", L"C:\\app\\b\\n.dll", L"C:\\app\\b\\n.exe" };
    static const char *neutral[] = { NULL, "", "neutral" };
    char longname[400];
    int i, j, len;

    add(L"C:\\app\\b", DIR);
    add(L"C:\\app\\b\\x.dll", 0);
    add(L"C:\\app\\a", DIR);
    add(L"C:\\app\\a\\x.dll", 0);
    assert(list(L"C:\\app\\app.exe") == 2);

    for (i = 0; i < 3; i++)
    {
        assert(!find("n", neutral[i]) && try_count == 4);
        for (j = 0; j < 4; j++) assert(!wcscmp(tried[j], expect[j]));
    }
    assert(!find("n", "de") && !try_count);

    succeed_at = 2;
    assert(find("n", "") == &assembly && try_count == 3 && !wcscmp(tried[2], L"C:\\app\\b\\n.dll"));
    succeed_at = -1;

    search_flags = 15 & ~ASSEMBLY_SEARCH_PRIVATEPATH;
    assert(!find("n", "") && !try_count);
    search_flags = 15;

    assert(!find(NULL, "") && !try_count);
    for (len = 1; len < 400; len++)
    {
        memset(longname, 'n', len);
        longname[len] = 0;
        assert(!find(longname, "") && try_count == (len <= 259 - 4 - 9 ? 4 : 0));
    }
    reset();
}

int main(void)
{
    test_policy();
    test_list();
    test_bounds();
    test_hook();
    puts("ok");
    return 0;
}
'''


def extract(source, start):
    # the definition, not a forward declaration
    begin = source.index(start + '\n{')
    end = source.index('\n}\n', begin) + 3
    return source[begin:end]


def main():
    if len(sys.argv) != 2:
        sys.exit('usage: mono-program-subfolders-check.py PATCHED_WINE_SOURCE_ROOT')
    mscoree = Path(sys.argv[1]) / 'dlls/mscoree'
    host = (mscoree / 'corruntimehost.c').read_text()
    limit = next(line for line in host.splitlines() if line.startswith('#define MAX_PROGRAM_SUBFOLDERS '))
    body = '\n'.join([
        limit,
        extract(host, 'static BOOL use_program_subfolders(const WCHAR *filename)'),
        extract(host, 'static void find_program_subfolders(const WCHAR *dir, int depth, WCHAR **list)'),
        extract(host, 'static void init_program_subfolders(const WCHAR *filename)'),
        extract((mscoree / 'metahost.c').read_text(),
                'static MonoAssembly* CDECL program_subfolders_search_hook_fn(MonoAssemblyName *aname, void *user_data)'),
    ])
    with tempfile.TemporaryDirectory() as tmp:
        c = Path(tmp) / 'check.c'
        exe = Path(tmp) / 'check'
        c.write_text(PRELUDE + body + TESTS)
        subprocess.run(['cc', '-std=c99', '-Wall', '-Werror', '-Wno-unused-parameter', '-g',
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                        str(c), '-o', str(exe)], check=True)
        result = subprocess.run([str(exe)], capture_output=True, text=True)
        if result.returncode or result.stdout.strip() != 'ok':
            sys.stderr.write(result.stdout + result.stderr)
            sys.exit('mono program subfolders check failed')
    print('mono program subfolders check passed')


if __name__ == '__main__':
    main()
