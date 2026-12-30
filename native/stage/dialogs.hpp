#pragma once
#include "bridge.hpp"
#include "measurements.hpp"

namespace lc::dialogs {
// Give text input its own lifetime. An ordinary focused Win32 window can
// otherwise load the entire input compositor (including a software D3D
// device) and keep most of it mapped after the edit control is gone.
// Only the canvas thread handles hotkeys, pointer input and ASCII numbers.
// Text and file dialogs always run with the default Windows input services.
enum class Kind : unsigned { Text, Image, Import, Export };
constexpr size_t maxText=262144;
struct Exchange {
    DWORD magic;
    DWORD caller;
    HWND owner;
    Kind kind;
    int limit;
    unsigned multiline,offscreen;
    wchar_t title[128];
    wchar_t value[maxText+1];
};
constexpr DWORD signature=0x3444434c; // LCD4
struct Mapping {
    Exchange *data;
    explicit Mapping(HANDLE h):data(static_cast<Exchange*>(
        MapViewOfFile(h,FILE_MAP_WRITE,0,0,sizeof(Exchange)))) {
        require(data!=nullptr,"无法打开输入窗口数据");
    }
    ~Mapping(){UnmapViewOfFile(data);}
    Mapping(const Mapping &)=delete;
    Mapping &operator=(const Mapping &)=delete;
};

inline int display(const wchar_t *arg) noexcept {
    try {
        wchar_t *end=nullptr;
        uintptr_t number=std::wcstoull(arg,&end,10);
        if (!number || !end || *end) return 2;
        Handle handle(reinterpret_cast<HANDLE>(number));
        SetHandleInformation(handle.h,HANDLE_FLAG_INHERIT,0);
        Mapping memory(handle.h);
        const auto &request=*memory.data;
        DWORD pid=0;
        wchar_t cls[64]{};
        HWND owner=request.owner;
        if (request.magic!=signature || !GetWindowThreadProcessId(owner,&pid) || pid!=request.caller ||
            !GetClassNameW(owner,cls,64) || wcscmp(cls,L"LoomCastStage") ||
            request.title[127] || request.limit<=0 || request.limit>int(maxText) ||
            request.value[request.limit]) return 2;
        wstring value;
        switch (request.kind) {
        case Kind::Text:{
            string text=utf8(request.value);
            presets::Entry entry(request.title,request.limit,request.offscreen!=0,request.multiline!=0);
            if (!entry.run(owner,text)) return 1;
            value=wide(text);
            break;
        }
        case Kind::Image:value=calibration::chooseImage(owner);break;
        case Kind::Import:case Kind::Export:
            value=calibration::chooseMeasurements(owner,request.kind==Kind::Export);
            break;
        default:return 2;
        }
        if (request.kind!=Kind::Text && value.empty()) return 1;
        if (value.size()>size_t(request.limit)) return 2;
        std::copy_n(value.c_str(),value.size()+1,memory.data->value);
        return 0;
    } catch (...) {return 2;}
}

inline bool active=false;
struct Modal {
    HWND owner;
    bool focus;
    Modal(HWND window,bool restore):owner(window),focus(restore) {
        active=true;
        EnableWindow(owner,FALSE);
    }
    ~Modal() {
        EnableWindow(owner,TRUE);
        if (focus) SetForegroundWindow(owner);
        active=false;
    }
};

inline bool request(HWND owner,Kind kind,wstring &text,const wchar_t *title=L"",int limit=32767,
                    bool offscreen=false,bool multiline=false) {
    if (active || !IsWindowEnabled(owner)) return false;
    require(limit>0 && limit<=int(maxText) && text.size()<=size_t(limit) &&
            text.find(L'\0')==wstring::npos,"已有内容过长或含空字符，请用完整编辑器修改");
    // A private, zero-initialised mapping is the only inherited resource.
    // Never put draft text, filenames or the local IPC token on a command line.
    Handle file(CreateFileMappingW(INVALID_HANDLE_VALUE,nullptr,PAGE_READWRITE,0,sizeof(Exchange),nullptr));
    require(file.valid(),"无法创建输入窗口数据");
    Mapping memory(file.h);
    auto &packet=*memory.data;
    packet.magic=signature;
    packet.caller=GetCurrentProcessId();
    packet.owner=owner;
    packet.kind=kind;
    packet.limit=limit;
    packet.offscreen=offscreen;
    packet.multiline=multiline;
    wcscpy_s(packet.title,title);
    std::copy_n(text.c_str(),text.size()+1,packet.value);
    wstring exe(32768,L'\0');
    DWORD n=GetModuleFileNameW(nullptr,exe.data(),DWORD(exe.size()));
    require(n && n<exe.size(),"无法定位输入窗口程序");
    exe.resize(n);
    Modal modal(owner,!offscreen);
    Handle process;
    {
        Inheritance pass;
        wstring cmd=L"\""+exe+L"\" --input-handle "+std::to_wstring(pass.share(file.h));
        pass.init();
        STARTUPINFOEXW start{};
        start.StartupInfo.cb=sizeof(start);
        start.lpAttributeList=pass.list;
        PROCESS_INFORMATION child{};
        require(CreateProcessW(exe.c_str(),cmd.data(),nullptr,nullptr,TRUE,EXTENDED_STARTUPINFO_PRESENT,
                               nullptr,nullptr,&start.StartupInfo,&child)!=FALSE,"无法启动输入窗口");
        process.reset(child.hProcess);
        CloseHandle(child.hThread);
        if (!offscreen) AllowSetForegroundWindow(child.dwProcessId);
    }
    // Owned dialogs send synchronous window messages. Keep the canvas
    // responsive, including paint, export completion and IPC notifications.
    for (;;) {
        DWORD event=MsgWaitForMultipleObjectsEx(1,&process.h,INFINITE,QS_ALLINPUT,MWMO_INPUTAVAILABLE);
        if (event==WAIT_OBJECT_0) break;
        require(event==WAIT_OBJECT_0+1,"输入窗口等待失败");
        MSG msg{};
        for (int i=0;i<32 && PeekMessageW(&msg,nullptr,0,0,PM_REMOVE);++i) {
            if (msg.message==WM_QUIT) {PostQuitMessage(int(msg.wParam));return false;}
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
    }
    DWORD status=2;
    require(GetExitCodeProcess(process.h,&status) && status<=1,"无法完成输入操作");
    if (status==1) return false;
    size_t count=wcsnlen(packet.value,limit+1);
    require(count<=size_t(limit),"输入结果过长");
    text.assign(packet.value,count);
    return true;
}

struct Entry {
    const wchar_t *title;
    int limit;
    bool offscreen,multiline;
    Entry(const wchar_t *label,int length,bool test,bool lines=false)
        :title(label),limit(length),offscreen(test),multiline(lines){}
    bool run(HWND owner,string &text) const {
        auto value=wide(text);
        if (!request(owner,Kind::Text,value,title,limit,offscreen,multiline)) return false;
        text=utf8(value);
        return true;
    }
};
inline wstring choose(HWND owner,Kind kind) {
    wstring path;
    request(owner,kind,path);
    return path;
}
} // namespace lc::dialogs
