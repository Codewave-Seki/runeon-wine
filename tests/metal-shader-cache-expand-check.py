#!/usr/bin/env python3
"""Runs the arm64 metal_shader_cache_expand() of a patched tree on this macOS's Metal.

usage: metal-shader-cache-expand-check.py WINE_SOURCE_ROOT

The sequence occurs once, the three instructions change, Metal still makes a
device, and a second call finds nothing to change. Metal's code is not
documented, so a new macOS can fail this check without a change in the patch.
The check's process has 16 KB pages: one with 4 KB pages, as Wine's are, needs
the loader's restricted entitlement.
"""
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

HARNESS = r'''
#include <dlfcn.h>
#include <libkern/OSCacheControl.h>
#include <mach-o/dyld.h>
#include <mach-o/getsect.h>
#include <mach/mach.h>
#include <stdio.h>
#include <string.h>
typedef unsigned int UINT32;
#define ARRAY_SIZE(x) (sizeof(x) / sizeof((x)[0]))
#define ERR(...) snprintf( line, sizeof(line), __VA_ARGS__ )
static char line[256];
'''
MAIN = r'''
int main(void)
{
    static const char path[] = "/System/Library/Frameworks/Metal.framework/Versions/A/Metal";
    void *(*create)(void);
    void *metal;
    Dl_info info;

    _dyld_register_func_for_add_image( metal_shader_cache_expand );
    if (line[0]) return 3;  /* another image */
    if (!(metal = dlopen( path, RTLD_NOW )) || !(create = dlsym( metal, "MTLCreateSystemDefaultDevice" ))) return 4;
    printf( "%s", line );
    if (strcmp( line, "RUNEON_METAL_SHADER_CACHE active cap=0xc0000000\n" )) return 5;
    if (!create()) return 8;
    if (!dladdr( create, &info )) return 6;
    metal_shader_cache_expand( info.dli_fbase, 0 );
    if (strcmp( line, "RUNEON_METAL_SHADER_CACHE signature_not_found matches=0\n" )) return 7;
    return 0;
}
'''


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    if platform.system() != 'Darwin' or platform.machine() != 'arm64':
        print('skipped: needs arm64 macOS')
        return
    source = (Path(sys.argv[1]) / 'dlls/ntdll/unix/signal_arm64.c').read_text()
    start = source.index('static void metal_shader_cache_expand(')
    function = source[start:source.index('\n}\n', start) + 3]
    with tempfile.TemporaryDirectory(prefix='metal-shader-cache-expand-') as tmp:
        c, binary = Path(tmp, 'check.c'), Path(tmp, 'check')
        c.write_text(HARNESS + function + MAIN)
        subprocess.run(['clang', '-arch', 'arm64', '-Wall', '-Werror', c, '-o', binary], check=True)
        result = subprocess.run([binary], text=True, capture_output=True)
        print(result.stdout, end='')
        if result.returncode:
            raise SystemExit(f'metal shader cache check failed: {result.returncode}')


if __name__ == '__main__':
    main()
