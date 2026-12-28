#!/usr/bin/env python3
"""Compile the page protection functions of ntdll's unix/virtual.c and check them.

get_unix_prot() runs for every combination of the page bits: write-copy pages
are writable, write-watched, guard and uncommitted ones are not, and executable
pages stay executable. With the self-modifying code policy on, a page that may
be written and executed is never both on the host; with it off the result is
the plain one. virtual_set_async_iosb() must skip a status block with a page
that is not writable, on either side of a page boundary, and write any other.
It does not run Wine, mprotect() or the fault handler.
"""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

PRELUDE = r'''
#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/mman.h>
typedef int BOOL; typedef unsigned char BYTE; typedef uintptr_t UINT_PTR; typedef uintptr_t ULONG_PTR;
typedef size_t SIZE_T; typedef int NTSTATUS; typedef uint64_t client_ptr_t;
typedef struct { NTSTATUS Status; ULONG_PTR Information; } IO_STATUS_BLOCK;
typedef struct { NTSTATUS Status; uint32_t Information; } IO_STATUS_BLOCK32;
#define TRUE 1
#define FALSE 0
#define ROUND_ADDR(addr,mask) ((void *)((UINT_PTR)(addr) & ~(UINT_PTR)(mask)))
static BOOL rosetta_smc_step, wow64;
static const UINT_PTR page_mask = 0xfff;
static BYTE pages[4];
static int written;
static BOOL in_wow64_call(void) { return wow64; }
static void *wine_server_get_ptr( client_ptr_t ptr ) { return (void *)(UINT_PTR)ptr; }
static BYTE get_page_vprot( const void *addr ) { return pages[((UINT_PTR)addr >> 12) & 3]; }
static void set_async_iosb( client_ptr_t iosb, NTSTATUS status, ULONG_PTR info )
{ (void)iosb; (void)status; (void)info; written++; }
'''

CHECKS = r'''
static BOOL stored( client_ptr_t iosb )
{
    int before = written;
    BOOL ret = virtual_set_async_iosb( iosb, 0, 0 );
    assert( ret == (written == before + 1) || !iosb );
    return ret;
}

int main(void)
{
    static const BYTE bad[] = { 0, VPROT_COMMITTED, VPROT_COMMITTED | VPROT_READ, VPROT_READ | VPROT_WRITE,
                                VPROT_COMMITTED | VPROT_READ | VPROT_WRITE | VPROT_GUARD };
    static const BYTE rw = VPROT_COMMITTED | VPROT_READ | VPROT_WRITE;
    static const BYTE good[] = { rw, rw | VPROT_WRITEWATCH, VPROT_COMMITTED | VPROT_READ | VPROT_WRITECOPY,
                                 rw | VPROT_EXEC | VPROT_WRITEWATCH };
    unsigned int v, i;

    for (v = 0; v < 0x80; v++)
    {
        BOOL usable = (v & VPROT_COMMITTED) && !(v & VPROT_GUARD);
        BOOL write = usable && (v & (VPROT_WRITE | VPROT_WRITECOPY)), exec = usable && (v & VPROT_EXEC);
        int off, on;

        rosetta_smc_step = FALSE;
        off = get_unix_prot( v );
        assert( !!(off & PROT_WRITE) == (write && !(v & VPROT_WRITEWATCH)) );
        assert( !!(off & PROT_EXEC) == exec );
        assert( !!(off & PROT_READ) == (usable && (v & (VPROT_READ | VPROT_WRITE | VPROT_WRITECOPY | VPROT_EXEC))) );
        rosetta_smc_step = TRUE;
        on = get_unix_prot( v );
        if (write && exec)
            assert( (on & (PROT_WRITE | PROT_EXEC)) == ((v & VPROT_WRITEWATCH) ? PROT_EXEC : PROT_WRITE) );
        else
            assert( on == off );
        rosetta_smc_step = FALSE;
    }

    for (wow64 = 0; wow64 < 2; wow64++)
    {
        UINT_PTR last = 0x2000 - (wow64 ? sizeof(IO_STATUS_BLOCK32) : sizeof(IO_STATUS_BLOCK));

        for (i = 0; i < sizeof(good); i++) { pages[1] = pages[2] = good[i]; assert( stored( 0x1ffc )); }
        for (i = 0; i < sizeof(bad); i++)
        {
            pages[1] = rw; pages[2] = bad[i];
            assert( !stored( 0x1ffc ));  /* only the second page */
            assert( stored( last ));     /* ends before it */
            pages[1] = bad[i]; pages[2] = rw;
            assert( !stored( 0x1ffc ));  /* only the first page */
            assert( stored( 0x2000 ));
        }
        assert( virtual_set_async_iosb( 0, 0, 0 ));
        assert( !stored( ~(client_ptr_t)0 - 4 ));
    }
    return 0;
}
'''


def main():
    source = Path(sys.argv[1], "dlls/ntdll/unix/virtual.c").read_text(errors="replace")
    parts = re.findall(r"^#define VPROT_(?:READ|WRITE|EXEC|WRITECOPY|GUARD|COMMITTED|WRITEWATCH) .*\n", source, re.M)
    assert len(parts) == 7, "VPROT_ definitions not found"
    for name in (r"static inline BOOL is_vprot_exec_write", r"static int get_unix_prot", r"BOOL virtual_set_async_iosb"):
        match = re.search(r"^" + name + r"\(.*?\)\n\{.*?^\}\n", source, re.M | re.S)
        if not match:
            sys.exit(f"{name}() not found")
        parts.append(match.group(0))
    with tempfile.TemporaryDirectory() as temp:
        c_file = Path(temp, "check.c")
        binary = Path(temp, "check")
        c_file.write_text(PRELUDE + "".join(parts) + CHECKS)
        subprocess.run(["cc", "-std=c11", "-Wall", "-Werror", "-o", str(binary), str(c_file)], check=True)
        subprocess.run([str(binary)], check=True)
    print("memory policy check passed")


if __name__ == "__main__":
    main()
