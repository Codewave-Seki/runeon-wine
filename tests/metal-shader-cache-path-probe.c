/* LGPL-2.1-or-later. Creates pipelines through Metal and reports how long that
 * takes, to check the per-program Metal shader cache directory (0214). macOS
 * under Rosetta only; it has to be run by hand. Build with -std=gnu17 (the Vulkan
 * entry points are called through an unprototyped pointer):
 *
 *   reg add HKCU\Software\Wine\AppDefaults\<probe>.exe\Runeon
 *       /v MetalShaderCacheOwnDirectory /t REG_DWORD /d 1
 *   WINEDEBUG=err+seh wine <probe>.exe MODE [window] [seed=N] [hold=SECONDS]
 *
 * MODE is one of
 *   none    touches no graphics interface
 *   vulkan  eight compute pipelines through vulkan-1.dll (MoltenVK)
 *   d3d11   one compute shader, run and read back, and with "window" a swap
 *           chain presented and read back (D3DMetal, or whatever d3d11.dll is)
 *   child   runs a copy of itself with the remaining arguments
 * "window" creates a window first, which makes AppKit touch a Metal device.
 * The same seed on a second run must find the pipelines in Metal's cache.
 *
 * Expected with the policy: one RUNEON_METAL_SHADER_CACHE_PATH active marker,
 * *.data files in that directory of $(getconf DARWIN_USER_CACHE_DIR)runeon-metal,
 * and a second run much faster than the first. Without it: no marker and no
 * such directory. Does not read the cache directory itself; seeds used once
 * stay cached until that directory, or Metal's default one, is removed. */
#define COBJMACROS
#include <windows.h>
#include <initguid.h>
#include <d3d11.h>
#include <d3dcompiler.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static unsigned int failures;
#define CHECK(condition, ...) do { if (!(condition)) { printf("FAIL: "); printf(__VA_ARGS__); printf("\n"); ++failures; } } while (0)

static HWND window;

static double now(void)
{
    LARGE_INTEGER time, freq;
    QueryPerformanceCounter(&time);
    QueryPerformanceFrequency(&freq);
    return time.QuadPart * 1000.0 / freq.QuadPart;
}

static void pump(void)
{
    MSG msg;
    while (PeekMessageA(&msg, NULL, 0, 0, PM_REMOVE)) DispatchMessageA(&msg);
}

/* The few Vulkan declarations needed. */
typedef struct { uint32_t type; const void *next; uint32_t flags; const void *app; uint32_t layers; const void *layer_names;
                 uint32_t exts; const void *ext_names; } VkInstanceInfo;
typedef struct { uint32_t type; const void *next; uint32_t flags, family, count; const float *priorities; } VkQueueInfo;
typedef struct { uint32_t type; const void *next; uint32_t flags, queues; const VkQueueInfo *queue; uint32_t layers; const void *layer_names;
                 uint32_t exts; const void *ext_names, *features; } VkDeviceInfo;
typedef struct { uint32_t type; const void *next; uint32_t flags; size_t size; const uint32_t *code; } VkShaderInfo;
typedef struct { uint32_t binding, type, count, stages; const void *samplers; } VkBinding;
typedef struct { uint32_t type; const void *next; uint32_t flags, count; const VkBinding *bindings; } VkSetLayoutInfo;
typedef struct { uint32_t type; const void *next; uint32_t flags, count; const uint64_t *layouts; uint32_t ranges; const void *range; } VkLayoutInfo;
typedef struct { uint32_t type; const void *next; uint32_t flags, stage; uint64_t module; const char *name; const void *spec; } VkStageInfo;
typedef struct { uint32_t type; const void *next; uint32_t flags; VkStageInfo stage; uint64_t layout, base; int32_t index; } VkPipelineInfo;
typedef int32_t (WINAPI *vk_fn)();

#define OPS 1500

