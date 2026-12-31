#pragma once
#include "platform.hpp"

namespace lc {
constexpr UINT acceptMessage=WM_APP+11;
constexpr UINT firstByte=WM_APP+12;
constexpr UINT pollClients=11;
constexpr UINT pollEditor=12;

inline void closeSocket(SOCKET &s) {
    if (s!=INVALID_SOCKET) closesocket(s);
    s=INVALID_SOCKET;
}
inline void blocking(SOCKET s, bool block) {
    u_long mode=block?0:1;
    require(ioctlsocket(s,FIONBIO,&mode)==0,"Cannot switch the local connection");
}
inline bool respond(SOCKET client, int status, const Json &data,bool reuse=false) {
    const auto body=data.dump();
    string header="HTTP/1.1 "+std::to_string(status)+(status==200?" OK":" Error")+
        "\r\nContent-Type: application/json; charset=utf-8\r\nCache-Control: no-store\r\nConnection: "+
        (reuse?"keep-alive\r\nKeep-Alive: timeout=2":"close")+"\r\nContent-Length: "+
        std::to_string(body.size())+"\r\n\r\n";
    string result=header+body;
    DWORD timeout=250;
    setsockopt(client,SOL_SOCKET,SO_SNDTIMEO,reinterpret_cast<char*>(&timeout),sizeof(timeout));
    blocking(client,true);
    for (int sent=0;sent<int(result.size());) {
        int n=send(client,result.data()+sent,int(result.size())-sent,0);
        if (n<=0) return false;
        sent+=n;
    }
    if (!reuse) shutdown(client,SD_SEND);
    return reuse;
}

struct Peer { SOCKET socket; ULONGLONG expires; bool pending; bool idle=false; };
struct Ipc {
    SOCKET listener=INVALID_SOCKET,exportClient=INVALID_SOCKET;
    bool initialized=false;
    HWND owner=nullptr;
    int port=0;
    string token;
    wstring path;
    vector<Peer> peers;

