// Windows-only utilities. No shell, embedded interpreter, or GUI toolkit on the idle path.
#pragma once
#define NOMINMAX
#define WIN32_LEAN_AND_MEAN
#define _WINSOCK_DEPRECATED_NO_WARNINGS  // WSAAsyncSelect posts directly to our GUI event loop.
#define UNICODE
#define _UNICODE
#include <winsock2.h>
#include <windows.h>
#include <windowsx.h>
#include <shellapi.h>
#include <imm.h>
#include <bcrypt.h>
#include <psapi.h>
#include <nlohmann/json.hpp>
#include <algorithm>
#include <array>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <limits>
#include <stdexcept>
#include <string>
#include <vector>
#pragma comment(lib, "user32")
#pragma comment(lib, "gdi32")
#pragma comment(lib, "imm32")
#pragma comment(lib, "ws2_32")
#pragma comment(lib, "bcrypt")

namespace lc {
using std::string;
using std::wstring;
using std::vector;
using std::clamp;
using Json = nlohmann::json;
inline constexpr const char *layerNames[]={"Perspective","Structure","Planes"};
inline constexpr int layerCount=sizeof(layerNames)/sizeof(layerNames[0]);
constexpr int maxMetadata = 4 * 1024 * 1024;
constexpr wchar_t editorName[] = L"LoomCastEditor.exe";

inline void require(bool condition, const char *reason) {
    if (!condition) throw std::runtime_error(reason);
}
inline string utf8(const wstring &s) {
    if (s.empty()) return {};
    int n = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, s.data(), int(s.size()), nullptr, 0, nullptr, nullptr);
    require(n > 0, "Path encoding error");
    string result(n, '\0');
    WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, s.data(), int(s.size()), result.data(), n, nullptr, nullptr);
    return result;
}
inline wstring wide(const string &s) {
    if (s.empty()) return {};
    int n = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, s.data(), int(s.size()), nullptr, 0);
    require(n > 0, "Invalid UTF-8");
    wstring result(n, L'\0');
    MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, s.data(), int(s.size()), result.data(), n);
    return result;
}
inline wstring appDirectory() {
    wstring buf(32768, L'\0');
    DWORD n = GetModuleFileNameW(nullptr, buf.data(), DWORD(buf.size()));
    require(n && n < buf.size(), "Cannot read program directory");
    buf.resize(n);
    return buf.substr(0, buf.find_last_of(L'\\') + 1);
}
inline wstring environment(const wchar_t *key) {
    DWORD n = GetEnvironmentVariableW(key, nullptr, 0);
    if (!n) return {};
    wstring buf(n, L'\0');
    DWORD actual = GetEnvironmentVariableW(key, buf.data(), n);
    require(actual < n, "Invalid environment variable length");
    buf.resize(actual);
    return buf;
}
inline wstring absolutePath(wstring path) {
    wstring buf(32768, L'\0');
    DWORD n = GetFullPathNameW(path.c_str(), DWORD(buf.size()), buf.data(), nullptr);
    require(n && n < buf.size(), "Folder path is too long");
    buf.resize(n);
    while (buf.size() > 3 && buf.back() == L'\\') buf.pop_back();
    return buf;
}
inline void ensureDirectory(const wstring &dir) {
    const auto attr = GetFileAttributesW(dir.c_str());
    if (attr != INVALID_FILE_ATTRIBUTES) {
        require((attr & FILE_ATTRIBUTE_DIRECTORY) != 0, "Workspace must be a folder");
        return;
    }
    auto cut = dir.find_last_of(L'\\');
    require(cut != wstring::npos && cut > 0 && dir.size() > 3, "Cannot create the workspace");
    if (cut > 2) ensureDirectory(dir.substr(0, cut));
    require(CreateDirectoryW(dir.c_str(), nullptr) || GetLastError() == ERROR_ALREADY_EXISTS, "Cannot create the workspace");
}
inline string timestamp() {
    SYSTEMTIME t;
    GetSystemTime(&t);
    char buf[40];
    sprintf_s(buf, "%04u-%02u-%02uT%02u:%02u:%02u+00:00", t.wYear,t.wMonth,t.wDay,t.wHour,t.wMinute,t.wSecond);
    return buf;
}
inline string randomHex() {
    unsigned char bytes[32];
    require(BCryptGenRandom(nullptr, bytes, sizeof bytes, BCRYPT_USE_SYSTEM_PREFERRED_RNG) == 0,
            "Cannot create a session token");
    const char *digits = "0123456789abcdef";
    string out;
    for (auto c : bytes) {
        out += digits[c >> 4];
        out += digits[c & 15];
    }
    return out;
}

