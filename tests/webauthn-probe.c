/* LGPL-2.1-or-later. Checks the builtin webauthn.dll (0225): it must answer as
 * Windows does with no usable authenticator. Run on each runtime in a fresh
 * prefix: wine webauthn-probe.exe. The module is loaded from the system
 * directory only, as Chromium loads it. Does not cover a real authenticator,
 * any user interface, or how a browser reacts to the answers. */
#include <windows.h>
#include <stdio.h>
#include <string.h>

static unsigned int failures;
#define CHECK(condition, label) do { if (!(condition)) { \
    printf("FAIL: %s (line %d)\n", label, __LINE__); ++failures; } } while (0)

typedef DWORD (WINAPI *version_fn)(void);
typedef HRESULT (WINAPI *available_fn)(BOOL *);
typedef HRESULT (WINAPI *make_credential_fn)(HWND, const void *, const void *, const void *,
        const void *, const void *, void **);
typedef HRESULT (WINAPI *get_assertion_fn)(HWND, const WCHAR *, const void *, const void *, void **);
typedef void (WINAPI *free_fn)(void *);
typedef HRESULT (WINAPI *cancellation_id_fn)(GUID *);
typedef HRESULT (WINAPI *cancel_fn)(const GUID *);
typedef const WCHAR *(WINAPI *error_name_fn)(HRESULT);
typedef HRESULT (WINAPI *dom_error_fn)(HRESULT);

static void check_name(error_name_fn error_name, HRESULT hr, const WCHAR *expected)
{
    const WCHAR *name = error_name(hr);
    if (!name || wcscmp(name, expected))
    {
        printf("FAIL: error name for %#lx is %ls, expected %ls\n", (unsigned long)hr,
               name ? name : L"(null)", expected);
        ++failures;
    }
}

int main(void)
{
    static const char *exports[] =
    {
        "WebAuthNGetApiVersionNumber", "WebAuthNIsUserVerifyingPlatformAuthenticatorAvailable",
        "WebAuthNAuthenticatorMakeCredential", "WebAuthNAuthenticatorGetAssertion",
        "WebAuthNFreeCredentialAttestation", "WebAuthNFreeAssertion", "WebAuthNGetCancellationId",
        "WebAuthNCancelCurrentOperation", "WebAuthNGetErrorName", "WebAuthNGetW3CExceptionDOMError",
    };
    FARPROC fn[ARRAYSIZE(exports)];
    HMODULE module;
    unsigned int i;
    BOOL available;
    void *result;
    GUID id;

    setvbuf(stdout, NULL, _IONBF, 0);
    module = LoadLibraryExW(L"webauthn.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
    printf("module=%s\n", module ? "loaded" : "missing");
    if (!module) return 1;
    for (i = 0; i < ARRAYSIZE(exports); ++i)
    {
        fn[i] = GetProcAddress(module, exports[i]);
        if (!fn[i]) printf("FAIL: export %s missing\n", exports[i]);
        if (!fn[i]) ++failures;
    }
    if (failures) return 1;

    CHECK(((version_fn)(void *)fn[0])() == 1, "API version 1");

    available = TRUE;
    CHECK(((available_fn)(void *)fn[1])(&available) == S_OK, "platform authenticator query");
    CHECK(available == FALSE, "no platform authenticator");

    result = &result;
    CHECK(((make_credential_fn)(void *)fn[2])(NULL, NULL, NULL, NULL, NULL, NULL, &result)
          == NTE_USER_CANCELLED, "MakeCredential cancelled");
    CHECK(result == NULL, "MakeCredential result NULL");
    result = &result;
    CHECK(((get_assertion_fn)(void *)fn[3])(NULL, L"login.example", NULL, NULL, &result)
          == NTE_USER_CANCELLED, "GetAssertion cancelled");
    CHECK(result == NULL, "GetAssertion result NULL");

    ((free_fn)(void *)fn[4])(NULL);
    ((free_fn)(void *)fn[5])(NULL);

    memset(&id, 0xcc, sizeof(id));
    CHECK(((cancellation_id_fn)(void *)fn[6])(&id) == S_OK, "cancellation id");
    CHECK(((cancel_fn)(void *)fn[7])(&id) == S_OK, "cancel operation");

    check_name((error_name_fn)(void *)fn[8], S_OK, L"Success");
    check_name((error_name_fn)(void *)fn[8], NTE_USER_CANCELLED, L"NotAllowedError");
    check_name((error_name_fn)(void *)fn[8], HRESULT_FROM_WIN32(ERROR_CANCELLED), L"NotAllowedError");
    check_name((error_name_fn)(void *)fn[8], HRESULT_FROM_WIN32(ERROR_TIMEOUT), L"NotAllowedError");
    check_name((error_name_fn)(void *)fn[8], NTE_EXISTS, L"InvalidStateError");
    check_name((error_name_fn)(void *)fn[8], NTE_NOT_SUPPORTED, L"ConstraintError");
    check_name((error_name_fn)(void *)fn[8], NTE_INVALID_PARAMETER, L"NotSupportedError");
    check_name((error_name_fn)(void *)fn[8], E_FAIL, L"UnknownError");

    printf("failures=%u\n", failures);
    return failures ? 1 : 0;
}