    ~Ipc() {
        for (auto &p:peers) closeSocket(p.socket);
        closeSocket(exportClient);
        closeSocket(listener);
        if (initialized) WSACleanup();
        if (!path.empty()) {
            try {
                if (readJson(path).at("token")==token) DeleteFileW(path.c_str());
            } catch (...) {}
        }
    }
    bool active() const { return listener!=INVALID_SOCKET; }
    void finishExport(const Json &reply) {
        if (exportClient==INVALID_SOCKET) return;
        SOCKET s=exportClient;
        exportClient=INVALID_SOCKET;
        try {respond(s,reply.at("ok")==true?200:500,reply);}
        catch (...) {closeSocket(s);throw;}
        closeSocket(s);
    }
    void watch(bool enabled) {
        if (!active()) return;
        if (enabled) {
            require(WSAAsyncSelect(listener,owner,acceptMessage,FD_ACCEPT)==0,"Cannot accept local requests");
        } else {
            WSAAsyncSelect(listener,owner,0,0);
            for (auto &peer:peers)
                WSAAsyncSelect(peer.socket,owner,0,0);
            blocking(listener,true);
            KillTimer(owner,pollClients);
        }
    }
    void start(HWND window, const wstring &workspace, int requested) {
        WSADATA wsa{};
        require(WSAStartup(MAKEWORD(2,2),&wsa)==0,"Cannot start local IPC");
        initialized=true; owner=window;
        listener=socket(AF_INET,SOCK_STREAM,IPPROTO_TCP);
        require(active() && requested>=0 && requested<=65535,"Invalid listening port");
        BOOL exclusive=TRUE;
        setsockopt(listener,SOL_SOCKET,SO_EXCLUSIVEADDRUSE,reinterpret_cast<char*>(&exclusive),sizeof(exclusive));
        sockaddr_in address{};
        address.sin_family=AF_INET;
        address.sin_port=htons(static_cast<u_short>(requested));
        address.sin_addr.s_addr=htonl(INADDR_LOOPBACK);
        int len=sizeof address;
        require(bind(listener,reinterpret_cast<sockaddr*>(&address),len)==0 &&
                listen(listener,16)==0 && getsockname(listener,reinterpret_cast<sockaddr*>(&address),&len)==0,
                "Cannot listen on 127.0.0.1. The port may be busy");
        port=ntohs(address.sin_port);
        token=randomHex();
        watch(true);
        path=workspace+L"\\.stage_ipc.json";
        writeJson(path,{{"host","127.0.0.1"},{"pid",GetCurrentProcessId()},{"token",token},
                        {"port",port},{"workspace",utf8(workspace)},{"started_at",timestamp()}});
    }
    void acceptOne() {
        SOCKET s=accept(listener,nullptr,nullptr);
        if (s==INVALID_SOCKET) return;
        if (peers.size()>=16 || WSAAsyncSelect(s,owner,firstByte,FD_READ|FD_CLOSE)!=0) {closeSocket(s);return;}
        peers.push_back({s,GetTickCount64()+3000,true});
        SetTimer(owner,pollClients,10,nullptr);
    }
    bool readable(SOCKET s) {
        for (auto &peer:peers) {
            if (peer.socket!=s || !peer.pending) continue;
            // Disable notifications before MSG_PEEK: a partial header must
            // not continuously signal FD_READ while the peer is still writing.
            WSAAsyncSelect(s,owner,0,0);
            peer.pending=false;
            if (peer.idle) {peer.expires=GetTickCount64()+3000;peer.idle=false;}
            return true;
        }
        return false;
    }
    // The editor inherits untouched sockets. Never consume a partial request
    // or acknowledge a mutation twice across the handoff.
    bool authorized(const string &headers) const {
        size_t pos=headers.find("\r\n");
        if (pos==string::npos) return false;
        bool found=false;
        for (pos+=2;pos<headers.size();) {
            auto end=headers.find("\r\n",pos);
            if (end==string::npos || end==pos) break;
            if (end-pos>=14 && !_strnicmp(headers.c_str()+pos,"authorization:",14)) {
                size_t value=pos+14;
                while (value<end && (headers[value]==' ' || headers[value]=='\t')) ++value;
                if (found || end-value!=7+token.size() || headers.compare(value,7,"Bearer ")) return false;
                volatile unsigned diff=0;
                for (size_t i=0;i<token.size();++i) diff |= unsigned(headers[value+7+i]^token[i]);
                if (diff) return false;
                found=true;
            }
            pos=end+2;
        }
        return found;
    }
    static int shortBodySize(const string &headers) {
        int length=-1;
        for (auto pos=headers.find("\r\n")+2;pos<headers.size();) {
            auto end=headers.find("\r\n",pos);
            if (end==string::npos || end==pos) break;
            auto line=headers.data()+pos;
            if (*line==' ' || *line=='\t' || !_strnicmp(line,"transfer-encoding:",18) ||
                    !_strnicmp(line,"expect:",7)) return -1;
            if (!_strnicmp(line,"content-length:",15)) {
                if (length!=-1) return -1;
                size_t p=pos+15;
                while (p<end && (headers[p]==' ' || headers[p]=='\t')) ++p;
                if (p==end) return -1;
                length=0;
                for (;p<end;++p) {
                    if (headers[p]<'0' || headers[p]>'9' || length>16384) return -1;
                    length=length*10+headers[p]-'0';
                }
            }
            pos=end+2;
        }
        return length;
    }
    template<typename Dispatch>
    bool process(Peer &peer, Dispatch &dispatch) {
        SOCKET s=peer.socket;
        char buf[16384];
        int n=recv(s,buf,sizeof buf,MSG_PEEK);
        if (n==SOCKET_ERROR && WSAGetLastError()==WSAEWOULDBLOCK) return false;
        if (n<=0) return true;
        string request(buf,n);
        auto end=request.find("\r\n\r\n");
        if (end==string::npos && n<sizeof buf) return false;
        if (end==string::npos || request.find('\0')<end || !authorized(request.substr(0,end+4))) {
            recv(s,buf,n,0);
            respond(s,401,{{"ok",false},{"error","Unauthorized"}});
            return true;
        }
        const string first=request.substr(0,request.find("\r\n"));
        // Keep only short, complete, explicitly opted-in, non-pipelined
        // requests. Re-validate the bearer token on every turn. Legacy
        // clients and ambiguous framing always receive Connection: close.
        const auto headers=request.substr(0,end+4);
        bool reuse=peers.size()<8 && first.size()>=9 && !first.compare(first.size()-9,9," HTTP/1.1") &&
            headers.find("\r\nConnection: keep-alive\r\n")!=string::npos &&
            headers.find("\r\nX-LoomCast-Session: 1\r\n")!=string::npos;
        auto finish=[&](const Json &response,int status=200) {
            if (recv(s,buf,n,0)!=n) reuse=false;
            if (!respond(s,status,response,reuse && status==200)) return true;
            if (WSAAsyncSelect(s,owner,firstByte,FD_READ|FD_CLOSE)!=0) return true;
            peer.idle=peer.pending=true;
            peer.expires=GetTickCount64()+2000;
            return false;
        };
        if (first.rfind("GET ",0)==0 && reuse) {
            // A GET with a payload cannot share a stream with the next call.
            for (size_t i=first.size()+2;i<end;i=headers.find("\r\n",i)+2) {
                if (headers[i]==' ' || headers[i]=='\t' ||
                    !_strnicmp(headers.data()+i,"content-length:",15) ||
                    !_strnicmp(headers.data()+i,"transfer-encoding:",18)) reuse=false;
            }
            if (request.size()!=end+4) reuse=false;
        }
        if (first.rfind("GET /health HTTP/",0)==0 || first.rfind("GET /stage HTTP/",0)==0 ||
            first.rfind("GET /stage?include_landmarks=0 HTTP/",0)==0) {
            return finish(dispatch(first.rfind("GET /health ",0)==0 ? "health" : "stage",nullptr));
        }
        if (first.rfind("GET /stage?include_landmarks=1 HTTP/",0)==0) {
            auto response=dispatch("landmarks",nullptr);
            if (!response.is_null()) {
                return finish(response);
            }
        }
        bool exporting=first=="POST /stage/export HTTP/1.1" || first=="POST /stage/export HTTP/1.0";
        bool adjust=first=="POST /stage/adjust HTTP/1.1" || first=="POST /stage/adjust HTTP/1.0";
        bool preset=first=="POST /preset/apply HTTP/1.1" || first=="POST /preset/apply HTTP/1.0";
        bool save=first=="POST /preset/save HTTP/1.1" || first=="POST /preset/save HTTP/1.0";
        if (adjust || exporting || preset || save || first=="POST /stage/set HTTP/1.1" || first=="POST /stage/set HTTP/1.0") {
            int length=shortBodySize(request.substr(0,end+4));
            if (length>0 && end+4+length<=sizeof buf) {
                if (request.size()<end+4+length) return false;
                Json data;
                if (request.size()==end+4+length) {
                    try {
                        data=Json::parse(request.begin()+end+4,request.end(),
                            [](int depth,Json::parse_event_t,Json &) {
                                require(depth<32,"Nesting too deep in request");
                                return true;
                            });
                    } catch (const std::exception &) { data=nullptr; }
                }
                if (data.is_object()) {
                    Json response=dispatch(exporting?"export":adjust?"adjust":preset?"preset":save?"preset_save":"set",data);
                    if (exporting && response.is_discarded()) {
                        // The worker has a frozen copy of this revision. Keep
                        // exactly its request, outside the editor's peer list.
                        recv(s,buf,n,0);
                        exportClient=s;
                        peer.socket=INVALID_SOCKET;
                        return true;
                    }
                    if (!response.is_null()) {
                        return finish(response,response.at("ok").get<bool>()?200:409);
                    }
                }
            }
        }
        dispatch("editor",nullptr);
        return false;
    }
    template<typename Dispatch>
    void poll(Dispatch dispatch) {
        for (size_t i=0;i<peers.size();) {
            auto &peer=peers[i];
            if (GetTickCount64()>=peer.expires || (!peer.pending && process(peer,dispatch))) {
                closeSocket(peer.socket);
                peers.erase(peers.begin()+i);
            } else {
                // The parent must not consume data while the editor owns the sockets.
                if (paused) return;
                ++i;
            }
        }
        if (peers.empty()) KillTimer(owner,pollClients);
        else {
            bool reading=std::any_of(peers.begin(),peers.end(),[](const Peer &p){return !p.pending;});
            SetTimer(owner,pollClients,reading?10:500,nullptr);
        }
    }
    bool paused=false;
};
} // namespace lc
