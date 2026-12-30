// Windows 10+ interactive compositor check. Two tiny non-activating test
// windows are removed on exit. Only solid swatches over our opaque control
// are sampled. Do not run this on a locked or disconnected desktop.
#include "raster.hpp"
#include <cstdio>

namespace {
using namespace lc;
constexpr int width=52,height=52;
constexpr int left=120,top=28;
constexpr DWORD flags=WS_EX_NOACTIVATE|WS_EX_TOOLWINDOW|WS_EX_TOPMOST;
struct Tile {
    Surface surface;
    Raster raster;
    bool back=false,pass=false,flip=false;
    void paint(HDC dc) {
        constexpr uint32_t ink[]={0xff00ff00,0x80008000,0x02000000,0xff334455};
        raster.pixels.resize(width*Raster::bandHeight);
        for (int y=0;y<height;y+=Raster::bandHeight) {
            raster.top=y;raster.bottom=std::min(y+Raster::bandHeight,height);
            for (int row=y;row<raster.bottom;++row) {
                auto strip=((row/10)+(flip?1:0))%4;
                uint32_t value=back?0xffff0011:(pass && strip==2?0:ink[strip]);
                std::fill_n(raster.pixels.data()+(row-y)*width,width,value);
            }
            surface.upload(raster,dc);
        }
    }
};
LRESULT CALLBACK dispatch(HWND hwnd,UINT msg,WPARAM w,LPARAM l) {
    if (msg==WM_NCCREATE) {
        auto *cs=reinterpret_cast<CREATESTRUCTW*>(l);
        SetWindowLongPtrW(hwnd,GWLP_USERDATA,reinterpret_cast<LONG_PTR>(cs->lpCreateParams));
    }
    auto *tile=reinterpret_cast<Tile*>(GetWindowLongPtrW(hwnd,GWLP_USERDATA));
    if (msg==WM_ERASEBKGND) return 1;
    if (msg==WM_PAINT && tile) {
        PAINTSTRUCT ps{};
        auto dc=BeginPaint(hwnd,&ps);
        if (!tile->surface.buffered) tile->paint(dc);
        EndPaint(hwnd,&ps);
        return 0;
    }
    return DefWindowProcW(hwnd,msg,w,l);
}
void flush() {
    MSG msg{};
    while (PeekMessageW(&msg,nullptr,0,0,PM_REMOVE)) {
        TranslateMessage(&msg);DispatchMessageW(&msg);
    }
    GdiFlush();
    require(SUCCEEDED(DwmFlush()),"Desktop compositor unavailable");
}
struct TestWindow {
    Tile tile;
    HWND hwnd;
    explicit TestWindow(HWND owner=nullptr) {
        tile.back=!owner;
        tile.surface.w=width;tile.surface.h=height;
        hwnd=CreateWindowExW(flags|(owner?WS_EX_LAYERED:0),L"LoomCastCompositionTest",L"LoomCast",
            WS_POPUP,left,top,width,height,owner,nullptr,GetModuleHandle(nullptr),&tile);
        require(hwnd!=nullptr,"Cannot create test surface");
    }
    ~TestWindow(){DestroyWindow(hwnd);}
    void show(){ShowWindow(hwnd,SW_SHOWNOACTIVATE);UpdateWindow(hwnd);flush();flush();}
};
using Swatches=std::array<COLORREF,4>;
Swatches check(HWND control,bool reference,bool pass,int alpha) {
    TestWindow front(control);
    auto &tile=front.tile;
    auto &s=tile.surface;
    if (pass) SetWindowLongPtrW(front.hwnd,GWL_EXSTYLE,flags|WS_EX_LAYERED|WS_EX_TRANSPARENT);
    tile.pass=pass;
    for (int i=0;i<3;++i) {
        int background=i==1?2:0;
        tile.flip=i!=2;
        if (reference) {
            if (background) continue;
            s.buffered=true;s.prepareBitmap(width,height);
            tile.paint(s.dc);
        } else {
            s.prepare(front.hwnd,width,height,!background);
            require(!s.buffered && s.glass==(!background),"Cannot test composed background");
        }
        s.present(front.hwnd,background,alpha/255.);
        if (!i) front.show();
        else flush();
    }
    flush();
    Swatches result{};
    for (int i=0;i<4;++i) {
        POINT p{left+10,top+5+i*10};
        // The legacy bitmap path rounds 2/255 at 20% opacity down to
        // zero and loses the hit target. The new path must keep it draggable
        // until the user explicitly switches on click-through.
        bool hole=reference && alpha==51 && i==2;
        if (WindowFromPoint(p)!=((pass || hole)?control:front.hwnd)) {
            std::fprintf(stderr,"Pointer mismatch: reference=%d pass=%d opacity=%d swatch=%d\n",
                         int(reference),int(pass),alpha,i);
            throw std::runtime_error("Incorrect pointer target or obstructed test");
        }
        auto dc=GetDC(nullptr);
        result[i]=GetPixel(dc,p.x,p.y);
        ReleaseDC(nullptr,dc);
        require(result[i]!=CLR_INVALID,"Could not read test swatch");
    }
    return result;
}
}
int main() {
    try {
        SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
        WNDCLASSW wc{};
        wc.hInstance=GetModuleHandle(nullptr);
        wc.lpszClassName=L"LoomCastCompositionTest";wc.lpfnWndProc=dispatch;
        require(RegisterClassW(&wc)!=0,"Test class failed");
        TestWindow control;
        control.show();
        for (int alpha:{255,137,51}) for (bool pass:{false,true}) {
            auto expected=check(control.hwnd,true,pass,alpha);
            require(expected[0]!=expected[1] && expected[1]!=expected[2],"No colour contrast in control");
            auto actual=check(control.hwnd,false,pass,alpha);
            require(actual==expected,"Compositor changed the overlay colours");
        }
        puts("24 colour and pointer checks passed across transparent/solid transitions");
    } catch (const std::exception &e) {
        std::fprintf(stderr,"%s\n",e.what());
        return 1;
    }
}