/* float x = data; repeat OPS times: x = x * constant(seed) + constant(seed); data = x; */
static size_t build_spirv(uint32_t *code, uint32_t seed)
{
    enum { MAIN = 1, VOID_T, FUNC_T, FLOAT_T, UINT_T, STRUCT_T, PTR_STRUCT, PTR_FLOAT, VAR, ZERO, LABEL, CHAIN, CONSTS };
    uint32_t loaded = CONSTS + OPS, id = loaded + 1, prev = loaded, i, n = 0;
#define OP(op, count, ...) do { uint32_t words[] = { ((uint32_t)(count) << 16) | (op), ##__VA_ARGS__ }; \
        memcpy(code + n, words, sizeof(words)); n += sizeof(words) / 4; } while (0)
    OP(0x0203, 0x0723, 0x10000, 0, loaded + 1 + 2 * OPS, 0);
    OP(17, 2, 1);                                                    /* Capability Shader */
    OP(14, 3, 0, 1);                                                 /* MemoryModel Logical GLSL450 */
    OP(15, 5, 5, MAIN, 0x6e69616d, 0);                               /* EntryPoint GLCompute "main" */
    OP(16, 6, MAIN, 17, 1, 1, 1);                                    /* LocalSize */
    OP(71, 3, STRUCT_T, 3);                                          /* BufferBlock */
    OP(72, 5, STRUCT_T, 0, 35, 0);                                   /* Offset */
    OP(71, 4, VAR, 34, 0);                                           /* DescriptorSet */
    OP(71, 4, VAR, 33, 0);                                           /* Binding */
    OP(19, 2, VOID_T);
    OP(33, 3, FUNC_T, VOID_T);
    OP(22, 3, FLOAT_T, 32);
    OP(21, 4, UINT_T, 32, 0);
    OP(30, 3, STRUCT_T, FLOAT_T);
    OP(32, 4, PTR_STRUCT, 2, STRUCT_T);
    OP(32, 4, PTR_FLOAT, 2, FLOAT_T);
    OP(59, 4, PTR_STRUCT, VAR, 2);
    OP(43, 4, UINT_T, ZERO, 0);
    for (i = 0; i < OPS; i++) OP(43, 4, FLOAT_T, CONSTS + i, 0x3f800000 + (seed * OPS + i) % 0x700000);
    OP(54, 5, VOID_T, MAIN, 0, FUNC_T);
    OP(248, 2, LABEL);
    OP(65, 5, PTR_FLOAT, CHAIN, VAR, ZERO);
    OP(61, 4, FLOAT_T, loaded, CHAIN);
    for (i = 0; i < OPS; i++)
    {
        OP(133, 5, FLOAT_T, id, prev, CONSTS + i);                   /* FMul */
        OP(129, 5, FLOAT_T, id + 1, id, CONSTS + (i * 7 + 3) % OPS); /* FAdd */
        prev = id + 1;
        id += 2;
    }
    OP(62, 3, CHAIN, prev);
    OP(253, 1);
    OP(56, 1);
#undef OP
    return n * 4;
}

