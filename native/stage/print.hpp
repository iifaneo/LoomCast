#pragma once
#include "camera.hpp"
#include "encode.hpp"
#include <emmintrin.h>
#include "mask.h"
#include <memory>

namespace lc::output {
struct Stroke {
    string part;
    int layer;
    Pen pen;
    vector<Point> points;
    bool occluded=false;
    double opacity() const {return pen.alpha*(occluded?.28:1.);}
};
struct Page {
    int w=0, h=0;
    vector<Stroke> lines;
    int mode=0;
};
inline uint8_t byte(float v) {
    // Windows x64 guarantees SSE2. Conversion follows the same round-to-nearest
    // ties-to-even mode as nearbyint without an out-of-line call per channel.
    return uint8_t(clamp(_mm_cvtss_si32(_mm_set_ss(v)),0,255));
}
inline void over(uint8_t *dest,const uint8_t *rgb,float alpha) {
    if (alpha<=0.f) return;
    if (!dest[3] || alpha>=1.f) {
        memcpy(dest,rgb,3);
        dest[3]=byte(alpha*255.f);
        return;
    }
    float wt=dest[3]*(1.f/255.f)*(1.f-alpha),total=alpha+wt,inv=1.f/total;
    for (int i=0;i<3;++i) dest[i]=byte((rgb[i]*alpha+dest[i]*wt)*inv);
    dest[3]=byte(total*255.f);
}
struct Mask {
    uint32_t color;
    double opacity;
    vector<LC_Command> commands;
    int left=INT_MAX,top=INT_MAX,right=0,bottom=0,padding=0;
    vector<const Stroke *> paths;
    void plan(const Stroke &line,int scale,double weight) {
        paths.push_back(&line);
        padding=std::max(padding,int(std::ceil(std::max(.5,line.pen.width*weight*scale)))+2);
        for (auto &p:line.points) {
            left=std::min(left,int(std::floor(p.x*scale)));
            top=std::min(top,int(std::floor(p.y*scale)));
            right=std::max(right,int(std::ceil(p.x*scale)));
            bottom=std::max(bottom,int(std::ceil(p.y*scale)));
        }
    }
    void prepare(int w,int h,int scale,double weight) {
        left=std::max(0,left-padding); top=std::max(0,top-padding);
        right=std::min(w,right+padding);bottom=std::min(h,bottom+padding);
        if (right>left && bottom>top) for (auto line:paths) record(*line,scale,weight);
    }
    Mask(uint32_t c,double alpha):color(c),opacity(alpha) {}
    void add(Point a,Point b,int width,int last=0,float start=0,float end=0) {
        auto &c=commands.emplace_back();
        c={int(a.x),int(a.y),int(b.x),int(b.y),width,last,start,end};
    }
    // Construct the Pillow curve join before clipping a command to a strip.
    static double heading(Point a,Point b) {
        double d=std::atan2(b.x-a.x,a.y-b.y)*(180./pi);
        return d<0?d+360.:d;
    }
    void joint(Point a,Point p,Point b,int width) {
        double from=heading(a,p),to=heading(p,b);
        if (from==to) return;
        const bool reverse=(to>from && to-180>from)||(to<from && to+180>from);
        const double r=.5*width-1.;
        double start=reverse?to+90:from-90, end=reverse?from+90:to-90;
        add({p.x-r,p.y-r},{p.x+r,p.y+r},-1,0,float(start-90),float(end-90));
        if (width>8) {
            auto edge=[&](double angle) {
                angle=(angle+(reverse?90.:-90.)-90.)*rad;
                return Point{p.x+std::trunc(r*std::cos(angle)),p.y+std::trunc(r*std::sin(angle))};
            };
            add(edge(from),p,3);
            add(p,edge(to),3);
        }
    }
    void record(const Stroke &line,int scale,double weight) {
        const auto &pts=line.points;
        double r=std::max(.5,line.pen.width*weight*scale);
        require(r<=512,"Stroke width out of range");
        int width=std::max(1,int(std::nearbyint(2*r)));
        auto point=[&](size_t i) {return Point{(pts[i].x*scale-left)*2,(pts[i].y*scale-top)*2};};
        for (size_t i=1;i<pts.size();++i) {
            add(point(i-1),point(i),width,i+1==pts.size());
            if (width>4 && i>1) joint(point(i-2),point(i-1),point(i),width);
        }
        if (r>=.75) for (Point p:{point(0),point(pts.size()-1)})
            add({p.x-r,p.y-r},{p.x+r,p.y+r},0);
    }
    void paint(Bytes &scratch,vector<uint8_t *> &rows,int stride,int n,int y,uint8_t *layer,bool first) const {
        int y0=std::max(y,top),w=right-left,h=std::min(bottom,y+n)-y0;
        if (w<=0 || h<=0) return;
        for (int j=0;j<2*h;++j) rows[j]=scratch.data()+2*j*w;
        layer+=4*((y0-y)*stride+left);
        memset(scratch.data(),0,4*w*h);
        require(lc_draw(rows.data(),2*w,2*h,commands.data(),commands.size(),2*(y0-top))!=0,"Cannot draw guides");
        uint8_t rgb[]={uint8_t(color>>16),uint8_t(color>>8),uint8_t(color)};
        float op=float(opacity),factor=float(opacity*(1./255.));
        for (int i=0;i<h;++i) {
            auto a=scratch.data()+4*i*w;
            auto b=a+2*w;
            for (int x=0;x<w;++x) {
                if (x+16<=w && blank8(a+2*x) && blank8(b+2*x)) {x+=15;continue;}
                int j=2*x;
                int sum=a[j]+a[j+1]+b[j]+b[j+1];
                if (sum) {
                    int v=(sum+3)>>2;
                    auto p=layer+4*(i*stride+x);
                    if (first) {memcpy(p,rgb,3); p[3]=byte(v*op);}
                    else over(p,rgb,v*factor);
                }
            }
        }
    }
};
inline void rasterize(const Page &page,const Json &filters,int scale,bool transparent,
                      const wstring &directory,bool psd,bool png,ClipboardImage *copy=nullptr,Checksums *sums=nullptr) {
    int w=page.w*scale,h=page.h*scale;
    require(w>0 && h>0 && w<=65536 && h<=65536 && int64_t(w)*h<=640000000,
            "Canvas size out of range");
    double weight=filters.at("stroke_scale");
    bool visible[layerCount];
    float alpha[layerCount];
    vector<Mask> groups[layerCount];
    for (int k=0;k<layerCount;++k) {
        visible[k]=filters.at("layer_visibility").at(layerNames[k]);
        alpha[k]=float(filters.at("layer_opacity").at(layerNames[k]).get<double>()/255.);
    }
    for (auto &line:page.lines) {
        if (line.points.size()<2 || line.pen.alpha<=0 ||
            !filters.at("pen_visibility").value(line.pen.name,true)) continue;
        require(unsigned(line.layer)<layerCount,"Invalid output layer");
        if (!psd && (!visible[line.layer] || !alpha[line.layer])) continue;
        auto &group=groups[line.layer];
        double op=std::nearbyint(line.opacity()*10000)*.0001;
        auto item=std::find_if(group.begin(),group.end(),[&](const Mask &m) {
            return m.color==line.pen.rgb && m.opacity==op;
        });
        if (item==group.end()) {
            group.emplace_back(line.pen.rgb,op);
            item=group.end()-1;
        }
        item->plan(line,scale,weight);
    }
    for (auto &group:groups) for (auto &mask:group) mask.prepare(w,h,scale,weight);
    PngWriter preview;
    std::unique_ptr<Psd> document;
    if (png || copy) preview.start(png?directory+L"\\guides.png":L"",w,h,copy,sums);
    if (psd) {
        document=std::make_unique<Psd>(directory,w,h,!transparent);
        for (auto &group:groups)
            document->layers.emplace_back(w,h,false,false,group.size()==1?int(group[0].color):-1);
    }
    // Smaller bands bound peak memory on large prints. For normal sizes a
    // taller strip amortizes the per-stroke setup for caps and bevels.
    const int budget=int64_t(w)*h>=4000000 ? 49152 : 98304;
    const int band=std::max(1,std::min(h,budget/w));
    Bytes pixels(w*band*4),layer(pixels.size()),scratch(pixels.size());
    vector<uint8_t *> rows(2*band);
    for (int y=0;y<h;y+=band) {
        int n=std::min(h-y,band);
        if (transparent) memset(pixels.data(),0,w*n*4);
        else for (int i=0;i<w*n;++i) memcpy(pixels.data()+4*i,paper,4);
        for (int k=0;k<layerCount;++k) {
            auto &group=groups[k];
            bool any=false;
            for (auto &mask:group) {
                if (mask.bottom<=y || mask.top>=y+n) continue;
                if (!any) memset(layer.data(),0,w*n*4);
                any=true;
                mask.paint(scratch,rows,w,n,y,layer.data(),&mask==&group[0]);
            }
            if (!any) continue;
            if (psd) document->layers[k+!transparent].append(document->spool,layer.data(),w,n,y);
            if (!visible[k] || !alpha[k]) continue;
            for (int i=0;i<w*n;++i) {
                auto p=layer.data()+i*4;
                if (i+8<=w*n && blank8(p)) {i+=7;continue;}
                if (p[3]) over(pixels.data()+i*4,p,p[3]*alpha[k]);
            }
        }
        if (psd) document->merged.append(document->spool,pixels.data(),w,n,y);
        if (png || copy) preview.append(pixels,n);
    }
    if (psd) document->finish(directory+L"\\guides.psd",filters,sums);
    if (png || copy) preview.finish();
}
} // namespace lc::output
