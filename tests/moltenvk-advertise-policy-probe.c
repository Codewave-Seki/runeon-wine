/* LGPL-2.1-or-later. Reports whether MoltenVK reports depthBounds and
 * shaderCullDistance in this process, to check that the per-program policy
 * MoltenVKAdvertiseDepthBoundsCullDistance (0218) reaches only the program it
 * is set for. macOS with the patched MoltenVK of this runtime; it has to be run
 * by hand. Build with -std=gnu17 (the Vulkan entry points are called through an
 * unprototyped pointer), copy the probe under two names, set the policy for
 * either, and run:
 *
 *   reg add HKCU\Software\Wine\AppDefaults\<name>.exe\Runeon
 *       /v MoltenVKAdvertiseDepthBoundsCullDistance /t REG_DWORD /d 1
 *   wine parent.exe [C:\path\child.exe]
 *
 * Each process prints "<exe>: depthBounds D shaderCullDistance C", then the
 * parent runs the child, if given, and waits for it. Expected: 1 1 for a
 * program with the policy, 0 0 without it (on GPUs without a Metal depth
 * bounds test; Apple10 GPUs report depthBounds 1 regardless), whatever the
 * parent had; a value of MVK_CONFIG_ADVERTISE_DEPTH_BOUNDS_CULL_DISTANCE set
 * before Wine starts is kept, in the parent and the child. Does not check
 * that rendering works. */
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

typedef struct { uint32_t type; const void *next; uint32_t flags; const void *app; uint32_t layers; const void *layer_names;
                 uint32_t exts; const void *ext_names; } VkInstanceInfo;
typedef int32_t (WINAPI *vk_fn)();

int main(int argc, char **argv)
{
    HMODULE vulkan = LoadLibraryA("vulkan-1.dll");
    VkInstanceInfo instance_info = { 1 };
    void *instance = NULL, *gpu = NULL;
    uint32_t count = 1, features[55] = { 0 }; /* VkPhysicalDeviceFeatures */
    char name[MAX_PATH];
    STARTUPINFOA si = { sizeof(si) };
    PROCESS_INFORMATION pi;
    DWORD code = 0;

    GetModuleFileNameA(NULL, name, sizeof(name));
    if (!vulkan)
    {
        printf("%s: vulkan-1.dll error %lu\n", name, GetLastError());
        return 1;
    }
#define VK(fn) ((vk_fn)(void *)GetProcAddress(vulkan, #fn))
    if (VK(vkCreateInstance)(&instance_info, NULL, &instance) || VK(vkEnumeratePhysicalDevices)(instance, &count, &gpu) < 0 || !count)
    {
        printf("%s: no Vulkan device\n", name);
        return 1;
    }
    VK(vkGetPhysicalDeviceFeatures)(gpu, features);
    /* depthBounds and shaderCullDistance are the 15th and the 39th member */
    printf("%s: depthBounds %u shaderCullDistance %u\n", strrchr(name, '\\') + 1, features[14], features[38]);
    fflush(stdout);
    if (argc < 2) return 0;
    if (!CreateProcessA(argv[1], NULL, NULL, NULL, TRUE, 0, NULL, NULL, &si, &pi))
    {
        printf("CreateProcess %s: error %lu\n", argv[1], GetLastError());
        return 1;
    }
    WaitForSingleObject(pi.hProcess, INFINITE);
    GetExitCodeProcess(pi.hProcess, &code);
    return code;
}
