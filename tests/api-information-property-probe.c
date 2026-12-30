/* LGPL-2.1-or-later. Check for 0497: ApiInformation.IsPropertyPresent() answers S_OK and FALSE for
 * GraphicsCaptureSession.IsBorderRequired, and the neighbouring queries keep the results they had.
 * Before 0497 only the first line fails, with E_NOTIMPL (80004001). The E_NOTIMPL results expected
 * below are those of Wine's stubs, not of Windows, so this probe is for Wine only.
 *   x86_64-w64-mingw32-gcc -O2 -Wall -Werror -o api-information-property-probe64.exe api-information-property-probe.c -lruntimeobject
 *   i686-w64-mingw32-gcc -O2 -Wall -Werror -o api-information-property-probe32.exe api-information-property-probe.c -lruntimeobject
 * "ok" and exit code 0 on success, 1 on a wrong result, 2 when the class cannot be activated. */
#define COBJMACROS
#define WIDL_using_Windows_Foundation_Metadata
#include <windows.h>
#include <initguid.h>
#include <roapi.h>
#include <winstring.h>
#include <windows.foundation.metadata.h>
#include <stdio.h>

static int failures;

static HSTRING str( const WCHAR *text )
{
    HSTRING ret = NULL;

    if (FAILED(WindowsCreateString( text, wcslen( text ), &ret ))) ExitProcess( 2 );
    return ret;
}

static void check( const char *name, HRESULT hr, BOOLEAN value, HRESULT expect_hr, BOOLEAN expect_value )
{
    BOOL good = hr == expect_hr && value == expect_value;

    printf( "%s %s: hr %08lx value %u\n", good ? "pass" : "FAIL", name, (unsigned long)hr, value );
    if (!good) failures++;
}

int main( void )
{
    HSTRING session = str( L"Windows.Graphics.Capture.GraphicsCaptureSession" );
    HSTRING item = str( L"Windows.Graphics.Capture.GraphicsCaptureItem" );
    HSTRING contract = str( L"Windows.Foundation.UniversalApiContract" );
    HSTRING border = str( L"IsBorderRequired" ), cursor = str( L"IsCursorCaptureEnabled" );
    IApiInformationStatics *api;
    BOOLEAN value;
    HRESULT hr;

    if (FAILED(RoInitialize( RO_INIT_MULTITHREADED ))) return 2;
    hr = RoGetActivationFactory( str( L"Windows.Foundation.Metadata.ApiInformation" ),
                                 &IID_IApiInformationStatics, (void **)&api );
    if (FAILED(hr))
    {
        printf( "no ApiInformation: hr %08lx\n", (unsigned long)hr );
        return 2;
    }

/* The value starts as the opposite of what a call that sets it returns, else as TRUE. */
#define CHECK( init, call, expect_hr, expect_value ) \
    value = init; \
    hr = IApiInformationStatics_##call; \
    check( #call, hr, value, expect_hr, expect_value )

    CHECK( TRUE, IsPropertyPresent( api, session, border, &value ), S_OK, FALSE );
    CHECK( TRUE, IsPropertyPresent( api, NULL, border, &value ), E_INVALIDARG, TRUE );
    CHECK( TRUE, IsPropertyPresent( api, session, cursor, &value ), E_NOTIMPL, TRUE );
    CHECK( TRUE, IsPropertyPresent( api, session, NULL, &value ), E_NOTIMPL, TRUE );
    CHECK( TRUE, IsPropertyPresent( api, item, border, &value ), E_NOTIMPL, TRUE );
    CHECK( TRUE, IsTypePresent( api, session, &value ), E_NOTIMPL, TRUE );
    CHECK( TRUE, IsMethodPresent( api, session, border, &value ), S_OK, FALSE );
    CHECK( FALSE, IsApiContractPresentByMajor( api, contract, 10, &value ), S_OK, TRUE );
    CHECK( TRUE, IsApiContractPresentByMajor( api, contract, 12, &value ), S_OK, FALSE );

    if (!failures) printf( "ok\n" );
    return failures != 0;
}