static void run_vulkan(uint32_t seed)
{
    HMODULE vulkan = LoadLibraryA("vulkan-1.dll");
    static uint32_t code[100 + OPS * 14];
    VkInstanceInfo instance_info = { 1 };
    float priority = 1.0f;
    VkQueueInfo queue_info = { 2, NULL, 0, 0, 1, &priority };
    VkDeviceInfo device_info = { 3, NULL, 0, 1, &queue_info };
    VkBinding binding = { 0, 7 /* storage buffer */, 1, 0x20 /* compute */, NULL };
    VkSetLayoutInfo set_info = { 32, NULL, 0, 1, &binding };
    VkLayoutInfo layout_info = { 30, NULL, 0, 1 };
    VkShaderInfo shader_info = { 16, NULL, 0, 0, code };
    VkPipelineInfo info = { 29 };
    void *instance = NULL, *gpu = NULL, *device = NULL;
    uint64_t set_layout = 0, layout = 0, shader = 0, pipeline = 0;
    uint32_t count = 1, i;
    double start;
    int32_t res;

    CHECK(vulkan, "vulkan-1.dll: error %lu", GetLastError());
    if (!vulkan) return;
#define VK(name) ((vk_fn)(void *)GetProcAddress(vulkan, #name))
    res = VK(vkCreateInstance)(&instance_info, NULL, &instance);
    CHECK(!res, "vkCreateInstance %d", (int)res);
    if (res) return;
    res = VK(vkEnumeratePhysicalDevices)(instance, &count, &gpu);
    CHECK(res >= 0 && count, "vkEnumeratePhysicalDevices %d", (int)res);
    if (res < 0 || !count) return;
    res = VK(vkCreateDevice)(gpu, &device_info, NULL, &device);
    CHECK(!res, "vkCreateDevice %d", (int)res);
    if (res) return;
    res = VK(vkCreateDescriptorSetLayout)(device, &set_info, NULL, &set_layout);
    CHECK(!res, "vkCreateDescriptorSetLayout %d", (int)res);
    layout_info.layouts = &set_layout;
    res = VK(vkCreatePipelineLayout)(device, &layout_info, NULL, &layout);
    CHECK(!res, "vkCreatePipelineLayout %d", (int)res);
    start = now();
    for (i = 0; i < 8; i++)
    {
        shader_info.size = build_spirv(code, seed * 8 + i);
        res = VK(vkCreateShaderModule)(device, &shader_info, NULL, &shader);
        CHECK(!res, "vkCreateShaderModule %d", (int)res);
        info.stage.type = 18;
        info.stage.stage = 0x20;
        info.stage.module = shader;
        info.stage.name = "main";
        info.layout = layout;
        info.index = -1;
        pipeline = 0;
        res = VK(vkCreateComputePipelines)(device, (uint64_t)0, 1, &info, NULL, &pipeline);
        CHECK(!res && pipeline, "vkCreateComputePipelines %d", (int)res);
    }
    printf("vulkan pipelines_ms=%.1f\n", now() - start);
#undef VK
}

