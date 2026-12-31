#pragma once
#include "geometry.hpp"
#include <dwmapi.h>
#pragma comment(lib,"dwmapi")

namespace lc {
// Premultiplied BGRA. Draw into bounded bands and let GDI hold the display
// surface. A stroke's coverage is combined before blending so overlapping
// round joins never darken when sampled more densely.
inline uint32_t over(uint32_t dest, uint32_t rgb, unsigned alpha) {
    if (alpha == 255) return rgb | 0xff000000;
    if (!alpha) return dest;
    uint32_t inv = 255-alpha;
    // Process two channels at once. The sum plus the rounding bias fits
    // in 16 bits, so the lanes cannot carry. For 0..65152 the expression
    // (n + 1 + (n >> 8)) >> 8 is exactly n / 255 rounded down.
    auto pair=[&](uint32_t d,uint32_t s) {
        constexpr uint32_t lanes=0x00ff00ff;
        uint32_t n=(d&lanes)*inv + (s&lanes)*alpha + 0x007f007f;
        return ((n + 0x00010001 + ((n>>8)&lanes))>>8)&lanes;
    };
    return pair(dest,rgb) | (pair(dest>>8,(rgb>>8)|0xff0000)<<8);
}

struct Ink {
    Span span;
    uint32_t rgb;
    double radius;
    int alpha, top, bottom;
};
struct Raster {
    static constexpr int bandHeight = 32;
    vector<uint32_t> pixels;
    vector<unsigned char> mask;
    vector<int> touched;
    vector<Ink> inks;
    int w=0, h=0, top=0, bottom=0;
    double scale=1, ox=0, oy=0;
    // Own screen coordinates. A trial can disappear between two WM_PAINTs,
    // and a band must never read points from a discarded model.
    vector<Point> points;
    int sourceWidth=0,sourceHeight=0,rightEdge=0;
    Point device(Point p) const { return {ox+scale*p.x,oy+scale*p.y}; }

