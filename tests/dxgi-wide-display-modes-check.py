#!/usr/bin/env python3
"""Compile the patched runeondxgi mode list filter against a stub output (0215).

is_wide(), is_faster() and wide_mode_list() are taken from the patched
dlls/runeondxgi/driver.c and built with the system compiler, AddressSanitizer
and UndefinedBehaviorSanitizer. A stub stands for the provider's
GetDisplayModeList and GetOutputDesc. Cases: a list without a 16:9 mode
gains the 16:9 sizes that fit both the desktop and its largest mode, copied
from the fastest mode of that largest size and inserted before the first
larger mode with the provider's order kept, for DXGI_MODE_DESC and
DXGI_MODE_DESC1; the count query, an exact buffer, a larger one and one too
small (DXGI_ERROR_MORE_DATA, count and buffer untouched); a list with any 16:9 mode (1366x768 included), an empty list, a
failing provider and a NULL count are passed to the provider as given; a
list whose largest size is listed at several refresh rates (47 Hz first,
fractions, a zero denominator, values that overflow 32 bits) gives the
fastest one, the first listed on a tie, and a later mode of the same area
but another size is not taken; a small desktop, a desktop exactly one added
size and a largest mode smaller than the desktop gain only the sizes that
fit. The last error left by the
provider's list call is kept. It does not run Wine, a DXGI provider or the
vtable patching.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

PRELUDE = r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef int BOOL; typedef unsigned int UINT; typedef unsigned long long UINT64;
typedef unsigned char BYTE; typedef unsigned int DWORD; typedef int HRESULT; typedef long LONG;
#define WINAPI
#define SUCCEEDED(hr) ((hr) >= 0)
#define S_OK 0
#define E_FAIL ((HRESULT)0x80004005)
#define DXGI_ERROR_MORE_DATA ((HRESULT)0x887a0003)
#define DXGI_ERROR_INVALID_CALL ((HRESULT)0x887a0001)
#define ARRAYSIZE(x) (sizeof(x) / sizeof((x)[0]))
#define min(a, b) (((a) < (b)) ? (a) : (b))
typedef int DXGI_FORMAT;
typedef struct { LONG cx, cy; } SIZE;
typedef struct { LONG left, top, right, bottom; } RECT;
typedef struct { UINT Numerator, Denominator; } DXGI_RATIONAL;
typedef struct { UINT Width, Height; DXGI_RATIONAL RefreshRate; DXGI_FORMAT Format; int ScanlineOrdering, Scaling; } DXGI_MODE_DESC;
typedef struct { UINT Width, Height; DXGI_RATIONAL RefreshRate; DXGI_FORMAT Format; int ScanlineOrdering, Scaling; BOOL Stereo; } DXGI_MODE_DESC1;
typedef struct { RECT DesktopCoordinates; } DXGI_OUTPUT_DESC;
typedef struct output IDXGIOutput;
typedef HRESULT (WINAPI *mode_list_fn)(void *, DXGI_FORMAT, UINT, UINT *, void *);

struct output { const DXGI_MODE_DESC1 *modes; UINT count; size_t size; HRESULT fail; RECT desktop; unsigned int calls; };
static DWORD last_error;
static DWORD GetLastError(void) { return last_error; }
static void SetLastError(DWORD error) { last_error = error; }
static HRESULT IDXGIOutput_GetDesc(IDXGIOutput *output, DXGI_OUTPUT_DESC *desc)
{
    last_error = 99;
    desc->DesktopCoordinates = output->desktop;
    return S_OK;
}
/* Behaves as Wine's dxgi_output_get_display_mode_list(). */
static HRESULT WINAPI stub_list(void *iface, DXGI_FORMAT format, UINT flags, UINT *count, void *modes)
{
    struct output *output = iface;
    UINT i;
    ++output->calls;
    last_error = 7;
    if (output->fail) return output->fail;
    if (!count) return DXGI_ERROR_INVALID_CALL;
    if (!modes) { *count = output->count; return S_OK; }
    if (*count < output->count) return DXGI_ERROR_MORE_DATA;
    *count = output->count;
    for (i = 0; i < output->count; ++i) memcpy((BYTE *)modes + i * output->size, &output->modes[i], output->size);
    return S_OK;
}
'''

TESTS = r'''
static const DXGI_MODE_DESC1 mac[] =
{
    {1440, 900, {60, 1}, 28, 1, 0, 0},
    {1680, 1050, {120, 1}, 28, 1, 0, 0},
    {2560, 1600, {120, 1}, 28, 1, 2, 1},
    {1024, 768, {60, 1}, 28, 1, 0, 0},
};

/* Widths of the list with the 16:9 sizes inserted; the source modes are 0-3. */
static void check_order(const BYTE *list, size_t size, const UINT *widths, UINT count)
{
    UINT i, next = 0;
    for (i = 0; i < count; ++i)
    {
        const DXGI_MODE_DESC1 *mode = (const DXGI_MODE_DESC1 *)(list + i * size);
        assert(mode->Width == widths[i]);
        if (next < 4 && !memcmp(mode, &mac[next], size)) ++next;
        else
        {
            DXGI_MODE_DESC1 expect = mac[2];
            expect.Width = mode->Width;
            expect.Height = mode->Height;
            assert(is_wide(mode->Width, mode->Height) && !memcmp(mode, &expect, size));
        }
    }
    assert(next == 4);
}

static void check_wide(size_t size)
{
    struct output output = {mac, 4, size, S_OK, {0, 0, 2560, 1600}};
    static const UINT all[] = {1280, 1366, 1440, 1600, 1680, 1920, 2560, 1024};
    static const UINT small[] = {1280, 1366, 1440, 1680, 2560, 1024};
    static const UINT exact[] = {1280, 1366, 1440, 1600, 1680, 2560, 1024};
    static const DXGI_MODE_DESC1 ultrawide = {3440, 1440, {60, 1}, 28, 1};
    BYTE buffer[16 * sizeof(DXGI_MODE_DESC1)], copy[sizeof(buffer)];
    UINT count = 0;
    HRESULT hr;

    hr = wide_mode_list(&output, stub_list, 28, 0, &count, NULL, size);
    assert(hr == S_OK && count == 8 && last_error == 7);

    memset(buffer, 0xa5, sizeof(buffer));
    memcpy(copy, buffer, sizeof(buffer));
    count = 7;
    hr = wide_mode_list(&output, stub_list, 28, 0, &count, buffer, size);
    assert(hr == DXGI_ERROR_MORE_DATA && count == 7 && !memcmp(buffer, copy, sizeof(buffer)));

    for (count = 8; count <= 9; ++count)
    {
        UINT capacity = count;
        memset(buffer, 0xa5, sizeof(buffer));
        last_error = 0;
        hr = wide_mode_list(&output, stub_list, 28, 0, &capacity, buffer, size);
        assert(hr == S_OK && capacity == 8 && last_error == 7);
        check_order(buffer, size, all, 8);
        assert(buffer[8 * size] == 0xa5);
    }

    output.desktop.right = 1440;
    output.desktop.bottom = 900;
    count = 6;
    hr = wide_mode_list(&output, stub_list, 28, 0, &count, buffer, size);
    assert(hr == S_OK && count == 6);
    check_order(buffer, size, small, 6);

    output.desktop.right = 1600;
    output.desktop.bottom = 900;
    count = 7;
    hr = wide_mode_list(&output, stub_list, 28, 0, &count, buffer, size);
    assert(hr == S_OK && count == 7);
    check_order(buffer, size, exact, 7);

    /* the largest mode, 1680x1050, bounds the sizes below a larger desktop */
    output.count = 2;
    output.desktop.right = 3840;
    output.desktop.bottom = 2160;
    count = 0;
    hr = wide_mode_list(&output, stub_list, 28, 0, &count, NULL, size);
    assert(hr == S_OK && count == 5);
    hr = wide_mode_list(&output, stub_list, 28, 0, &count, buffer, size);
    assert(hr == S_OK && count == 5);
    assert(((DXGI_MODE_DESC *)buffer)->Width == 1280 && ((DXGI_MODE_DESC *)(buffer + size))->Width == 1366);
    assert(!memcmp(buffer + 2 * size, &mac[0], size) && ((DXGI_MODE_DESC *)(buffer + 3 * size))->Width == 1600);
    assert(((DXGI_MODE_DESC *)(buffer + 3 * size))->RefreshRate.Numerator == 120);
    assert(!memcmp(buffer + 4 * size, &mac[1], size));

    /* a desktop wide enough but too low for 1920x1080 */
    output.count = 4;
    output.desktop.right = 2560;
    output.desktop.bottom = 1000;
    count = 0;
    hr = wide_mode_list(&output, stub_list, 28, 0, &count, NULL, size);
    assert(hr == S_OK && count == 7);

    /* 21:9 is not a 16:9 mode: the list still gains all four */
    output.modes = &ultrawide;
    output.count = 1;
    output.desktop.right = 3440;
    output.desktop.bottom = 1440;
    count = 0;
    hr = wide_mode_list(&output, stub_list, 28, 0, &count, NULL, size);
    assert(hr == S_OK && count == 5);
}

/* The added sizes copy the largest size's fastest mode, modes[best]. */
static void check_refresh(const DXGI_MODE_DESC1 *modes, UINT n, UINT best, size_t size)
{
    struct output output = {modes, n, size, S_OK, {0, 0, 2560, 1600}};
    BYTE buffer[16 * sizeof(DXGI_MODE_DESC1)];
    DXGI_MODE_DESC1 expect = modes[best];
    UINT count = 16;

    assert(wide_mode_list(&output, stub_list, 28, 0, &count, buffer, size) == S_OK && count == n + 4);
    expect.Width = 1920;
    expect.Height = 1080;
    assert(!memcmp(buffer + 3 * size, &expect, size));
    expect.Width = 1280;
    expect.Height = 720;
    assert(!memcmp(buffer, &expect, size));
    assert(!memcmp(buffer + 4 * size, modes, size));
}

static void check_refresh_rates(size_t size)
{
    /* ScanlineOrdering tells modes of one rate apart */
    static const DXGI_MODE_DESC1 rates[] =
    {
        {2560, 1600, {47, 1}, 28, 1}, {2560, 1600, {60000, 1001}, 28, 2}, {2560, 1600, {120, 1}, 28, 3},
        {2560, 1600, {240, 2}, 28, 4}, {2560, 1600, {60, 1}, 28, 5},
    };
    static const DXGI_MODE_DESC1 zero[] =
    {
        {2560, 1600, {500, 0}, 28, 1}, {2560, 1600, {60, 1}, 28, 2}, {2560, 1600, {900, 0}, 28, 3},
    };
    static const DXGI_MODE_DESC1 wrap[] =
    {
        {2560, 1600, {0x10000000, 0x400000}, 28, 1}, {2560, 1600, {0x78000000, 0x1000000}, 28, 2},
    };
    /* the same area, but another size: the first stays, whatever its rate */
    static const DXGI_MODE_DESC1 area[] =
    {
        {2560, 1600, {47, 1}, 28, 1}, {2048, 2000, {240, 1}, 28, 2},
    };

    check_refresh(rates, 5, 2, size);
    check_refresh(zero, 3, 1, size);
    check_refresh(wrap, 2, 1, size);
    check_refresh(area, 2, 0, size);
}

/* Each case must reach the provider with the caller's arguments and return
 * exactly its result. */
static void check_passthrough(const DXGI_MODE_DESC1 *modes, UINT n, HRESULT fail, UINT *count, int with_buffer)
{
    struct output output = {modes, n, sizeof(DXGI_MODE_DESC), fail, {0, 0, 2560, 1600}};
    struct output direct = output;
    DXGI_MODE_DESC a[8], b[8];
    UINT count_a = count ? *count : 0, count_b = count_a;
    HRESULT hr_a, hr_b;

    memset(a, 0xa5, sizeof(a));
    memset(b, 0xa5, sizeof(b));
    hr_a = wide_mode_list(&output, stub_list, 28, 0, count ? &count_a : NULL, with_buffer ? a : NULL, sizeof(*a));
    hr_b = stub_list(&direct, 28, 0, count ? &count_b : NULL, with_buffer ? b : NULL);
    assert(hr_a == hr_b && count_a == count_b && !memcmp(a, b, sizeof(a)) && last_error == 7);
}

int main(void)
{
    static const DXGI_MODE_DESC1 wide[] = {{1440, 900, {60, 1}, 28}, {1920, 1080, {60, 1}, 28}};
    static const DXGI_MODE_DESC1 wxga[] = {{1024, 768, {60, 1}, 28}, {1366, 768, {60, 1}, 28}};
    UINT count = 0, two = 2, one = 1;

    assert(is_wide(1920, 1080) && is_wide(1366, 768) && is_wide(1280, 720) && is_wide(3840, 2160));
    assert(!is_wide(1440, 900) && !is_wide(2560, 1600) && !is_wide(0, 0) && !is_wide(1, 0) && !is_wide(2048, 1152 + 20));
    check_wide(sizeof(DXGI_MODE_DESC));
    check_wide(sizeof(DXGI_MODE_DESC1));
    check_refresh_rates(sizeof(DXGI_MODE_DESC));
    check_refresh_rates(sizeof(DXGI_MODE_DESC1));
    check_passthrough(wide, 2, S_OK, &count, 0);
    check_passthrough(wide, 2, S_OK, &two, 1);
    check_passthrough(wide, 2, S_OK, &one, 1);
    check_passthrough(wxga, 2, S_OK, &two, 1);
    check_passthrough(mac, 0, S_OK, &count, 0);
    check_passthrough(mac, 4, E_FAIL, &count, 0);
    check_passthrough(mac, 4, S_OK, NULL, 1);
    puts("ok");
    return 0;
}
'''


def extract(source, start):
    begin = source.index(start)
    end = source.index('\n}\n', begin) + 3
    return source[begin:end]


def main():
    if len(sys.argv) != 2:
        sys.exit('usage: dxgi-wide-display-modes-check.py PATCHED_WINE_SOURCE_ROOT')
    source = (Path(sys.argv[1]) / 'dlls/runeondxgi/driver.c').read_text()
    body = extract(source, 'static BOOL is_wide(') + extract(source, 'static BOOL is_faster(') + extract(source, 'static HRESULT wide_mode_list(')
    with tempfile.TemporaryDirectory() as tmp:
        c = Path(tmp) / 'check.c'
        exe = Path(tmp) / 'check'
        c.write_text(PRELUDE + body + TESTS)
        subprocess.run(['cc', '-std=c99', '-Wall', '-Werror', '-Wno-unused-function', '-g',
                        '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                        str(c), '-o', str(exe)], check=True)
        result = subprocess.run([str(exe)], capture_output=True, text=True)
        if result.returncode or result.stdout.strip() != 'ok':
            sys.stderr.write(result.stdout + result.stderr)
            sys.exit('dxgi wide display mode check failed')
    print('dxgi wide display mode check passed')


if __name__ == '__main__':
    main()