static void run_d3d11(uint32_t seed)
{
    HMODULE d3d11 = LoadLibraryA("d3d11.dll"), compiler = LoadLibraryA("d3dcompiler_47.dll");
    HRESULT (WINAPI *create)(IDXGIAdapter *, D3D_DRIVER_TYPE, HMODULE, UINT, const D3D_FEATURE_LEVEL *, UINT, UINT,
                             const DXGI_SWAP_CHAIN_DESC *, IDXGISwapChain **, ID3D11Device **, D3D_FEATURE_LEVEL *,
                             ID3D11DeviceContext **);
    HRESULT (WINAPI *compile)(const void *, SIZE_T, const char *, const D3D_SHADER_MACRO *, ID3DInclude *, const char *,
                              const char *, UINT, UINT, ID3DBlob **, ID3DBlob **);
    D3D11_BUFFER_DESC desc = { 16, D3D11_USAGE_DEFAULT, D3D11_BIND_UNORDERED_ACCESS, 0, 0, 0 };
    D3D11_UNORDERED_ACCESS_VIEW_DESC uav_desc = { DXGI_FORMAT_R32_UINT, D3D11_UAV_DIMENSION_BUFFER, { .Buffer = { 0, 4, 0 } } };
    DXGI_SWAP_CHAIN_DESC swap_desc = { { 64, 64, { 60, 1 }, DXGI_FORMAT_R8G8B8A8_UNORM, 0, 0 }, { 1, 0 },
                                       DXGI_USAGE_RENDER_TARGET_OUTPUT, 1, window, TRUE, 0, 0 };
    static const float red[4] = { 1.0f, 0.0f, 0.0f, 1.0f };
    ID3D11Device *device = NULL;
    ID3D11DeviceContext *context = NULL;
    IDXGISwapChain *swapchain = NULL;
    ID3D11Buffer *buffer = NULL, *staging = NULL;
    ID3D11UnorderedAccessView *uav = NULL;
    ID3D11ComputeShader *shader = NULL;
    D3D11_MAPPED_SUBRESOURCE map;
    ID3DBlob *blob = NULL;
    char source[4096];
    UINT expected = 0, i, n;
    double start;
    HRESULT hr;

    create = d3d11 ? (void *)GetProcAddress(d3d11, "D3D11CreateDeviceAndSwapChain") : NULL;
    compile = compiler ? (void *)GetProcAddress(compiler, "D3DCompile") : NULL;
    CHECK(create && compile, "d3d11 %p, compiler %p", d3d11, compiler);
    if (!create || !compile) return;
    n = sprintf(source, "RWBuffer<uint> o : register(u0);\n[numthreads(1,1,1)] void main() {\n uint x = o[1];\n");
    for (i = 0; i < 50; i++)
    {
        n += sprintf(source + n, " x = x * %uu + %uu;\n", seed * 2 + 3 + i, seed + i);
        expected = expected * (seed * 2 + 3 + i) + seed + i;
    }
    sprintf(source + n, " o[0] = x;\n}\n");
    hr = compile(source, strlen(source), NULL, NULL, NULL, "main", "cs_5_0", 0, 0, &blob, NULL);
    CHECK(hr == S_OK, "D3DCompile %08lx", hr);
    if (hr) return;
    hr = create(NULL, D3D_DRIVER_TYPE_HARDWARE, NULL, 0, NULL, 0, D3D11_SDK_VERSION, window ? &swap_desc : NULL,
                window ? &swapchain : NULL, &device, NULL, &context);
    CHECK(hr == S_OK, "D3D11CreateDeviceAndSwapChain %08lx", hr);
    if (hr) return;

    start = now();
    hr = ID3D11Device_CreateComputeShader(device, ID3D10Blob_GetBufferPointer(blob), ID3D10Blob_GetBufferSize(blob), NULL, &shader);
    CHECK(hr == S_OK, "CreateComputeShader %08lx", hr);
    if (hr) return;
    hr = ID3D11Device_CreateBuffer(device, &desc, NULL, &buffer);
    CHECK(hr == S_OK, "CreateBuffer %08lx", hr);
    desc.Usage = D3D11_USAGE_STAGING;
    desc.BindFlags = 0;
    desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    hr = ID3D11Device_CreateBuffer(device, &desc, NULL, &staging);
    CHECK(hr == S_OK, "CreateBuffer staging %08lx", hr);
    hr = ID3D11Device_CreateUnorderedAccessView(device, (ID3D11Resource *)buffer, &uav_desc, &uav);
    CHECK(hr == S_OK, "CreateUnorderedAccessView %08lx", hr);
    if (hr) return;
    ID3D11DeviceContext_CSSetShader(context, shader, NULL, 0);
    ID3D11DeviceContext_CSSetUnorderedAccessViews(context, 0, 1, &uav, NULL);
    ID3D11DeviceContext_Dispatch(context, 1, 1, 1);
    ID3D11DeviceContext_CopyResource(context, (ID3D11Resource *)staging, (ID3D11Resource *)buffer);
    hr = ID3D11DeviceContext_Map(context, (ID3D11Resource *)staging, 0, D3D11_MAP_READ, 0, &map);
    CHECK(hr == S_OK, "Map %08lx", hr);
    if (!hr)
    {
        CHECK(*(UINT *)map.pData == expected, "compute result %08x, expected %08x", *(UINT *)map.pData, expected);
        ID3D11DeviceContext_Unmap(context, (ID3D11Resource *)staging, 0);
    }
    printf("d3d11 compute_ms=%.1f\n", now() - start);

    if (swapchain)
    {
        D3D11_TEXTURE2D_DESC texture_desc;
        ID3D11Texture2D *target = NULL, *copy = NULL;
        ID3D11RenderTargetView *rtv = NULL;

        hr = IDXGISwapChain_GetBuffer(swapchain, 0, &IID_ID3D11Texture2D, (void **)&target);
        CHECK(hr == S_OK, "GetBuffer %08lx", hr);
        if (hr) return;
        hr = ID3D11Device_CreateRenderTargetView(device, (ID3D11Resource *)target, NULL, &rtv);
        CHECK(hr == S_OK, "CreateRenderTargetView %08lx", hr);
        if (hr) return;
        for (i = 0; i < 30; i++)
        {
            ID3D11DeviceContext_ClearRenderTargetView(context, rtv, red);
            if (i == 29)
            {
                ID3D11Texture2D_GetDesc(target, &texture_desc);
                texture_desc.Usage = D3D11_USAGE_STAGING;
                texture_desc.BindFlags = texture_desc.MiscFlags = 0;
                texture_desc.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
                hr = ID3D11Device_CreateTexture2D(device, &texture_desc, NULL, &copy);
                CHECK(hr == S_OK, "CreateTexture2D %08lx", hr);
                if (hr) return;
                ID3D11DeviceContext_CopyResource(context, (ID3D11Resource *)copy, (ID3D11Resource *)target);
                hr = ID3D11DeviceContext_Map(context, (ID3D11Resource *)copy, 0, D3D11_MAP_READ, 0, &map);
                CHECK(hr == S_OK && *(UINT *)map.pData == 0xff0000ff, "pixel map %08lx", hr);
                ID3D11DeviceContext_Unmap(context, (ID3D11Resource *)copy, 0);
            }
            hr = IDXGISwapChain_Present(swapchain, 0, 0);
            CHECK(SUCCEEDED(hr), "Present %08lx", hr);
            pump();
        }
        printf("d3d11 presented\n");
    }
}

