#define UNICODE
#define _UNICODE
#include <windows.h>
#include <d3dcompiler.h>
#include <wchar.h>

static HMODULE self_module;
static HMODULE original_module;
static pD3DCompile original_D3DCompile;
static INIT_ONCE original_once = INIT_ONCE_STATIC_INIT;

static BOOL WINAPI load_original(PINIT_ONCE once, PVOID parameter, PVOID *context) {
    wchar_t path[MAX_PATH];
    UINT length;
    (void)once;
    (void)parameter;
    (void)context;
    length = GetSystemDirectoryW(path, MAX_PATH);
    if (!length || length >= MAX_PATH) return FALSE;
    if (wcscat_s(path, MAX_PATH, L"\\d3dcompiler_47.dll") != 0) return FALSE;
    original_module = LoadLibraryW(path);
    if (!original_module) return FALSE;
    original_D3DCompile = (pD3DCompile)GetProcAddress(original_module, "D3DCompile");
    return original_D3DCompile != NULL;
}

static DWORD WINAPI load_patch(LPVOID parameter) {
    wchar_t path[MAX_PATH];
    wchar_t *slash;
    HMODULE patch;
    (void)parameter;
    if (!GetModuleFileNameW(self_module, path, MAX_PATH)) return 0;
    slash = wcsrchr(path, L'\\');
    if (!slash) return 0;
    *slash = L'\0';
    if (wcscat_s(path, MAX_PATH, L"\\RussianPatchTest.dll") != 0) return 0;
    patch = LoadLibraryW(path);
    (void)patch;
    return 0;
}

#pragma comment(linker, "/EXPORT:D3DCompile=D3DCompileForward")
HRESULT WINAPI D3DCompileForward(
    LPCVOID pSrcData,
    SIZE_T SrcDataSize,
    LPCSTR pSourceName,
    CONST D3D_SHADER_MACRO *pDefines,
    ID3DInclude *pInclude,
    LPCSTR pEntrypoint,
    LPCSTR pTarget,
    UINT Flags1,
    UINT Flags2,
    ID3DBlob **ppCode,
    ID3DBlob **ppErrorMsgs) {
    if (!InitOnceExecuteOnce(&original_once, load_original, NULL, NULL)) return E_FAIL;
    return original_D3DCompile(pSrcData, SrcDataSize, pSourceName, pDefines, pInclude,
                               pEntrypoint, pTarget, Flags1, Flags2, ppCode, ppErrorMsgs);
}

BOOL WINAPI DllMain(HINSTANCE instance, DWORD reason, LPVOID reserved) {
    HANDLE thread;
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        self_module = instance;
        DisableThreadLibraryCalls(instance);
        thread = CreateThread(NULL, 0, load_patch, NULL, 0, NULL);
        if (thread) CloseHandle(thread);
    }
    return TRUE;
}
