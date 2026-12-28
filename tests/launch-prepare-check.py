#!/usr/bin/env python3
"""Compile the actual Steam selector and preparation with deterministic OS stubs.

Covers the route preparation opt-in next to the NW.js and D3D12on7 gates:
parent/grant/context validation, x64 and i386 images, layout precedence, the
NW.js hand-off taking priority, command and length preservation, failure
fallback, and that a helper only runs while the directory lock is held. With
the cancel opt-in, a route helper that exits on its own with ERROR_CANCELLED
fails the preparation with ERROR_CANCELLED, and the caller returns before the
original child is created (checked in the source); without the opt-in, with
another exit code, for the D3D12on7 helper or for a helper Wine had to end,
the result is unchanged. With the target opt-in, the route helper gets a pipe
as its standard output and inherits nothing else, under Wine's inheritance
rules for a GUI child (modelled, not run); without a pipe it inherits nothing, reports a clean exit only for exit code 0 within the
bound, and a name read from the pipe replaces the child's image and command
line only when it passes every check; both pipe ends are closed and the swap
done before the original child is created (checked in the source). It does
not run Wine, the helper or the creation of the original child.
"""
from pathlib import Path
import subprocess
import sys
import tempfile

PRELUDE = r'''
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <wchar.h>
#include <wctype.h>
typedef wchar_t WCHAR; typedef int BOOL; typedef unsigned DWORD;
typedef int NTSTATUS; typedef void *HANDLE; typedef unsigned short USHORT;
typedef struct { size_t Length, MaximumLength; WCHAR *Buffer; } UNICODE_STRING;
typedef struct { UNICODE_STRING ImagePathName, CommandLine; void *Environment; struct { UNICODE_STRING DosPath; } CurrentDirectory; HANDLE hStdInput, hStdOutput, hStdError; DWORD dwFlags; } RTL_USER_PROCESS_PARAMETERS;
typedef struct { RTL_USER_PROCESS_PARAMETERS *ProcessParameters; } PEB;
typedef struct { PEB *Peb; } TEB;
typedef struct { int Machine, ImageCharacteristics; } SECTION_IMAGE_INFORMATION;
#define TRACE(...)
#define TRUE 1
#define FALSE 0
#define STATUS_SUCCESS 0
#define ARRAY_SIZE(x) (sizeof(x)/sizeof((x)[0]))
#define GENERIC_READ 1
#define FILE_SHARE_READ 1
#define OPEN_EXISTING 1
#define STANDARD_RIGHTS_REQUIRED 1
#define SECTION_QUERY 2
#define PAGE_READONLY 1
#define SEC_IMAGE 1
#define SectionImageInformation 1
#define IMAGE_FILE_MACHINE_AMD64 0x8664
#define IMAGE_FILE_MACHINE_I386 0x14c
#define IMAGE_FILE_DLL 0x2000
#define INVALID_HANDLE_VALUE ((HANDLE)-1)
#define INVALID_FILE_ATTRIBUTES (~0u)
#define FILE_ATTRIBUTE_DIRECTORY 16
#define FILE_ATTRIBUTE_REPARSE_POINT 0x400
#define MAX_PATH 260
static RTL_USER_PROCESS_PARAMETERS parent;
static PEB peb = { &parent }; static TEB teb = { &peb };
static TEB *NtCurrentTeb(void) { return &teb; }
static int nwjs, guard, launch, cancel, target, layout, fail, grant_ok = 1, app_ok = 1, machine = IMAGE_FILE_MACHINE_AMD64;
/* The program a target name points at: "Player.exe" in the test directory. */
static int target_machine = IMAGE_FILE_MACHINE_AMD64, target_dll; static DWORD target_attributes;
static const WCHAR *opened;
static int wcsnicmp(const WCHAR *a, const WCHAR *b, size_t n) {
    while (n--) { int x = towlower(*a++), y = towlower(*b++); if (x != y) return x-y; if (!x) return 0; }
    return 0;
}
static int wcsicmp(const WCHAR *a, const WCHAR *b) { return wcsnicmp(a,b,wcslen(a)+1); }
static void RtlInitUnicodeString(UNICODE_STRING *s, const WCHAR *v) {
    s->Buffer=(WCHAR *)v; s->Length=wcslen(v)*sizeof(WCHAR); s->MaximumLength=s->Length+sizeof(WCHAR);
}
static int RtlQueryEnvironmentVariable_U(void *e, UNICODE_STRING *key, UNICODE_STRING *out) {
    WCHAR text[65]; const WCHAR *value = text;
    if (!wcscmp(key->Buffer,L"RUNEON_NWJS_AUTO_V1")) value = nwjs ? L"1" : L"0";
    else if (!wcscmp(key->Buffer,L"RUNEON_D3D12ON7_GUARD_V1")) value = guard ? L"1" : L"0";
    else if (!wcscmp(key->Buffer,L"RUNEON_LAUNCH_PREPARE_V1")) value = launch ? L"1" : L"0";
    else if (!wcscmp(key->Buffer,L"RUNEON_LAUNCH_PREPARE_CANCEL_V1")) value = cancel==1 ? L"1" : cancel==2 ? L"11" : L"0";
    else if (!wcscmp(key->Buffer,L"RUNEON_LAUNCH_TARGET_V1")) value = target==1 ? L"1" : target==2 ? L"11" : L"0";
    else if (!wcscmp(key->Buffer,L"SteamAppId")) value = app_ok ? L"123" : L"0";
    else { for (int i=0;i<64;i++) text[i]=grant_ok ? L'a' : L'!'; text[64]=0; }
    size_t bytes=(wcslen(value)+1)*sizeof(WCHAR); if(bytes>out->MaximumLength) return 1;
    memcpy(out->Buffer,value,bytes); out->Length=bytes-sizeof(WCHAR); return 0;
}
static HANDLE CreateFileW(const WCHAR *p, int a,int b,void*c,int d,int e,int f) { opened=p; return fail==1 ? INVALID_HANDLE_VALUE : (HANDLE)1; }
static int CloseHandle(HANDLE h) { return 1; }
static int NtCreateSection(HANDLE *s,int a,void*b,void*c,int d,int e,HANDLE f) { *s=(HANDLE)2; return fail==2; }
static int NtQuerySection(HANDLE h,int a,SECTION_IMAGE_INFORMATION *i,size_t n,void*b) {
    int player=wcsstr(opened,L"Player.")!=NULL;
    i->Machine=fail==3 ? 0x1c4 : player ? target_machine : machine;
    i->ImageCharacteristics=fail==4 || (player && target_dll) ? IMAGE_FILE_DLL : 0; return 0;
}
static DWORD GetFileAttributesW(const WCHAR *p) {
    if(wcsstr(p,L"runeon-input-source-launch.exe")) return fail==5 ? INVALID_FILE_ATTRIBUTES : 0;
    if(wcsstr(p,L"12on7\\d3d12.dll")) return layout&1 ? 0 : INVALID_FILE_ATTRIBUTES;
    if(wcsstr(p,L"Player.")) return target_attributes;
    return layout&2 ? 0 : INVALID_FILE_ATTRIBUTES;
}
static void *GetProcessHeap(void) { return NULL; }
static void *HeapAlloc(void *h,int f,size_t n) { return fail==6 ? NULL : malloc(n); }
static int HeapFree(void *h,int f,void *m) { free(m); return 1; }
'''
TEST = r'''
#define CREATE_UNICODE_ENVIRONMENT 0x400
#define EXTENDED_STARTUPINFO_PRESENT 0x80000
struct startup { DWORD dwFlags; unsigned short cbReserved2; void *lpTitle; };
static int gate(HANDLE token, BOOL inherit, void *process_attr, void *thread_attr,
                DWORD flags, struct startup *startup_info) {
    GATE_EXPRESSION
    return allow_guard;
}
static void preserved(WCHAR *out, const WCHAR *mode, RTL_USER_PROCESS_PARAMETERS *p) {
    assert(out && wcsstr(out,mode)); size_t n=wcslen(out), m=wcslen(p->CommandLine.Buffer);
    assert(n>=m && !wcscmp(out+n-m,p->CommandLine.Buffer)); free(out);
}
/* mode: the replacing or D3D12on7 command; routes: whether route preparation runs. */
static void check2(RTL_USER_PROCESS_PARAMETERS *p, int allow, const WCHAR *mode, int routes) {
    WCHAR *out=(void *)1, *route=(void *)1; BOOL prepare=TRUE;
    runeon_nwjs_launch_command(p,allow,&out,&prepare,&route);
    if(!mode) assert(!out && !prepare);
    else { assert(prepare == !wcscmp(mode,L"d3d12on7-prepare")); preserved(out,mode,p); }
    if(!routes) assert(!route); else preserved(route,L"--runtime launch-prepare -- ",p);
}
static void check(RTL_USER_PROCESS_PARAMETERS *p, int allow, const WCHAR *mode) { check2(p,allow,mode,0); }
int main(void) {
    struct startup startup = {0};
    assert(gate(0,0,0,0,0,&startup)); assert(gate(0,0,0,0,CREATE_UNICODE_ENVIRONMENT,&startup));
    assert(gate(0,1,(void *)1,(void *)1,4,&startup));
    assert(!gate((HANDLE)1,0,0,0,0,&startup));
    assert(!gate(0,0,0,0,EXTENDED_STARTUPINFO_PRESENT,&startup));
    startup.dwFlags=1; startup.cbReserved2=4; startup.lpTitle=(void *)1;
    assert(gate(0,1,(void *)1,(void *)1,4,&startup));
    RTL_USER_PROCESS_PARAMETERS p = {0};
    RtlInitUnicodeString(&parent.ImagePathName,L"C:\\Steam\\steam.exe");
    RtlInitUnicodeString(&p.ImagePathName,L"C:\\Games\\Example\\game.exe");
    RtlInitUnicodeString(&p.CommandLine,L"\"C:\\Games\\Example\\game.exe\" -x \"two words\"");
    layout=1; check(&p,1,NULL); guard=1; check(&p,1,L"d3d12on7-prepare"); check(&p,0,NULL);
    layout=0; check(&p,1,NULL); layout=1;
    grant_ok=0; check(&p,1,NULL); grant_ok=1; app_ok=0; check(&p,1,NULL); app_ok=1;
    RtlInitUnicodeString(&parent.ImagePathName,L"C:\\not-steam.exe"); check(&p,1,NULL);
    RtlInitUnicodeString(&parent.ImagePathName,L"C:\\Steam\\STEAM.EXE"); check(&p,1,L"d3d12on7-prepare");
    for(fail=1;fail<=6;fail++) check(&p,1,NULL);
    fail=0;
    nwjs=1; layout=3; check(&p,1,L"nwjs-auto"); guard=0; check(&p,1,L"nwjs-auto");
    layout=1; check(&p,1,NULL); guard=1; check(&p,1,L"d3d12on7-prepare");
    RtlInitUnicodeString(&p.CommandLine,L"\"C:\\other.exe\""); check(&p,1,NULL);
    RtlInitUnicodeString(&p.CommandLine,L"\"C:\\Games\\Example\\game.exe\"suffix"); check(&p,1,NULL);
    RtlInitUnicodeString(&p.CommandLine,L"\"C:\\Games\\Example\\game.exe\"\n"); check(&p,1,NULL);
    WCHAR huge[32768]; wcscpy(huge,L"\"C:\\Games\\Example\\game.exe\" ");
    size_t start=wcslen(huge); for(size_t i=start;i<32766;i++) huge[i]='a';
    huge[32766]=0;
    RtlInitUnicodeString(&p.CommandLine,huge); check(&p,1,NULL);
    /* Route preparation: every x64 or i386 game Steam creates, beside D3D12on7,
     * never for the NW.js hand-off, and only with the creation gate allowed. */
    RtlInitUnicodeString(&p.CommandLine,L"\"C:\\Games\\Example\\game.exe\" -x \"two words\"");
    nwjs=guard=0; layout=0; launch=1;
    check2(&p,1,NULL,1); check2(&p,0,NULL,0);
    machine=IMAGE_FILE_MACHINE_I386; check2(&p,1,NULL,1); guard=1; layout=1; check2(&p,1,NULL,1);
    nwjs=1; layout=3; check2(&p,1,NULL,1); machine=IMAGE_FILE_MACHINE_AMD64;
    check2(&p,1,L"nwjs-auto",0); nwjs=0; layout=1; check2(&p,1,L"d3d12on7-prepare",1);
    guard=0; layout=0;
    grant_ok=0; check2(&p,1,NULL,0); grant_ok=1; app_ok=0; check2(&p,1,NULL,0); app_ok=1;
    RtlInitUnicodeString(&parent.ImagePathName,L"C:\\not-steam.exe"); check2(&p,1,NULL,0);
    RtlInitUnicodeString(&parent.ImagePathName,L"C:\\Steam\\steam.exe");
    for(fail=1;fail<=6;fail++) check2(&p,1,NULL,0);
    fail=0;
    RtlInitUnicodeString(&p.CommandLine,L"\"C:\\other.exe\""); check2(&p,1,NULL,0);
    RtlInitUnicodeString(&p.CommandLine,huge); check2(&p,1,NULL,0);
    launch=0;
    puts("Steam launch selector: selector and actual creation gate passed; no runtime execution");
}
'''
PREPARE_PRELUDE = r'''
typedef unsigned long long ULONGLONG;
typedef long long LONGLONG;
typedef struct { LONGLONG QuadPart; } LARGE_INTEGER;
typedef struct { HANDLE Process, Thread; } RTL_USER_PROCESS_INFORMATION;
typedef struct { unsigned cb; DWORD dwFlags; HANDLE hStdInput, hStdOutput, hStdError; } STARTUPINFOW;
#define STARTF_USESTDHANDLES 0x100
#define PROC_THREAD_ATTRIBUTE_HANDLE_LIST 0x20002
#define PROCESS_CREATE_FLAGS_INHERIT_HANDLES 4
#define HANDLE_FLAG_INHERIT 1
struct proc_thread_attr { size_t attr; size_t size; void *value; };
BASE_DECLARATIONS
static HANDLE expected_output;
/* Wine's rules for a GUI child (ntdll create_startup_info(), server
 * copy_handle_table()): standard handles travel only with the inherit flag;
 * without it the child's table is empty; with it, the child gets the listed
 * handles and the standard handles that are inheritable at that moment. */
static int inheritable[64], child_has[64], set_inherit_failure; static DWORD last_flags; static void *last_handles;
static __attribute__((unused)) BOOL SetHandleInformation(HANDLE h,DWORD mask,DWORD flags) {
    assert(mask==HANDLE_FLAG_INHERIT && (size_t)h<64);
    if(set_inherit_failure && flags) return FALSE;
    inheritable[(size_t)h]=!!flags; return TRUE;
}
static void inherit(HANDLE h) { if((size_t)h<64 && h && inheritable[(size_t)h]) child_has[(size_t)h]=1; }
/* What the helper wrote to its pipe, in bytes. */
static char pipe_data[4096]; static DWORD pipe_bytes; static int peek_failure;
static BOOL PeekNamedPipe(HANDLE h,void *b,DWORD n,DWORD *read,DWORD *avail,DWORD *left) {
    assert(h==(HANDLE)7 && !b && !n && !read && !left);
    if(peek_failure) return FALSE;
    *avail=pipe_bytes; return TRUE;
}
static BOOL ReadFile(HANDLE h,void *b,DWORD n,DWORD *count,void *o) {
    assert(h==(HANDLE)7 && n<=pipe_bytes && !o); memcpy(b,pipe_data,n); *count=n; return TRUE;
}
#define CREATE_NO_WINDOW 0x8000000
#define CREATE_UNICODE_ENVIRONMENT 0x400
#define WAIT_OBJECT_0 0
#define WAIT_ABANDONED 128
#define INFINITE (~0u)
#define ERROR_CANCELLED 1223
#define ProcessBasicInformation 0
typedef struct { NTSTATUS ExitStatus; } PROCESS_BASIC_INFORMATION;
static int prepared, resumed, waited, lock_held, prepare_failure, query_failure;
static NTSTATUS helper_exit;
static NTSTATUS NtQueryInformationProcess(HANDLE h,int class,PROCESS_BASIC_INFORMATION *info,size_t n,void *ret) {
    assert(h==(HANDLE)4 && class==ProcessBasicInformation && n==sizeof(*info) && !ret);
    if(query_failure) return -5;
    info->ExitStatus=helper_exit; return 0;
}
static WCHAR lock_name[80];
static const WCHAR *expected_cwd = L"C:\\Games\\Example";
static WCHAR RtlDowncaseUnicodeChar(WCHAR c) { return towlower(c); }
static RTL_USER_PROCESS_PARAMETERS helper_params;
static const WCHAR *expected_mode = L"d3d12on7-prepare";
static HANDLE CreateMutexW(void *a,BOOL b,const WCHAR *name) { assert(wcsstr(name,L"RuneonD3D12On7GuardV1-")); wcscpy(lock_name,name); return prepare_failure==1 ? NULL : (HANDLE)3; }
static DWORD WaitForSingleObject(HANDLE h,DWORD ms) { assert(ms==INFINITE); lock_held=1; return WAIT_OBJECT_0; }
static RTL_USER_PROCESS_PARAMETERS *create_process_params(const WCHAR *exe,const WCHAR *command,const WCHAR *cwd,void *env,DWORD flags,STARTUPINFOW *startup) {
    assert(lock_held && !wcscmp(exe,runeon_nwjs_wrapperW));
    assert(wcsstr(command,expected_mode) && !wcscmp(cwd,expected_cwd));
    assert(env==(void *)99 && flags==(CREATE_UNICODE_ENVIRONMENT|CREATE_NO_WINDOW));
    assert(startup->cb==sizeof(*startup));
    /* As create_process_params(): the given handles, or the parent's. */
    helper_params.dwFlags=startup->dwFlags;
    if(startup->dwFlags & STARTF_USESTDHANDLES) {
        helper_params.hStdInput=startup->hStdInput; helper_params.hStdOutput=startup->hStdOutput; helper_params.hStdError=startup->hStdError;
    } else {
        helper_params.hStdInput=parent.hStdInput; helper_params.hStdOutput=parent.hStdOutput; helper_params.hStdError=parent.hStdError;
    }
    return prepare_failure==2 ? NULL : &helper_params;
}
static NTSTATUS create_nt_process(HANDLE token,HANDLE debug,void *psa,void *tsa,DWORD flags,RTL_USER_PROCESS_PARAMETERS *p,RTL_USER_PROCESS_INFORMATION *out,CREATE_REST) {
    assert(lock_held && !token && !debug && !psa && !tsa && p==&helper_params && CREATE_REST_OK);
    memset(child_has,0,sizeof(child_has)); last_flags=flags; last_handles=handles;
    if(prepare_failure==3) return -1;
    if(flags & PROCESS_CREATE_FLAGS_INHERIT_HANDLES) {
        if(handles) {
            const struct proc_thread_attr *list=handles;
            assert(list->attr==PROC_THREAD_ATTRIBUTE_HANDLE_LIST && list->size%sizeof(HANDLE)==0);
            for(size_t i=0;i<list->size/sizeof(HANDLE);i++) inherit(((HANDLE *)list->value)[i]);
        } else for(size_t h=1;h<64;h++) inherit((HANDLE)h);
        inherit(p->hStdInput); inherit(p->hStdOutput); inherit(p->hStdError);
    }
    ++prepared; out->Process=(HANDLE)4; out->Thread=(HANDLE)5; return 0;
}
static void RtlDestroyProcessParameters(RTL_USER_PROCESS_PARAMETERS *p) { assert(p==&helper_params); }
static NTSTATUS NtResumeThread(HANDLE h,void *n) { assert(h==(HANDLE)5 && lock_held); ++resumed; return prepare_failure==4 || prepare_failure==5 ? -2 : 0; }
static NTSTATUS NtWaitForSingleObject(HANDLE h,BOOL alertable,LARGE_INTEGER *timeout) {
    assert(h==(HANDLE)4 && !alertable && lock_held);
    /* The first wait is bounded at 120 s; the one after terminating is not. */
    assert(waited ? !timeout : timeout && timeout->QuadPart==-1200000000LL);
    ++waited; return prepare_failure>=6 && (waited==1 || prepare_failure==8) ? -3 : 0; }
static NTSTATUS NtTerminateProcess(HANDLE h,NTSTATUS s) { assert(h==(HANDLE)4); return prepare_failure==5 || prepare_failure==7 ? -4 : 0; }
static void NtClose(HANDLE h) { assert(h==(HANDLE)4 || h==(HANDLE)5); }
'''
# create_nt_process() takes the caller's whole attribute list on newer bases,
# where every opt-in is also read by one function.
OLD_BASE = r'''
#define CREATE_REST HANDLE parent,unsigned short machine,void *handles,void *jobs
#define CREATE_REST_OK !parent && !machine && !jobs
'''
NEW_BASE = r'''
#define CREATE_REST const struct _PROC_THREAD_ATTRIBUTE_LIST *attrs
#define CREATE_REST_OK (!attrs || attrs->count==1)
#define handles ((void *)(attrs ? attrs->attrs : NULL))
#define runeon_launch_target_enabled(p) runeon_switch_enabled(p, L"RUNEON_LAUNCH_TARGET_V1")
struct _PROC_THREAD_ATTRIBUTE_LIST { DWORD mask, size, count, pad; size_t unk; struct proc_thread_attr attrs[1]; };
'''
PREPARE_TEST = r'''
static void put_name(const WCHAR *name, int extra) {
    pipe_bytes=wcslen(name)*sizeof(WCHAR)+extra; memset(pipe_data,0,sizeof(pipe_data));
    memcpy(pipe_data,name,wcslen(name)*sizeof(WCHAR));
}
/* Returns whether the name was taken; checks the swap when it was. */
static int target_taken(const WCHAR *name) {
    RTL_USER_PROCESS_PARAMETERS p={0}; WCHAR *image=(void *)1, *command;
    RtlInitUnicodeString(&p.ImagePathName,L"C:\\Games\\Example\\Launcher.exe");
    RtlInitUnicodeString(&p.CommandLine,L"\"C:\\Games\\Example\\Launcher.exe\" -x \"two words\"");
    if(name) put_name(name,0);
    command=runeon_launch_target_command(&p,(HANDLE)7,&image);
    if(!command) { assert(!image); return 0; }
    assert(!wcscmp(image,L"C:\\Games\\Example\\Player.exe")
           || !wcscmp(image,L"C:\\Games\\Example\\Player.EXE"));
    size_t n=wcslen(image);
    assert(command[0]=='"' && !wcsncmp(command+1,image,n) && !wcscmp(command+1+n,L"\" \"C:\\Games\\Example\\Launcher.exe\" -x \"two words\""));
    free(image); free(command); return 1;
}
static void check_target(void) {
    target_attributes=0;
    assert(target_taken(L"Player.exe")); assert(target_taken(L"Player.EXE"));
    const WCHAR *rejected[]={ L"..\\Player.exe", L"sub\\Player.exe", L"sub/Player.exe", L"C:Player.exe",
        L"Player..exe", L"\"Player.exe", L"Player.exe\n", L"Play\ter.exe", L"Player.dll", L"Player.exe ",
        L".exe", L"", L"Launcher.exe", L"LAUNCHER.EXE", L"Play*r.exe" };
    for(size_t i=0;i<ARRAY_SIZE(rejected);i++) assert(!target_taken(rejected[i]));
    put_name(L"Player.exe",1); assert(!target_taken(NULL));
    WCHAR big[MAX_PATH+1]; for(int i=0;i<MAX_PATH-4;i++) big[i]='a';
    wcscpy(big+MAX_PATH-4,L".exe"); assert(!target_taken(big));
    peek_failure=1; assert(!target_taken(L"Player.exe")); peek_failure=0;
    target_attributes=INVALID_FILE_ATTRIBUTES; assert(!target_taken(L"Player.exe"));
    target_attributes=FILE_ATTRIBUTE_DIRECTORY; assert(!target_taken(L"Player.exe"));
    target_attributes=FILE_ATTRIBUTE_REPARSE_POINT; assert(!target_taken(L"Player.exe"));
    target_attributes=0; target_dll=1; assert(!target_taken(L"Player.exe")); target_dll=0;
    target_machine=IMAGE_FILE_MACHINE_I386; assert(!target_taken(L"Player.exe"));
    machine=IMAGE_FILE_MACHINE_I386; assert(target_taken(L"Player.exe"));
    machine=target_machine=IMAGE_FILE_MACHINE_AMD64;
    fail=6; assert(!target_taken(L"Player.exe")); fail=0;
}
static void check_preparation(void) {
    RTL_USER_PROCESS_PARAMETERS p={0};
    RtlInitUnicodeString(&p.ImagePathName,L"C:\\Games\\Example\\game.exe");
    RtlInitUnicodeString(&p.CurrentDirectory.DosPath,L"C:\\Games\\Example");
    p.Environment=(void *)99;
    RTL_USER_PROCESS_PARAMETERS before=p;
    WCHAR command[]=L"helper --runtime d3d12on7-prepare -- original";
    for(prepare_failure=0;prepare_failure<9;prepare_failure++) {
        prepared=resumed=waited=lock_held=0;
        HANDLE mutex;
        runeon_prepare_lock(&p,&mutex);
        NTSTATUS status=runeon_run_prepare_helper(&p,command,mutex,FALSE,NULL,NULL);
        assert((status!=0)==(prepare_failure==5 || prepare_failure==7 || prepare_failure==8));
        assert(!memcmp(&p,&before,sizeof(p)));
        assert((mutex!=NULL)==(prepare_failure!=1));
        if(!prepare_failure || prepare_failure>=4) assert(prepared==1 && resumed==1);
        else assert(!prepared && !resumed && !waited);
        /* The caller retains the mutex through original creation. */
        assert(lock_held==(prepare_failure!=1));
    }
    prepare_failure=0;
    HANDLE mutex;
    WCHAR without_slash[80];
    runeon_prepare_lock(&p,&mutex); assert(mutex); wcscpy(without_slash,lock_name);
    expected_cwd=L"C:\\OtherWorkingDirectory\\";
    RtlInitUnicodeString(&p.CurrentDirectory.DosPath,expected_cwd);
    runeon_prepare_lock(&p,&mutex); assert(mutex && !wcscmp(without_slash,lock_name));
    RtlInitUnicodeString(&p.ImagePathName,L"c:\\games\\example\\other.exe");
    runeon_prepare_lock(&p,&mutex); assert(mutex && !wcscmp(without_slash,lock_name));
    RtlInitUnicodeString(&p.ImagePathName,L"C:\\Games\\Different\\game.exe");
    runeon_prepare_lock(&p,&mutex); assert(mutex && wcscmp(without_slash,lock_name));
    /* Route preparation runs through the same helper path; without the lock nothing runs. */
    expected_mode=L"launch-prepare"; prepared=resumed=waited=0;
    WCHAR route[]=L"helper --runtime launch-prepare -- original";
    assert(!runeon_run_prepare_helper(&p,route,mutex,TRUE,NULL,NULL) && prepared==1 && waited==1);
    /* Cancellation: only a route helper that exited on its own with ERROR_CANCELLED,
     * and only with the opt-in set to exactly "1". */
    const NTSTATUS cancelled=(NTSTATUS)(0xc0070000 | ERROR_CANCELLED);
    helper_exit=ERROR_CANCELLED; cancel=1; waited=0;
    assert(runeon_run_prepare_helper(&p,route,mutex,TRUE,NULL,NULL)==cancelled);
    assert((cancelled & 0xffff)==ERROR_CANCELLED && ((unsigned)cancelled>>16)==0xc007);
    waited=0; assert(!runeon_run_prepare_helper(&p,route,mutex,FALSE,NULL,NULL));
    for(cancel=0;cancel<=2;cancel+=2) { waited=0; assert(!runeon_run_prepare_helper(&p,route,mutex,TRUE,NULL,NULL)); }
    cancel=1;
    helper_exit=0; waited=0; assert(!runeon_run_prepare_helper(&p,route,mutex,TRUE,NULL,NULL));
    helper_exit=120; waited=0; assert(!runeon_run_prepare_helper(&p,route,mutex,TRUE,NULL,NULL));
    helper_exit=ERROR_CANCELLED;
    query_failure=1; waited=0; assert(!runeon_run_prepare_helper(&p,route,mutex,TRUE,NULL,NULL)); query_failure=0;
    /* A helper Wine ended after the 120 s bound cannot cancel; one it could not end fails as before. */
    prepare_failure=6; waited=0; assert(!runeon_run_prepare_helper(&p,route,mutex,TRUE,NULL,NULL));
    prepare_failure=7; waited=0; assert(runeon_run_prepare_helper(&p,route,mutex,TRUE,NULL,NULL)==-3);
    prepare_failure=0; cancel=0; helper_exit=0;
    /* Target: the pipe reaches the helper as standard output, and only a
     * helper that exited on its own within the bound with 0 is clean. */
    BOOL clean;
    /* Steam's own standard handles and another handle are inheritable; the
     * helper must still get the pipe alone, and only as its standard output. */
    parent.hStdInput=(HANDLE)41; parent.hStdOutput=(HANDLE)43; parent.hStdError=(HANDLE)42; expected_output=(HANDLE)8;
    inheritable[41]=inheritable[42]=inheritable[43]=inheritable[44]=1;
    clean=FALSE; waited=0; assert(!runeon_run_prepare_helper(&p,route,mutex,TRUE,(HANDLE)8,&clean) && clean);
    assert(child_has[8] && helper_params.hStdOutput==(HANDLE)8 && !helper_params.hStdInput && !helper_params.hStdError);
    for(int h=0;h<64;h++) if(h!=8) assert(!child_has[h]);
    assert(!inheritable[8]);
    /* Without a pipe nothing is inherited, as before. */
    waited=0; assert(!runeon_run_prepare_helper(&p,route,mutex,TRUE,NULL,&clean) && !last_flags && !last_handles);
    for(int h=0;h<64;h++) assert(!child_has[h]);
    /* The pipe cannot be made inheritable: no inheritance at all. */
    set_inherit_failure=1; waited=0;
    assert(!runeon_run_prepare_helper(&p,route,mutex,TRUE,(HANDLE)8,&clean) && !last_flags && !last_handles);
    for(int h=0;h<64;h++) assert(!child_has[h]);
    set_inherit_failure=0;
    /* A failed creation leaves the pipe uninheritable too. */
    prepare_failure=3; assert(!runeon_run_prepare_helper(&p,route,mutex,TRUE,(HANDLE)8,&clean) && !inheritable[8]);
    prepare_failure=0;
    helper_exit=120; clean=FALSE; waited=0; assert(!runeon_run_prepare_helper(&p,route,mutex,TRUE,(HANDLE)8,&clean) && !clean);
    helper_exit=0; prepare_failure=6; clean=FALSE; waited=0;
    assert(!runeon_run_prepare_helper(&p,route,mutex,TRUE,(HANDLE)8,&clean) && !clean);
    prepare_failure=0; query_failure=1; clean=FALSE; waited=0;
    assert(!runeon_run_prepare_helper(&p,route,mutex,TRUE,(HANDLE)8,&clean) && !clean);
    query_failure=0; helper_exit=ERROR_CANCELLED; cancel=1; clean=FALSE; waited=0;
    assert(runeon_run_prepare_helper(&p,route,mutex,TRUE,(HANDLE)8,&clean)==cancelled && !clean);
    cancel=0; helper_exit=0; expected_output=NULL;
    target=1; assert(runeon_launch_target_enabled(&p)); target=2; assert(!runeon_launch_target_enabled(&p));
    target=0; assert(!runeon_launch_target_enabled(&p));
    check_target();
    lock_held=0; prepared=0;
    assert(!runeon_run_prepare_helper(&p,route,NULL,TRUE,NULL,NULL) && !prepared);
}
'''