static int run_child(int argc, char **argv)
{
    PROCESS_INFORMATION process;
    STARTUPINFOA startup = { sizeof(startup) };
    char module[MAX_PATH], command[2 * MAX_PATH];
    DWORD code = 1;
    int i, n;

    GetModuleFileNameA(NULL, module, MAX_PATH);
    n = sprintf(command, "\"%s\"", module);
    for (i = 2; i < argc && n < MAX_PATH + 64; i++) n += sprintf(command + n, " %.60s", argv[i]);
    if (!CreateProcessA(NULL, command, NULL, NULL, TRUE, 0, NULL, NULL, &startup, &process))
    {
        printf("FAIL: CreateProcess %lu\n", GetLastError());
        return 1;
    }
    WaitForSingleObject(process.hProcess, INFINITE);
    GetExitCodeProcess(process.hProcess, &code);
    return code;
}

int main(int argc, char **argv)
{
    const char *mode = argc > 1 ? argv[1] : "none";
    uint32_t seed = 0, hold = 0;
    int i;

    setvbuf(stdout, NULL, _IONBF, 0);
    if (!strcmp(mode, "child")) return run_child(argc, argv);
    for (i = 2; i < argc; i++)
    {
        if (!strncmp(argv[i], "seed=", 5)) seed = atoi(argv[i] + 5);
        else if (!strncmp(argv[i], "hold=", 5)) hold = atoi(argv[i] + 5);
        else if (!strcmp(argv[i], "window"))
        {
            window = CreateWindowA("static", "probe", WS_OVERLAPPEDWINDOW | WS_VISIBLE, 100, 100, 200, 120, 0, 0, 0, 0);
            CHECK(window, "CreateWindow %lu", GetLastError());
            pump();
        }
    }
    if (!strcmp(mode, "vulkan")) run_vulkan(seed);
    else if (!strcmp(mode, "d3d11")) run_d3d11(seed);
    for (i = 0; i < (int)hold * 10; i++)
    {
        pump();
        Sleep(100);
    }
    if (window) CHECK(DestroyWindow(window), "DestroyWindow %lu", GetLastError());
    printf("%u failures\n", failures);
    return failures ? 1 : 0;
}
