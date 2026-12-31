#pragma once
#include "raster.hpp"
#include "language.hpp"

namespace lc {
constexpr const char *backgrounds[]={"transparent","white","gray","checker"};
constexpr const char *formats[]={"svg_layered","svg_split","psd","png"};
inline int indexOf(const char *const (&options)[4],const string &val,int fallback=0) {
    for (int i=0;i<4;i++) if (val==options[i]) return i;
    return fallback;
}

struct Label {
    uint16_t w=0,h=0;
    vector<unsigned char> pixels;
    void draw(Raster &r, const RECT &rect, uint32_t color) const {
        int left=(rect.left+rect.right-w)/2, y=(rect.top+rect.bottom-h)/2;
        int stop=std::min(y+h,r.bottom);
        if (y>=stop || y+h<=r.top) return;
        for (int row=std::max(y,r.top);row<stop;++row) {
            const auto *p=pixels.data()+(row-y)*w;
            for (int x=std::max(0,left);x<std::min(r.w,left+w);++x) {
                auto &dest=r.pixels[(row-r.top)*r.w+x];
                dest=over(dest,color,p[x-left]);
            }
        }
    }
};

struct Toolbar {
    std::array<Label,27> labels;
    bool translated=false;
    Label notice;
    int toastHeight=0;
    static constexpr int custom=27, languageButton=7;
    static int tooltip(int id) {return id==languageButton?26:id+15;}
    const Label &label(int i) const {return i==custom?notice:labels.at(i);}
    RECT outer{}, buttons[8]{};
    double dpi=1;
    int hover=-1, hint=-1, toast=-1, displayDpi=0;
    int px(int n) const { return integer(n*dpi); }
    void load(const wstring &path, int scale) {
        dpi=scale/96.;
        int nearest=96;
        for (int test:{120,144,168,192,240,288})
            if (abs(test-scale)<abs(nearest-scale)) nearest=test;
        if (nearest==displayDpi && translated==language::chinese) return;
        Handle f;
        f.open(path+(language::chinese?L"toolbar-zh-":L"toolbar-en-")+std::to_wstring(nearest)+L".bin");
        for (auto &label:labels) {
            f.read(&label.w,2); f.read(&label.h,2);
            require(label.w && label.w<=2400 && label.h && label.h<=128,"Invalid toolbar bitmap");
            label.pixels.resize(label.w*label.h);
            f.read(label.pixels.data(),DWORD(label.pixels.size()));
        }
        translated=language::chinese;
        displayDpi=nearest;
    }
    void layout(int w) {
        bool compact=w<px(460);
        const int widths[]={98,60,60,32,54,36,26,40};
        int x=5,y=5,right=0;
        for (int i:{languageButton,0,1,2,3,4,5,6}) {
            if (compact && i==3) {x=5;y+=29;}
            buttons[i]={px(x),px(y),px(x+widths[i]),px(y+26)};
            right=std::max(right,x+widths[i]+5);
            x+=widths[i]+3;
        }
        int l=w-px(10+right),t=px(10);
        outer={l,t,w-px(10),t+px(y+31)};
        for (auto &b:buttons) OffsetRect(&b,l,t);
    }
    int hit(int x,int y) const {
        if (!inRect(outer,x,y)) return -1;
        for (int i=0;i<8;++i) if (inRect(buttons[i],x,y)) return i;
        return -2;
    }
    void box(Raster &r, RECT rect, int radius, uint32_t rgb, uint32_t edge) const {
        if (rect.top>=r.bottom || rect.bottom<=r.top) return;
        const int rd=px(radius);
        for (int y=std::max<int>(r.top,rect.top); y<std::min<int>(r.bottom,rect.bottom);++y) {
            int v=std::max(0L,rd-std::min(y-rect.top,rect.bottom-1-y));
            const int left=std::max<int>(0,rect.left),right=std::min<int>(r.w,rect.right);
            const int start=std::max<int>(left,rect.left+rd),end=std::min<int>(right,rect.right-rd);
            auto row=r.pixels.data()+(y-r.top)*r.w;
            // Inside both corner radii the signed distance is constant.
            // Preserve the original antialiasing on the boundary rows.
            for (int x=left;x<right;++x) {
                if (x==start && x<end && rd-v>1) {
                    std::fill(row+x,row+end,rgb|0xff000000);
                    x=end-1;
                    continue;
                }
                int u=std::max(0L,rd-std::min(x-rect.left,rect.right-1-x));
                double cover=rd+.5-std::sqrt(double(u*u+v*v));
                if (cover<=0) continue;
                auto &dest=r.pixels[(y-r.top)*r.w+x];
                if (cover>1.5) dest=rgb|0xff000000;
                else {
                    dest=over(dest,edge,integer(std::min(cover,1.)*255));
                    if (cover>.5) dest=over(dest,rgb,integer((cover-.5)*255));
                }
            }
        }
    }
    RECT messageRect(const Raster &r,int number,int y,int x=-1) const {
        auto &text=label(number);
        int w=text.w+px(24);
        if (x<0) x=(r.w-w)/2;
        x=std::max(px(4),std::min(x,r.w-w-px(4)));
        return {x,y,x+w,y+px(30)};
    }
    void message(Raster &r,int number,int y,int x=-1) const {
        if (number<0) return;
        auto &text=label(number);
        auto bounds=messageRect(r,number,y,x);
        box(r,bounds,7,number==10 ? 0x603922 : 0x161922,number==10 ? 0xe8ae65 : 0x444e64);
        text.draw(r,bounds,0xf0f4fc);
    }
    void draw(Raster &r,bool pinned,bool pass,bool allowed,int format,bool hud,bool calibrating=false) const {
        if (pass) {
            message(r,10,px(12),px(12));
            return;
        }
        if (r.top<outer.bottom && r.bottom>outer.top) {
            box(r,outer,10,0x14161d,0x393d47);
            for (int i=0;i<8;++i) {
                bool selected=(i==3 && pinned) || (i==1 && hud) || (i==2 && calibrating);
                uint32_t fill=i==0 ? (hover==i ? 0x438cff : 0x235cba) :
                              i==6 && hover==i ? 0xb83440 :
                              selected ? 0x25416c : hover==i ? 0x3d4557 : 0x222633;
                uint32_t border=selected || !i ? 0x6099ff : 0x394153;
                box(r,buttons[i],6,fill,border);
                int index=i==languageButton?25:i?i+3:format;
                labels.at(index).draw(r,buttons[i],i==languageButton?0x9eccff:i==4 && !allowed?0x777e8b:0xf4f6ff);
            }
        }
        if (hint>=0 && hint==hover) message(r,tooltip(hint),outer.bottom+px(6),buttons[hint].left);
        if (toast>=0) message(r,toast,r.h-toastHeight);
    }
};
} // namespace lc