struct Handle {
    HANDLE h = INVALID_HANDLE_VALUE;
    Handle() = default;
    explicit Handle(HANDLE handle) : h(handle) {}
    Handle(const Handle &) = delete;
    Handle &operator=(const Handle &) = delete;
    ~Handle() { reset(); }
    bool valid() const { return h && h != INVALID_HANDLE_VALUE; }
    void reset(HANDLE value = INVALID_HANDLE_VALUE) {
        if (valid()) CloseHandle(h);
        h = value;
    }
    void open(const wstring &path) {
        reset(CreateFileW(path.c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE, nullptr,
                          OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL | FILE_FLAG_OPEN_REPARSE_POINT, nullptr));
        BY_HANDLE_FILE_INFORMATION info{};
        require(valid() && GetFileInformationByHandle(h, &info) &&
                !(info.dwFileAttributes & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)),
                "Unreadable file or link");
    }
    void read(void *p, DWORD count) const {
        DWORD done = 0;
        require(ReadFile(h, p, count, &done, nullptr) && done == count, "Incomplete canvas data");
    }
    void write(const void *p, DWORD count) const {
        DWORD done = 0;
        require(WriteFile(h, p, count, &done, nullptr) && done == count, "Cannot write the file");
    }
    void rewind() const {
        require(SetFilePointerEx(h, {}, nullptr, FILE_BEGIN) != FALSE, "Cannot read window state");
    }
    void expectEnd() const {
        LARGE_INTEGER size{}, pos{};
        require(GetFileSizeEx(h,&size) && SetFilePointerEx(h,{},&pos,FILE_CURRENT)
                && size.QuadPart==pos.QuadPart, "Unexpected trailing canvas data");
    }
    Json json(DWORD length) const {
        require(length > 0 && length <= maxMetadata, "JSON file is too large");
        string data(length, '\0');
        read(data.data(), length);
        // Bound nesting for untrusted settings and workspace files.
        return Json::parse(data, [](int depth, Json::parse_event_t, Json &) {
            require(depth < 64, "Nesting too deep in JSON");
            return true;
        });
    }
};
inline Json readJson(const wstring &path) {
    Handle file;
    file.open(path);
    LARGE_INTEGER size;
    require(GetFileSizeEx(file.h, &size) && size.QuadPart <= maxMetadata, "JSON file is too large");
    return file.json(size.LowPart);
}
inline void writeJson(const wstring &path, const Json &value) {
    auto data = value.dump();
    auto tmp = path + L"." + std::to_wstring(GetCurrentProcessId()) + L".tmp";
    Handle file(CreateFileW(tmp.c_str(), GENERIC_WRITE, 0, nullptr, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, nullptr));
    require(file.valid(), "Cannot create workspace file");
    try {
        file.write(data.data(), DWORD(data.size()));
        file.reset();
        require(MoveFileExW(tmp.c_str(), path.c_str(), MOVEFILE_REPLACE_EXISTING) != FALSE, "Cannot save workspace file");
    } catch (...) {
        file.reset();
        DeleteFileW(tmp.c_str());
        throw;
    }
}
inline int integer(double value) { return int(std::nearbyint(value)); }
inline double rounded(double value, double factor) { return std::nearbyint(value * factor) / factor; }
inline double wrapped(double angle) {
    return angle - 360. * std::floor((angle + 180.) / 360.);
}
inline int asInt(const Json &value, int low, int high) {
    require(value.is_number(), "Expected a number");
    return integer(clamp(value.get<double>(), double(low), double(high)));
}
inline bool inRect(const RECT &r, int x, int y) {
    return x >= r.left && x < r.right && y >= r.top && y < r.bottom;
}
} // namespace lc
