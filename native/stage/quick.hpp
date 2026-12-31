#pragma once
#include "panel.hpp"
#include "export.hpp"

namespace lc {
inline wstring outputStamp(const wchar_t *prefix,bool precise=false) {
    SYSTEMTIME time;
    GetLocalTime(&time);
    wchar_t buf[64];
    swprintf_s(buf,L"%s%04u%02u%02u_%02u%02u%02u",prefix,time.wYear,time.wMonth,time.wDay,
               time.wHour,time.wMinute,time.wSecond);
    if (!precise) return buf;
    FILETIME now;
    GetSystemTimePreciseAsFileTime(&now);
    ULARGE_INTEGER ticks;
    ticks.LowPart=now.dwLowDateTime;ticks.HighPart=now.dwHighDateTime;
    wchar_t sub[8];
    swprintf_s(sub,L"_%06u",unsigned(ticks.QuadPart/10%1000000));
    return wstring(buf)+sub;
}

// Kept separately from the editor drafts so opening the bar never instantiates
// a full preset or calibration panel. The last selection survives a hand-off.
struct QuickExport {
    enum {Scale=4,Alpha,Copy,Save,Close,Count};
    bool visible=false,checked[4]={true,true,true,true},transparent=true;
    int scale=1,hover=-1;
    TextMasks masks;
    RECT outer{},buttons[Count]{};
    const Label *labels[Count]{};
    bool inside(int x,int y) const {return visible && inRect(outer,x,y);}
    int hit(int x,int y) const {
        if (inside(x,y)) for (int i=0;i<Count;++i) if (inRect(buttons[i],x,y)) return i;
        return -1;
    }
    void hide() {
        visible=false;hover=-1;
        masks.release();
    }
    Json snapshot() const {
        Json selected=Json::array();
        for (int i=0;i<4;++i) if (checked[i]) selected.push_back(formats[i]);
        return {{"formats",std::move(selected)},{"transparent",transparent},{"scale",scale-1},{"visible",visible}};
    }
    void restore(const Json &data) {
        if (!data.is_object()) return;
        for (int i=0;i<4;++i) checked[i]=false;
        for (auto &id:data.at("formats")) {
            int i=indexOf(formats,id,-1);
            if (i>=0) checked[i]=true;
        }
        transparent=data.at("transparent");
        scale=asInt(data.at("scale"),0,1)+1;
        if (data.value("visible",false)) visible=true;
        else hide();
    }
    Json request(int id) const {
        const bool shortcut=id<0,copy=shortcut || id==Copy;
        auto draft=snapshot();
        auto &selected=draft.at("formats");
        if (copy || selected.empty()) selected=Json::array({"png"});
        return {{"formats",std::move(selected)},{"scale",shortcut?1:scale},
                {"out_name",utf8(outputStamp(shortcut?L"clip_":L"export_"))},
                {"transparent",shortcut || transparent},{"copy_to_clipboard",copy}};
    }
    bool on(int id) const {return id<4 ? checked[id] : id==Alpha && transparent;}
    void plan(const Toolbar &t,int w,int h) {
        if (!visible) return;
        const bool compact=w<t.px(580);
        const int widths[]={78,78,56,56,44,69,45,48,25};
        const char *texts[]={"SVG layers","3 SVGs","PSD","PNG",scale==1?"1×":"2×","Alpha","Copy","Export","×"};
        const int panelW=compact?std::min(t.px(330),w-t.px(16)):t.px(547);
        const int left=(w-panelW)/2,top=h-t.px(compact?112:52);
        outer={left,top,left+panelW,h-t.px(12)};
        masks.prepare(t.px(12));
        int x=8;
        for (int i=0;i<Count;++i) {
            if (compact) {
                int width=panelW-t.px(7);
                int y=top+t.px(5+31*(i/3));
                buttons[i]={left+t.px(5)+width*(i%3)/3,y,left+t.px(2)+width*(i%3+1)/3,y+t.px(28)};
            } else {
                buttons[i]={left+t.px(x),top+t.px(6),left+t.px(x+widths[i]),top+t.px(34)};
                x+=widths[i]+4;
            }
            labels[i]=masks.get((on(i)?string("✓ "):string())+language::tr(texts[i]));
        }
    }
    void draw(Raster &r,const Toolbar &t) const {
        if (!visible || r.bottom<=outer.top || r.top>=outer.bottom) return;
        t.box(r,outer,10,Panel::dark,Panel::edge);
        for (int i=0;i<Count;++i) {
            auto &box=buttons[i];
            bool selected=on(i) || i==Save;
            uint32_t bg=hover==i ? (i==Close?0xb83440:0x425879) :
                         i==Save?0x235cba:selected?0x25416c:Panel::mid;
            t.box(r,box,5,bg,selected?0x578ae5:Panel::edge);
            RECT text=box;
            if (i==Scale) {
                text.right-=t.px(10);
                int x=box.right-t.px(14),y=(box.top+box.bottom)/2-t.px(2);
                for (int j=0;j<4;++j)
                    t.box(r,{x+t.px(j),y+t.px(j),x+t.px(8-j),y+t.px(j+1)},0,Panel::muted,Panel::muted);
            }
            if (labels[i]) labels[i]->draw(r,text,Panel::fg);
        }
    }
};
} // namespace lc