def main():
    source = (Path(sys.argv[1])/'dlls/kernelbase/process.c').read_text()
    begin=source.index('static const WCHAR runeon_nwjs_wrapperW')
    new_base='struct _PROC_THREAD_ATTRIBUTE_LIST attrs =' in source
    end=source.index('\n\n/* Keep the directory locked' if new_base else '\n\nstatic BOOL is_steamwebhelper_command',begin)
    function=source[begin:end]
    # POSIX wprintf uses %ls where Windows uses %s for wide strings.
    function=function.replace('L"\\"%s\\" --runtime %s -- %s"','L"\\"%ls\\" --runtime %ls -- %ls"')
    with tempfile.TemporaryDirectory(prefix='wine-launch-check-') as directory:
        c=Path(directory)/'check.c'; binary=Path(directory)/'check'
        gate_begin=source.index('BOOL allow_guard =')
        gate=source[gate_begin:source.index(';',gate_begin)+1]
        prep_start=source.index('static void runeon_prepare_lock(')
        prep_end=source.index('\n/**********************************************************************',prep_start)
        preparation=source[prep_start:prep_end].replace('L"\\"%s\\" %s"','L"\\"%ls\\" %ls"')
        test=TEST.replace('GATE_EXPRESSION',gate).replace('    struct startup startup = {0};','    check_preparation();\n    struct startup startup = {0};')
        c.write_text(PRELUDE+function+PREPARE_PRELUDE.replace('BASE_DECLARATIONS',NEW_BASE if new_base else OLD_BASE)+preparation+PREPARE_TEST+test)
        subprocess.run(['cc','-std=c11','-Wall','-Wextra','-Werror','-Wno-unused-parameter',str(c),'-o',str(binary)],check=True)
        subprocess.run([str(binary)],check=True)
    # A cancelled preparation must leave CreateProcessInternalW() before the
    # original child is created, and only the route helper may cancel.
    create=source.index('BOOL WINAPI DECLSPEC_HOTPATCH CreateProcessInternalW(')
    route_call=source.index('runeon_run_prepare_helper( params, launch_cmdline, guard_mutex, TRUE,\n',create)
    source.index('runeon_run_prepare_helper( params, nwjs_cmdline, guard_mutex, FALSE, NULL, NULL ))) goto done;',create)
    child=source.index('create_nt_process( token, debug',create)
    assert route_call < child
    # The pipe exists only for the route helper; the swap and closing both
    # ends come after every helper and before the original child.
    if new_base: source.index('runeon_switch_enabled( params, L"RUNEON_LAUNCH_TARGET_V1" )\n',create)
    pipe=source.index('!CreatePipe( &target_read, &target_write, NULL, 0 )',create)
    swap=source.index('RtlInitUnicodeString( &params->ImagePathName, target_image );',create)
    closed=source.index('if (target_write) CloseHandle( target_write );\n            target_read = target_write = NULL;',create)
    assert pipe < route_call < swap < closed < child
if __name__ == '__main__': main()
