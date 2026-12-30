#pragma once
#include "presets.hpp"

namespace lc::presets {
// A bounded decoder for LoomCast's own 8-bit, non-interlaced PNG thumbnails.
// Unsupported files simply have no preview. User reference images are handled
// by the editor's platform decoders and never use this small format reader.
struct Thumbnail {
    int width=0,height=0;
    vector<uint32_t> pixels;
    static unsigned big(const uint8_t *p) {
        return (unsigned(p[0])<<24)|(p[1]<<16)|(p[2]<<8)|p[3];
    }
    static int paeth(int a,int b,int c) {
        int x=std::abs(b-c),y=std::abs(a-c),z=std::abs(a+b-2*c);
        return x<=y && x<=z?a:y<=z?b:c;
    }
    bool load(const wstring &path,int boundW,int boundH) {
        auto file=Paths::bytes(path);
        auto data=file.data();
        if (file.size()<45 || memcmp(data,"\x89PNG\r\n\x1a\n",8)) return false;
        if (big(data+8)!=13 || memcmp(data+12,"IHDR",4) || data[24]!=8 || (data[25]!=6 && data[25]!=2) ||
            data[26] || data[27] || data[28]) return false;
        unsigned w=big(data+16),h=big(data+20),channels=(data[25]==6?4:3);
        if (!w || !h || w>512 || h>512) return false;
        Bytes compressed;
        bool complete=false;
        for (size_t pos=8;pos+12<=file.size();) {
            auto n=big(data+pos);
            if (n>file.size()-pos-12) return false;
            if (crc32(0,data+pos+4,n+4)!=big(data+pos+8+n)) return false;
            if (!memcmp(data+pos+4,"IDAT",4))
                compressed.insert(compressed.end(),data+pos+8,data+pos+8+n);
            else if (!memcmp(data+pos+4,"IEND",4)) {complete=true;break;}
            pos+=n+12;
        }
        if (!complete || compressed.empty()) return false;
        unsigned stride=1+w*channels;
        uLongf n=stride*h;
        Bytes raw(n);
        if (uncompress(raw.data(),&n,compressed.data(),uLong(compressed.size()))!=Z_OK || n!=stride*h) return false;
        for (unsigned y=0;y<h;++y) {
            auto p=raw.data()+y*stride;
            auto filter=*p++;
            if (filter>4) return false;
            if (!filter) continue;
            for (unsigned i=0;i<stride-1;++i,++p) {
                int a=i<channels?0:*(p-channels);
                int b=y?*(p-stride):0;
                int c=y && i>=channels?*(p-stride-channels):0;
                *p+=uint8_t(filter==1?a:filter==2?b:filter==3?(a+b)/2:paeth(a,b,c));
            }
        }
        auto scale=std::min(double(boundW)/w,double(boundH)/h);
        width=std::max(1,integer(w*scale));height=std::max(1,integer(h*scale));
        pixels.resize(width*height);
        for (int y=0;y<height;++y) for (int x=0;x<width;++x) {
            unsigned left=x*w/width,top=y*h/height;
            unsigned right=std::max(left+1,(x+1)*w/width),bottom=std::max(top+1,(y+1)*h/height);
            uint32_t red=0,green=0,blue=0;
            for (unsigned j=top;j<bottom;++j) for (unsigned i=left;i<right;++i) {
                auto p=raw.data()+j*stride+1+i*channels;
                unsigned alpha=channels==4?p[3]:255;
                red+=p[0]*alpha;green+=p[1]*alpha;blue+=p[2]*alpha;
            }
            unsigned total=(bottom-top)*(right-left)*255;
            pixels[y*width+x]=0xff000000u|((red/total)<<16)|((green/total)<<8)|(blue/total);
        }
        return true;
    }
    void draw(Raster &r,const RECT &box,const RECT &clip) const {
        if (pixels.empty()) return;
        int x0=(box.left+box.right-width)/2,y0=(box.top+box.bottom-height)/2;
        int top=std::max({y0,int(clip.top),r.top}),bottom=std::min({y0+height,int(clip.bottom),r.bottom});
        if (x0<0 || x0+width>r.w) return;
        for (int y=top;y<bottom;++y)
            memcpy(r.pixels.data()+(y-r.top)*r.w+x0,pixels.data()+(y-y0)*width,width*4);
    }
};
} // namespace lc::presets
