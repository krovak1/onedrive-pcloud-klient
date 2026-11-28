// Overlay ikony stavu synchronizace v Průzkumníku Windows (OneDrive Klient / pCloud Klient).
// Tři COM objekty IShellIconOverlayIdentifier (synchronizováno / probíhá / chyba). Stav čtou ze souboru
// %LOCALAPPDATA%\<stav>\state.json, který zapisuje aplikace. Překlad: viz build.sh (mingw-w64).
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>
#include <shlobj.h>
#include <shlwapi.h>
#include <olectl.h>

#include <fstream>
#include <sstream>

#include "overlay_logic.h"
#include BRAND_HEADER

static HMODULE g_module = nullptr;
static LONG g_locks = 0;

// ---------------------------------------------------------------- sdílený stav (cache souboru)
static CRITICAL_SECTION g_cs;
static od::State g_state;
static FILETIME g_mtime = {};
static ULONGLONG g_checked = 0;

static std::wstring state_path()
{
    PWSTR base = nullptr;
    std::wstring p;
    if (SUCCEEDED(SHGetKnownFolderPath(FOLDERID_LocalAppData, 0, nullptr, &base))) {
        p = std::wstring(base) + L"\\" + OVERLAY_STATE_DIR + L"\\state.json";
    }
    CoTaskMemFree(base);
    return p;
}

static od::Kind lookup(const std::wstring &path)
{
    EnterCriticalSection(&g_cs);
    ULONGLONG now = GetTickCount64();
    if (now - g_checked > 600) {
        g_checked = now;
        const std::wstring f = state_path();
        WIN32_FILE_ATTRIBUTE_DATA a;
        if (!f.empty() && GetFileAttributesExW(f.c_str(), GetFileExInfoStandard, &a)) {
            if (CompareFileTime(&a.ftLastWriteTime, &g_mtime) != 0) {
                std::ifstream in(f.c_str(), std::ios::binary);
                std::stringstream ss;
                ss << in.rdbuf();
                od::State st;
                if (od::parse(ss.str(), st)) {
                    g_state = st;
                    g_mtime = a.ftLastWriteTime;
                }
            }
        } else {
            g_state = od::State();
        }
    }
    od::Kind k = od::classify(g_state, path);
    LeaveCriticalSection(&g_cs);
    return k;
}

// ---------------------------------------------------------------- COM objekt
class Overlay : public IShellIconOverlayIdentifier
{
public:
    explicit Overlay(od::Kind kind) : m_kind(kind) { InterlockedIncrement(&g_locks); }
    virtual ~Overlay() { InterlockedDecrement(&g_locks); }

    STDMETHODIMP QueryInterface(REFIID riid, void **out) override
    {
        if (riid == IID_IUnknown || riid == IID_IShellIconOverlayIdentifier) {
            *out = static_cast<IShellIconOverlayIdentifier *>(this);
            AddRef();
            return S_OK;
        }
        *out = nullptr;
        return E_NOINTERFACE;
    }
    STDMETHODIMP_(ULONG) AddRef() override { return InterlockedIncrement(&m_ref); }
    STDMETHODIMP_(ULONG) Release() override
    {
        ULONG r = InterlockedDecrement(&m_ref);
        if (r == 0) delete this;
        return r;
    }

    STDMETHODIMP IsMemberOf(PCWSTR path, DWORD) override
    {
        return path && lookup(path) == m_kind ? S_OK : S_FALSE;
    }

    STDMETHODIMP GetOverlayInfo(PWSTR iconFile, int maxChars, int *index, DWORD *flags) override
    {
        wchar_t dll[MAX_PATH];
        if (!GetModuleFileNameW(g_module, dll, MAX_PATH)) return E_FAIL;
        PathRemoveFileSpecW(dll);
        const wchar_t *name = m_kind == od::Synced ? L"overlay-synced.ico"
                              : m_kind == od::Syncing ? L"overlay-syncing.ico" : L"overlay-error.ico";
        std::wstring full = std::wstring(dll) + L"\\" + name;
        if ((int)full.size() >= maxChars) return E_FAIL;
        wcscpy(iconFile, full.c_str());
        *index = 0;
        *flags = ISIOI_ICONFILE | ISIOI_ICONINDEX;
        return S_OK;
    }

    STDMETHODIMP GetPriority(int *priority) override
    {
        *priority = 0;
        return S_OK;
    }

private:
    LONG m_ref = 1;
    od::Kind m_kind;
};

