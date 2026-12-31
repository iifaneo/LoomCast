#pragma once
#include "panel.hpp"
#include "thumbnail.hpp"
#include <atomic>
#include <thread>

namespace lc::presets {
// A short-lived system edit control supports Unicode, IME, selection, paste,
// undo and accessibility without creating a text control for every card.
struct Entry {
    wstring title,value;
    int limit;
    bool offscreen,multiline;
    Entry(const wchar_t *caption,int length,bool test,bool lines=false)
        :title(caption),limit(length),offscreen(test),multiline(lines){}
    HFONT font=nullptr;
    static INT_PTR CALLBACK handle(HWND hwnd,UINT msg,WPARAM w,LPARAM l) noexcept {
        auto self=reinterpret_cast<Entry*>(GetWindowLongPtrW(hwnd,DWLP_USER));
        try {
            if (msg==WM_INITDIALOG) {
                self=reinterpret_cast<Entry*>(l);
                SetWindowLongPtrW(hwnd,DWLP_USER,l);
                SetWindowTextW(hwnd,self->title.c_str());
                UINT dpi=GetDpiForWindow(hwnd);
                auto px=[&](int n){return MulDiv(n,dpi,96);};
                auto owner=GetWindow(hwnd,GW_OWNER);
                RECT r{};GetWindowRect(owner,&r);
                int width=self->multiline?418:328,height=self->multiline?286:142;
                int x=(r.left+r.right-px(width))/2,y=(r.top+r.bottom-px(height))/2;
                if (self->offscreen) x=y=-24000;
                SetWindowPos(hwnd,nullptr,x,y,px(width),px(height),SWP_NOZORDER|SWP_NOACTIVATE);
                self->font=CreateFontW(-px(14),0,0,0,FW_NORMAL,FALSE,FALSE,FALSE,DEFAULT_CHARSET,0,0,
                                        CLEARTYPE_QUALITY,DEFAULT_PITCH,L"Microsoft YaHei UI");
                auto add=[&](int id,const wchar_t *type,const wchar_t *text,DWORD style,int l,int t,int w,int h) {
                    auto item=CreateWindowExW(id==100?WS_EX_CLIENTEDGE:0,type,text,WS_VISIBLE|WS_TABSTOP|WS_CHILD|style,
                                               px(l),px(t),px(w),px(h),hwnd,reinterpret_cast<HMENU>(INT_PTR(id)),
                                               GetModuleHandleW(nullptr),nullptr);
                    if (item) SendMessageW(item,WM_SETFONT,WPARAM(self->font),TRUE);
                    return item;
                };
                DWORD style=self->multiline?ES_MULTILINE|ES_WANTRETURN|ES_AUTOVSCROLL|WS_VSCROLL:ES_AUTOHSCROLL;
                auto field=add(100,L"EDIT",self->value.c_str(),style,12,13,width-44,height-114);
                require(field!=nullptr,"Cannot create the text field");
                add(IDOK,L"BUTTON",language::translated(L"OK").c_str(),BS_DEFPUSHBUTTON,width-208,height-85,82,28);
                add(IDCANCEL,L"BUTTON",language::translated(L"Cancel").c_str(),BS_PUSHBUTTON,width-114,height-85,82,28);
                SendMessageW(field,EM_SETLIMITTEXT,self->limit,0);
                SendMessageW(field,EM_SETSEL,0,-1);
                SetFocus(field);
                return FALSE;
            }
            if (msg==WM_COMMAND && self && LOWORD(w)==IDOK) {
                int length=GetWindowTextLengthW(GetDlgItem(hwnd,100));
                require(length<=self->limit,"Input is too long");
                wstring text(size_t(length)+1,L'\0');
                text.resize(GetDlgItemTextW(hwnd,100,text.data(),int(text.size())));
                self->value=std::move(text);
                EndDialog(hwnd,IDOK);
                return TRUE;
            }
            if (msg==WM_CLOSE || (msg==WM_COMMAND && LOWORD(w)==IDCANCEL)) {
                EndDialog(hwnd,IDCANCEL);
                return TRUE;
            }
        } catch (...) { EndDialog(hwnd,IDCANCEL);return TRUE; }
        return FALSE;
    }
    bool run(HWND owner,string &text) {
        value=wide(text);
        if (multiline) {
            wstring lines;
            for (auto c:value) {
                if (c==L'\n' && (lines.empty() || lines.back()!=L'\r')) lines+=L'\r';
                lines+=c;
            }
            value=std::move(lines);
        }
        require(value.size()<=size_t(limit),"Text too long. Edit it in the full editor");
        struct alignas(4) Dialog {
            DLGTEMPLATE dlg;
            WORD menu=0,cls=0,title=0;
        } layout{};
        layout.dlg.style=WS_POPUP|WS_CAPTION|WS_SYSMENU|DS_MODALFRAME;
        layout.dlg.dwExtendedStyle=offscreen?WS_EX_NOACTIVATE:0;
        auto r=DialogBoxIndirectParamW(GetModuleHandleW(nullptr),&layout.dlg,owner,handle,LPARAM(this));
        if (font) {DeleteObject(font);font=nullptr;}
        if (r!=IDOK) return false;
        if (multiline) {
            // Keep the exact draft, including indentation and trailing lines,
            // with the same newline convention as QPlainTextEdit.
            wstring lines;
            for (size_t i=0;i<value.size();++i) {
                if (value[i]==L'\r' && i+1<value.size() && value[i+1]==L'\n') continue;
                lines+=value[i];
            }
            text=utf8(lines);
        } else text=trim(utf8(value));
        return true;
    }
};

struct Card {
    string name,subtitle,lens;
    bool pinned=false;
    int scopeId=-1;
    wstring image;
};
struct Gallery {
    enum : int {Name=300,Description,Scope,Save,Filter,Pinned,Refresh,First=320};
    enum : int {Apply,Pin,Update,Rename,Delete,Actions};
    static constexpr int start=137,row=96;
    string name,description,warning;
    int selection=2,filter=0;
    bool pinned=false,ready=false;
    // Retain summaries only while the panel is open. Filtering an unchanged
    // folder should never open every JSON and PNG again on the UI thread.
    vector<Card> cards;
    vector<size_t> rows;
    struct DirectoryWatch {
        HANDLE h=INVALID_HANDLE_VALUE;
        ~DirectoryWatch() {close();}
        DirectoryWatch()=default;
        DirectoryWatch(const DirectoryWatch &)=delete;
        DirectoryWatch &operator=(const DirectoryWatch &)=delete;
        void close() {
            if (h!=INVALID_HANDLE_VALUE) FindCloseChangeNotification(h);
            h=INVALID_HANDLE_VALUE;
        }
        void start(const wstring &base) {
            close();
            h=FindFirstChangeNotificationW(base.c_str(),FALSE,
                FILE_NOTIFY_CHANGE_FILE_NAME|FILE_NOTIFY_CHANGE_LAST_WRITE|FILE_NOTIFY_CHANGE_SIZE);
        }
        bool current() const {
            return h!=INVALID_HANDLE_VALUE && WaitForSingleObject(h,0)==WAIT_TIMEOUT;
        }
    } watch;
    // The reader owns its staging vector until the UI thread joins. A new
    // refresh cancels the old scan, so stale results cannot replace new edits.
    static constexpr UINT scanned=WM_APP+30,scanTimer=28;
    std::thread reader;
    std::atomic<bool> cancelled{false},done{false};
    vector<Card> incoming;
    string error;
    HWND owner=nullptr;
    ~Gallery() {stop();}
    bool loading() const {return reader.joinable();}
    void stop() {
        if (!loading()) return;
        cancelled.store(true);
        reader.join();
        KillTimer(owner,scanTimer);
    }
    bool complete(bool wait=false) {
        if (!loading() || (!wait && !done.load(std::memory_order_acquire))) return false;
        reader.join();
        KillTimer(owner,scanTimer);
        cards.swap(incoming);
        warning.swap(error);
        selectRows();
        return true;
    }
    struct Picture {
        Thumbnail thumb;
        RECT bounds;
    };
    std::map<int,Picture> displayed;
    double dpi=0;
    Json snapshot() const {
        return {{"name",name},{"description",description},{"scope",selection},{"filter",filter},{"pinned",pinned}};
    }
    void restore(const Json &value) {
        if (!value.is_object()) return;
        name=value.at("name");description=value.at("description");
        selection=asInt(value.at("scope"),0,2);
        filter=asInt(value.at("filter"),0,3);
        pinned=value.at("pinned");
        clear();
    }
    void clear() {
        stop();
        vector<Card>().swap(incoming);
        error.clear();
        displayed.clear();
        watch.close();
        vector<Card>().swap(cards);
        vector<size_t>().swap(rows);
        ready=false;
        warning.clear();
    }
    void selectRows() {
        displayed.clear();
        rows.clear();
        rows.reserve(cards.size());
        for (size_t i=0;i<cards.size();++i) {
            auto &card=cards[i];
            if ((!pinned || card.pinned) && (!filter || card.scopeId==filter-1)) rows.push_back(i);
        }
    }
    const Card &at(int i) const {return cards.at(rows.at(i));}
    void list(const wstring &workspace,HWND hwnd) {
        clear();ready=true;
        owner=hwnd;
        try {
            auto paths=std::make_shared<Paths>(workspace);
            if (!paths->parent.valid()) return;
            watch.start(paths->base);
            cancelled=false;
            done=false;
            reader=std::thread([this,paths,hwnd] {
                try {scan(*paths);}
                catch (const std::exception &e) {error=e.what();}
                catch (...) {error="Cannot read the preset folder";}
                done.store(true,std::memory_order_release);
                PostMessageW(hwnd,scanned,0,0);
            });
            SetTimer(hwnd,scanTimer,250,nullptr);
        } catch (const std::exception &e) {watch.close();warning=e.what();}
    }
    void scan(const Paths &paths) {
        WIN32_FIND_DATAW item{};
        struct Search {
            HANDLE h;
            ~Search(){if (h!=INVALID_HANDLE_VALUE) FindClose(h);}
        } search{FindFirstFileExW((paths.base+L"\\*.json").c_str(),FindExInfoBasic,&item,FindExSearchNameMatch,
                                    nullptr,FIND_FIRST_EX_LARGE_FETCH)};
        if (search.h==INVALID_HANDLE_VALUE) {
            require(GetLastError()==ERROR_FILE_NOT_FOUND,"Cannot read the preset folder");
            return;
        }
        do {
            if (cancelled.load(std::memory_order_relaxed)) return;
            if (item.dwFileAttributes&(FILE_ATTRIBUTE_DIRECTORY|FILE_ATTRIBUTE_REPARSE_POINT)) continue;
            wstring file=item.cFileName;
            if (file.size()<=5 || _wcsicmp(file.c_str()+file.size()-5,L".json")) continue;
            file.resize(file.size()-5);
            Card card;
            card.name=utf8(file);
            try {
                auto obj=paths.get(card.name);
                card.scopeId=scope(obj.at("scope"));
                card.pinned=obj.value("pinned",false);
                auto &data=obj.at("data");
                const auto &camera=data.contains("camera")?data.at("camera"):data.at("scene").at("camera");
                if (camera.contains("lens")) card.lens=camera.at("lens").get<string>();
                for (auto k:{"yaw","pitch"}) if (camera.contains(k))
                    card.subtitle+=(k[0]=='y'?string(" · Y"):string(" · P"))+
                        Panel::format(camera.at(k),0)+"°";
                if (obj.contains("thumbnail") && obj.at("thumbnail").is_string()) {
                    auto thumb=wide(obj.at("thumbnail"));
                    if (thumb==file+L".png")
                        card.image=paths.path(card.name,true);
                }
            } catch (const std::exception &) {
                card.subtitle="Damaged or incompatible preset";
                card.scopeId=-1;card.pinned=false;
            }
            incoming.push_back(std::move(card));
        } while (FindNextFileW(search.h,&item));
        require(GetLastError()==ERROR_NO_MORE_FILES,"Preset scan incomplete");
        std::sort(incoming.begin(),incoming.end(),[](const Card &a,const Card &b) {
            if ((a.scopeId<0)!=(b.scopeId<0)) return a.scopeId>=0;
            if (a.pinned!=b.pinned) return a.pinned;
            return a.name<b.name;
        });
    }
    int length() const {return start+int(rows.size())*row+10;}
    void plan(Panel &p) {
        if (p.dpi!=dpi) {displayed.clear();dpi=p.dpi;}
        int right=p.width-16;
        p.text(p.rect(12,0,right-14,22),"Save current preset",Panel::accent);
        auto edit=[&](int id,int y,const string &text,const char *placeholder) {
            p.add(id,p.rect(12,y,right-106,28),"",Panel::fg,Panel::dark,
                  p.hover==id?Panel::accent:Panel::edge);
            p.text(p.rect(20,y,right-122,28),text.empty()?placeholder:text,
                   text.empty()?Panel::muted:Panel::fg,id,-1,!text.empty());
        };
        edit(Name,28,name,"Preset name");
        edit(Description,62,description,"Notes (optional)");
        p.button(Scope,p.rect(right-87,28,87,28),captions[selection]);
        p.button(Save,p.rect(right-87,62,87,28),"Save",true);
        p.button(Filter,p.rect(12,101,right-145,26),filter?captions[filter-1]:"All types");
        p.button(Pinned,p.rect(right-127,101,72,26),"Favorites",pinned);
        p.button(Refresh,p.rect(right-50,101,50,26),"Refresh");
        if (loading()) p.text(p.rect(13,149,right-14,26),"Reading presets…",Panel::muted);
        else if (rows.empty()) p.text(p.rect(13,149,right-14,26),warning.empty()?
                (filter || pinned?"No matching presets":"Save a preset to see it here"):warning,Panel::muted);
        const int begin=std::max(0,(integer(p.scroll/p.dpi)-start)/row);
        const int stop=std::min(int(rows.size()),2+(integer((p.body.bottom-p.y0)/p.dpi)-start)/row);
        for (auto it=displayed.begin();it!=displayed.end();) {
            if (it->first<begin || it->first>=stop) it=displayed.erase(it);
            else ++it;
        }
        for (int i=begin;i<stop;++i) {
            auto &card=at(i);
            int top=start+i*row,id=First+i*Actions;
            p.add(0,p.rect(11,top,right-10,90),"",Panel::fg,0x192130,Panel::edge,7);
            auto bounds=p.rect(18,top+7,46,56);
            auto pair=displayed.try_emplace(i);
            auto &picture=pair.first->second;
            picture.bounds=bounds;
            if (pair.second && !card.image.empty()) {
                try {picture.thumb.load(card.image,p.px(46),p.px(56));}
                catch (const std::exception &) {}
            }
            if (picture.thumb.pixels.empty()) p.add(0,bounds,language::tr("No image"),Panel::muted,Panel::dark);
            p.text(p.rect(73,top+6,right-79,22),(card.pinned?"★ ":"")+card.name,card.pinned?0xffcd80:Panel::fg,0,-1,true);
            string subtitle=card.scopeId<0?language::tr(card.subtitle):language::tr(captions[card.scopeId])+
                (card.lens.empty()?"":" · "+language::name(card.lens))+card.subtitle;
            p.text(p.rect(73,top+29,right-79,21),subtitle,card.scopeId<0?0xffad76:Panel::muted);
            int col=(right-84)/4;
            if (card.scopeId>=0) {
                p.button(id+Apply,p.rect(73,top+56,col-3,24),"Apply",true);
                p.button(id+Pin,p.rect(73+col,top+56,col-3,24),card.pinned?"Unstar":"Star",card.pinned);
                p.button(id+Update,p.rect(73+2*col,top+56,col-3,24),"Update");
                p.button(id+Rename,p.rect(73+3*col,top+56,col-3,24),"Rename");
            }
            p.add(id+Delete,p.rect(18,top+64,46,18),language::tr("Delete"),0xff9d9d);
        }
    }
    void draw(Raster &r,const Panel &p) const {
        if (p.visible && p.tab==3)
            for (auto &pair:displayed) pair.second.thumb.draw(r,pair.second.bounds,p.body);
    }
};
} // namespace lc::presets
