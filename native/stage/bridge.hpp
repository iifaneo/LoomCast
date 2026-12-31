#pragma once
#include "ipc.hpp"
#include "geometry.hpp"

namespace lc {
// Explicit allowlist prevents accidental inheritance of unrelated file handles.
struct Inheritance {
    vector<HANDLE> handles;
    vector<uint8_t> buffer;
    LPPROC_THREAD_ATTRIBUTE_LIST list=nullptr;
    uintptr_t share(HANDLE h) {
        require(SetHandleInformation(h,HANDLE_FLAG_INHERIT,HANDLE_FLAG_INHERIT)!=FALSE,
                "Cannot transfer the window handle");
        handles.push_back(h);
        return reinterpret_cast<uintptr_t>(h);
    }
    void init() {
        SIZE_T bytes=0;
        InitializeProcThreadAttributeList(nullptr,1,0,&bytes);
        buffer.resize(bytes);
        auto attrs=reinterpret_cast<LPPROC_THREAD_ATTRIBUTE_LIST>(buffer.data());
        require(InitializeProcThreadAttributeList(attrs,1,0,&bytes)!=FALSE,"Cannot initialize the editor process");
        list=attrs;
        require(UpdateProcThreadAttribute(list,0,PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
                handles.data(),handles.size()*sizeof(HANDLE),nullptr,nullptr)!=FALSE,"Cannot configure window handles");
    }
    ~Inheritance() {
        for (HANDLE h:handles) SetHandleInformation(h,HANDLE_FLAG_INHERIT,0);
        if (list) DeleteProcThreadAttributeList(list);
    }
};
struct Bridge {
    Handle packet, ready, process;
    bool visible=false;
    bool active() const { return process.valid(); }

    void launch(const wstring &root, const wstring &workspace, Ipc &ipc, Json payload) {
        auto path=workspace+L"\\.canvas-"+wide(randomHex())+L".tmp";
        packet.reset(CreateFileW(path.c_str(),GENERIC_READ|GENERIC_WRITE,0,nullptr,CREATE_NEW,
                                  FILE_ATTRIBUTE_TEMPORARY|FILE_FLAG_DELETE_ON_CLOSE,nullptr));
        ready.reset(CreateEventW(nullptr,TRUE,FALSE,nullptr));
        require(packet.valid() && ready.valid(),"Cannot create an editing session");
        visible=false;
        Inheritance pass;
        auto cookie=pass.share(packet.h);
        payload["ready"]=pass.share(ready.h);
        payload["workspace"]=utf8(workspace);
        if (ipc.active()) {
            payload["listener"]=pass.share(reinterpret_cast<HANDLE>(ipc.listener));
            payload["token"]=ipc.token;
            payload["peers"]=Json::array();
            for (auto &peer:ipc.peers) {
                blocking(peer.socket,true);
                auto shared=pass.share(reinterpret_cast<HANDLE>(peer.socket));
                payload["peers"].push_back(shared);
                if (peer.idle) payload["idle_peers"].push_back(shared);
            }
        }
        auto raw=payload.dump();
        require(raw.size()<=maxMetadata,"Window state is too large");
        Packet header{{'L','C','0','4'},uint32_t(raw.size()),0};
        packet.write(&header,sizeof header);
        packet.write(raw.data(),header.length);
        packet.rewind();
        pass.init();
        STARTUPINFOEXW start{};
        start.StartupInfo.cb=sizeof(start);
        start.lpAttributeList=pass.list;
        PROCESS_INFORMATION child{};
        wstring exe=root+editorName;
        wstring cmd=L"\""+exe+L"\" --resume-handle "+std::to_wstring(cookie);
        require(CreateProcessW(exe.c_str(),cmd.data(),nullptr,nullptr,TRUE,EXTENDED_STARTUPINFO_PRESENT,
                nullptr,nullptr,&start.StartupInfo,&child)!=FALSE,"Cannot launch the editor");
        CloseHandle(child.hThread);
        process.reset(child.hProcess);
        for (auto &peer:ipc.peers) closeSocket(peer.socket);
        ipc.peers.clear();
        AllowSetForegroundWindow(child.dwProcessId);
    }
    bool hasShown() const {
        return ready.valid() && WaitForSingleObject(ready.h,0)==WAIT_OBJECT_0;
    }
    bool exited() const { return active() && WaitForSingleObject(process.h,0)==WAIT_OBJECT_0; }
    DWORD finish() {
        DWORD status=1;
        GetExitCodeProcess(process.h,&status);
        process.reset();
        ready.reset();
        visible=false;
        packet.rewind();
        return status;
    }
};
} // namespace lc