class Factory : public IClassFactory
{
public:
    explicit Factory(od::Kind k) : m_kind(k) {}
    virtual ~Factory() {}
    STDMETHODIMP QueryInterface(REFIID riid, void **out) override
    {
        if (riid == IID_IUnknown || riid == IID_IClassFactory) {
            *out = static_cast<IClassFactory *>(this);
            AddRef();
            return S_OK;
        }
        *out = nullptr;
        return E_NOINTERFACE;
    }
    STDMETHODIMP_(ULONG) AddRef() override { return InterlockedIncrement(&m_ref); }
    STDMETHODIMP_(ULONG) Release() override
    {
        ULONG r = InterlockedDecrement(&m_ref);
        if (r == 0) delete this;
        return r;
    }
    STDMETHODIMP CreateInstance(IUnknown *outer, REFIID riid, void **out) override
    {
        if (outer) return CLASS_E_NOAGGREGATION;
        Overlay *o = new (std::nothrow) Overlay(m_kind);
        if (!o) return E_OUTOFMEMORY;
        HRESULT hr = o->QueryInterface(riid, out);
        o->Release();
        return hr;
    }
    STDMETHODIMP LockServer(BOOL) override { return S_OK; }

private:
    LONG m_ref = 1;
    od::Kind m_kind;
};

// ---------------------------------------------------------------- exporty DLL
struct Entry { const CLSID *clsid; od::Kind kind; const wchar_t *suffix; };
static const Entry ENTRIES[] = {
    {&CLSID_Synced, od::Synced, L"1Synced"},
    {&CLSID_Syncing, od::Syncing, L"2Syncing"},
    {&CLSID_Error, od::Error, L"3Error"},
};

BOOL WINAPI DllMain(HINSTANCE h, DWORD reason, LPVOID)
{
    if (reason == DLL_PROCESS_ATTACH) {
        g_module = h;
        DisableThreadLibraryCalls(h);
        InitializeCriticalSection(&g_cs);
    } else if (reason == DLL_PROCESS_DETACH) {
        DeleteCriticalSection(&g_cs);
    }
    return TRUE;
}

extern "C" STDAPI DllGetClassObject(REFCLSID clsid, REFIID riid, void **out)
{
    for (const Entry &e : ENTRIES) {
        if (IsEqualCLSID(clsid, *e.clsid)) {
            Factory *f = new (std::nothrow) Factory(e.kind);
            if (!f) return E_OUTOFMEMORY;
            HRESULT hr = f->QueryInterface(riid, out);
            f->Release();
            return hr;
        }
    }
    return CLASS_E_CLASSNOTAVAILABLE;
}

extern "C" STDAPI DllCanUnloadNow() { return g_locks == 0 ? S_OK : S_FALSE; }

static bool set_value(HKEY root, const std::wstring &key, const wchar_t *name, const std::wstring &value)
{
    HKEY k;
    if (RegCreateKeyExW(root, key.c_str(), 0, nullptr, 0, KEY_WRITE | KEY_WOW64_64KEY, nullptr, &k, nullptr) != ERROR_SUCCESS)
        return false;
    LONG r = RegSetValueExW(k, name, 0, REG_SZ, (const BYTE *)value.c_str(), (DWORD)((value.size() + 1) * sizeof(wchar_t)));
    RegCloseKey(k);
    return r == ERROR_SUCCESS;
}

static std::wstring guid_string(const CLSID &c)
{
    wchar_t buf[64];
    StringFromGUID2(c, buf, 64);
    return buf;
}

static std::wstring overlay_key(const Entry &e)
{
    // mezery na začátku zvyšují prioritu (Windows načítá jen prvních 15 overlay v abecedním pořadí)
    return std::wstring(L"SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Explorer\\ShellIconOverlayIdentifiers\\  ")
           + OVERLAY_ID + e.suffix;
}

extern "C" STDAPI DllRegisterServer()
{
    wchar_t dll[MAX_PATH];
    if (!GetModuleFileNameW(g_module, dll, MAX_PATH)) return E_FAIL;
    for (const Entry &e : ENTRIES) {
        const std::wstring g = guid_string(*e.clsid);
        const std::wstring ck = L"SOFTWARE\\Classes\\CLSID\\" + g;
        if (!set_value(HKEY_LOCAL_MACHINE, ck, nullptr, std::wstring(OVERLAY_APP) + L" overlay " + e.suffix)
            || !set_value(HKEY_LOCAL_MACHINE, ck + L"\\InprocServer32", nullptr, dll)
            || !set_value(HKEY_LOCAL_MACHINE, ck + L"\\InprocServer32", L"ThreadingModel", L"Apartment")
            || !set_value(HKEY_LOCAL_MACHINE, overlay_key(e), nullptr, g))
            return SELFREG_E_CLASS;      // typicky chybí práva správce
    }
    SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, nullptr, nullptr);
    return S_OK;
}

extern "C" STDAPI DllUnregisterServer()
{
    for (const Entry &e : ENTRIES) {
        RegDeleteKeyExW(HKEY_LOCAL_MACHINE, overlay_key(e).c_str(), KEY_WOW64_64KEY, 0);
        const std::wstring ck = L"SOFTWARE\\Classes\\CLSID\\" + guid_string(*e.clsid);
        RegDeleteKeyExW(HKEY_LOCAL_MACHINE, (ck + L"\\InprocServer32").c_str(), KEY_WOW64_64KEY, 0);
        RegDeleteKeyExW(HKEY_LOCAL_MACHINE, ck.c_str(), KEY_WOW64_64KEY, 0);
    }
    SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, nullptr, nullptr);
    return S_OK;
}