    void plan(const Drawing &drawing, const Model &model, const Json &state, int width, int height, double dpi,
              int leftMargin=0, int rightMargin=0) {
        sourceWidth=drawing.w; sourceHeight=drawing.h;
        points.resize(drawing.points.size());
        w=width; h=height;
        // Guides, the underlay and inverse pin picking share this transform.
        const int left=std::min(leftMargin,w-1),right=std::max(left+1,w-rightMargin);
        scale=std::min(double(right-left)/drawing.w,double(h)/drawing.h);
        const double pad=(right-left-drawing.w*scale)*.5;
        ox=left+pad; oy=(h-drawing.h*scale)*.5;
        rightEdge=right-integer(pad);
        pixels.resize(w*bandHeight);
        mask.assign(w*bandHeight,0);
        inks.clear();
        inks.reserve(drawing.lines.size());
        const auto &visibility=state.at("pen_visibility");
        const double weight=state.at("stroke_scale");
        for (int i=0;i<layerCount;++i) {
            const string &name=model.layers[i];
            if (!state.at("layer_visibility").at(name).get<bool>()) continue;
            const double opacity=state.at("layer_opacity").at(name);
            for (const Span &s:drawing.lines) {
                if (s.layer!=i) continue;
                const Pen &pen=model.pens.at(s.pen);
                double alpha=opacity*pen.alpha*(s.occluded?.28:1.);
                if (!visibility.at(pen.name).get<bool>() || alpha<=.005) continue;
                double lo=h, hi=0;
                for (size_t j=s.start;j<s.start+s.count;j++) {
                    points[j]=device(drawing.points[j]);
                    const double y=points[j].y;
                    lo=std::min(lo,y); hi=std::max(hi,y);
                }
                double radius=std::max(.6*dpi,pen.width*weight*scale)*.5;
                inks.push_back({s,pen.rgb,radius,integer(alpha*255),
                                int(std::floor(lo-radius-.5)),int(std::ceil(hi+radius+.5))});
            }
        }
    }
    void prepareStrip(const Raster &source) {
        w=source.w; h=source.h;
        scale=source.scale; ox=source.ox; oy=source.oy; rightEdge=source.rightEdge;
        pixels.resize(w*bandHeight);
        mask.resize(w*bandHeight,0);
    }
    void segment(Point a, Point b, double radius) {
        const double pad=radius+.5;
        if (std::max(a.y,b.y)+pad<top || std::min(a.y,b.y)-pad>=bottom) return;
        const double dx=b.x-a.x, dy=b.y-a.y, length2=dx*dx+dy*dy;
        double minX=std::min(a.x,b.x), maxX=std::max(a.x,b.x);
        // Only pixel centres in the open interval can receive ink.
        // Reject whole rows before evaluating any point-to-segment distance.
        auto lower=[](double bound,int first) {return std::max(first,int(bound+.5));};
        auto upper=[](double bound,int last) {return std::min(last,int(bound+.5));};
        int y0=lower(std::min(a.y,b.y)-pad,top);
        int y1=upper(std::max(a.y,b.y)+pad,bottom);
        int l=lower(minX-pad,0);
        int r=upper(maxX+pad,w);
        if (y0>=y1 || l>=r) return;
        const double inv=length2>eps ? 1./length2 : 0.;
        const bool narrow = maxX-minX>16 && std::abs(dy)>4;
        const double slope=narrow ? dx/dy : 0.;
        const double extent=pad*(1+std::abs(slope));
        for (int y=y0;y<y1;++y) {
            double v=y+.5-a.y;
            int left=l, right=r;
            if (narrow) {
                double mid=a.x+slope*v;
                left=lower(mid-extent,l);
                right=upper(mid+extent,r);
            }
            for (int x=left;x<right;++x) {
                const double u=x+.5-a.x, t=clamp((u*dx+v*dy)*inv,0.,1.);
                const double px=u-t*dx, py=v-t*dy, d=px*px+py*py;
                if (d>=pad*pad) continue;
                double strength=std::min(1.,std::min(radius*2,pad-std::sqrt(d)));
                int index=(y-top)*w+x;
                auto value=static_cast<unsigned char>(strength*255+.5);
                if (value<=mask[index]) continue;
                if (!mask[index]) touched.push_back(index);
                mask[index]=value;
            }
        }
    }
    template<class Underlay>
    void render(const Raster &source, int y, int bg, bool pass, double dpi,Underlay drawUnderlay) {
        top=y; bottom=std::min(y+bandHeight,h);
        const int l=integer(ox), r=rightEdge, t=integer(oy), b=h-t;
        const int cell=integer(16*dpi);
        for (int row=y;row<bottom;++row) {
            auto line=pixels.data()+(row-y)*w;
            if (bg==0) {
                std::fill_n(line,w,pass ? 0 : 0x02000000);
            } else {
                if (row<t || row>=b || l>=r) {std::fill_n(line,w,0);continue;}
                std::fill_n(line,l,0);
                std::fill(line+r,line+w,0);
                if (bg==3) {
                    for (int x=l;x<r;x+=cell)
                        std::fill(line+x,line+std::min(x+cell,r),((x-l)/cell+(row-t)/cell)%2 ? 0xff2e313a : 0xff3e424c);
                } else std::fill(line+l,line+r,bg==1 ? 0xfffaf8f4 : 0xff2a2d36);
            }
            if (row>=t && row<b && l<r) drawUnderlay(line+l,row-t,r-l,b-t);
            if ((bg || !pass) && row>=t && row<b) {
                int thickness=std::max(1,integer(dpi));
                if (row<t+thickness || row>=b-thickness) {
                    for (int x=l;x<r;++x) line[x]=over(line[x],0xffffff,pass ? 18 : 36);
                } else if (l<r) {
                    line[l]=over(line[l],0xffffff,pass ? 18 : 36);
                    line[r-1]=over(line[r-1],0xffffff,pass ? 18 : 36);
                }
            }
        }
        for (const auto &ink:source.inks) {
            if (ink.top>=bottom || ink.bottom<=top) continue;
            auto &s=ink.span;
            auto pts=source.points.data()+s.start;
            Point a=pts[0];
            for (size_t j=1;j<s.count;++j) {
                Point bpt=pts[j];
                segment(a,bpt,ink.radius);
                a=bpt;
            }
            for (int index:touched) {
                pixels[index]=over(pixels[index],ink.rgb,(mask[index]*ink.alpha+127)/255);
                mask[index]=0;
            }
            touched.clear();
        }
    }
};

struct Surface {
    HDC dc=nullptr;
    HBITMAP bitmap=nullptr;
    HGDIOBJ original=nullptr;
    int w=0,h=0;
    // On a composed desktop Windows consumes premultiplied BGRA bands
    // directly from the client DC. Keep a full bitmap only for older
    // configurations that require UpdateLayeredWindow, or a screen dump.
    bool buffered=false, glass=false, compositionChanged=true;
    int lastAlpha=-1;
    ~Surface() { release(); }
    void release() {
        if (dc && original) SelectObject(dc,original);
        if (bitmap) DeleteObject(bitmap);
        if (dc) DeleteDC(dc);
        dc=nullptr; bitmap=nullptr; original=nullptr;
        w=h=0;
        lastAlpha=-1;
    }
    void prepare(HWND hwnd, int width, int height, bool alpha) {
        require(width>0 && height>0 && width<=32768 && height<=32768 &&
                uint64_t(width)*height<=100000000, "Invalid canvas size");
        if (compositionChanged || alpha!=(glass || buffered)) {
            compositionChanged=false;
            bool composed=false;
            if (alpha) {
                BOOL enabled=FALSE;
                HIGHCONTRASTW contrast{sizeof(contrast)};
                MARGINS all{-1,-1,-1,-1};
                composed=SUCCEEDED(DwmIsCompositionEnabled(&enabled)) && enabled &&
                    SystemParametersInfoW(SPI_GETHIGHCONTRAST,sizeof(contrast),&contrast,0) &&
                    !(contrast.dwFlags&HCF_HIGHCONTRASTON) &&
                    SUCCEEDED(DwmExtendFrameIntoClientArea(hwnd,&all));
            }
            if (!composed && glass) {
                MARGINS none{};
                DwmExtendFrameIntoClientArea(hwnd,&none);
            }
            glass=composed;
        }
        bool needBitmap=alpha && !glass;
        if (needBitmap!=buffered) {
            release();
            LONG_PTR ex=GetWindowLongPtrW(hwnd,GWL_EXSTYLE);
            SetWindowLongPtrW(hwnd,GWL_EXSTYLE,ex & ~WS_EX_LAYERED);
            SetWindowLongPtrW(hwnd,GWL_EXSTYLE,ex | WS_EX_LAYERED);
            buffered=needBitmap;
        }
        if (!buffered) {w=width;h=height;return;}
        prepareBitmap(width,height);
    }
    void prepareBitmap(int width,int height) {
        if (width==w && height==h && dc) return;
        release();
        HDC screen=GetDC(nullptr);
        dc=CreateCompatibleDC(screen);
        bitmap=CreateCompatibleBitmap(screen,width,height);
        ReleaseDC(nullptr,screen);
        require(bitmap && dc,"Cannot create the display canvas");
        original=SelectObject(dc,bitmap);
        require(original && original!=HGDI_ERROR, "Cannot select the display canvas");
        w=width; h=height;
    }
    void upload(const Raster &r,HDC target) const {
        BITMAPINFO info{};
        auto &b=info.bmiHeader;
        b.biSize=sizeof(b); b.biWidth=w; b.biHeight=r.top-r.bottom; b.biPlanes=1; b.biBitCount=32;
        SetDIBitsToDevice(target,0,r.top,w,r.bottom-r.top,0,0,0,r.bottom-r.top,
                          r.pixels.data(),&info,DIB_RGB_COLORS);
    }
    void present(HWND hwnd, int bg, double opacity) {
        if (buffered) {
            SIZE size{w,h};
            POINT origin{};
            BLENDFUNCTION blend{AC_SRC_OVER,0,static_cast<BYTE>(integer(255*opacity)),AC_SRC_ALPHA};
            require(UpdateLayeredWindow(hwnd,nullptr,nullptr,&size,dc,&origin,0,&blend,ULW_ALPHA)!=FALSE,
                    "Cannot refresh the transparent canvas");
        } else {
            int alpha=bg==2 ? 242 : bg==3 ? 235 : 255;
            if (lastAlpha!=integer(opacity*alpha)) {
                lastAlpha=integer(opacity*alpha);
                // A colour key would allocate an additional full-frame surface.
                require(SetLayeredWindowAttributes(hwnd,0,BYTE(lastAlpha),LWA_ALPHA)!=FALSE,
                        "Cannot set window opacity");
            }
            RedrawWindow(hwnd,nullptr,nullptr,RDW_INVALIDATE|RDW_UPDATENOW|RDW_NOERASE);
        }
    }
};
} // namespace lc
