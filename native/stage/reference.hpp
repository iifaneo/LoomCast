#pragma once
#include "raster.hpp"
#include "../preview.hpp"
#include <commdlg.h>

#pragma comment(lib, "comdlg32")
namespace lc::calibration {
using Byte=unsigned char;
using Bytes=vector<Byte>;

// Inspect only markers and metadata. In particular neither EXIF orientation
// nor the canvas dimensions require a full-size RGB frame. Unsupported metadata
// goes to the editor and Pillow before mutating the active document.
struct Source {
    Handle file;
    uint64_t length=0;
    unsigned w=0,h=0;
    int format=0,orientation=1;
    explicit Source(const wstring &path) {
        file.open(path);
        LARGE_INTEGER size{};
        require(GetFileSizeEx(file.h,&size) && size.QuadPart>=12,"Incomplete reference file");
        length=size.QuadPart;
    }
    static unsigned u16(const Byte *p,bool be=true) {
        return be?(unsigned(p[0])<<8)|p[1]:(unsigned(p[1])<<8)|p[0];
    }
    static unsigned u32(const Byte *p,bool be=true) {
        return be?(u16(p)<<16)|u16(p+2):(u16(p+2,false)<<16)|u16(p,false);
    }
    void read(uint64_t at,void *target,unsigned size) {
        LARGE_INTEGER pos{};pos.QuadPart=at;
        require(at<=length && size<=length-at && SetFilePointerEx(file.h,pos,nullptr,FILE_BEGIN),
                "Truncated reference header");
        file.read(target,size);
    }
    bool exif(const Byte *p,size_t n) {
        if (n>=6 && !memcmp(p,"Exif\0\0",6)) {p+=6;n-=6;}
        if (n<8 || (memcmp(p,"MM",2) && memcmp(p,"II",2))) return false;
        bool be=p[0]=='M';
        if (u16(p+2,be)!=42) return false;
        size_t start=u32(p+4,be);
        if (start<8 || start>n-2) return false;
        size_t count=u16(p+start,be);
        if (count>(n-start-2)/12) return false;
        for (size_t i=0;i<count;++i) {
            auto entry=p+start+2+i*12;
            if (u16(entry,be)!=274) continue;
            if (u16(entry+2,be)!=3 || u32(entry+4,be)!=1) return false;
            orientation=u16(entry+8,be);
            return orientation>=1 && orientation<=8;
        }
        return true;
    }
    bool png() {
        format=1;
        Byte header[25];
        read(8,header,25);
        if (u32(header)!=13 || memcmp(header+4,"IHDR",4) || header[16]>8) return false;
        w=u32(header+8);h=u32(header+12);
        uint64_t pos=33;
        for (int i=0;i<65536 && pos+12<=length;++i) {
            read(pos,header,8);
            unsigned n=u32(header);
            if (n>length-pos-12) return false;
            auto type=header+4;
            if (!memcmp(type,"IEND",4)) return n==0;
            if (!memcmp(type,"acTL",4)) return false;
            if (!memcmp(type,"eXIf",4)) {
                if (!n || n>1048576) return false;
                Bytes metadata(n);read(pos+8,metadata.data(),n);
                if (!exif(metadata.data(),n)) return false;
            }
            if (!memcmp(type,"tEXt",4) || !memcmp(type,"iTXt",4) || !memcmp(type,"zTXt",4)) {
                char key[40]={};
                read(pos+8,key,std::min(39u,n));
                if (!strcmp(key,"Raw profile type exif") || !strcmp(key,"XML:com.adobe.xmp") ||
                    !strcmp(key,"exif") || !strcmp(key,"xmp")) return false;
            }
            pos+=uint64_t(n)+12;
        }
        return false;
    }
    bool jpeg() {
        format=3;
        uint64_t pos=2;
        for (int i=0;i<2048 && pos+4<=length;++i) {
            Byte header[9];read(pos,header,4);
            if (header[0]!=0xff) return false;
            auto type=header[1];
            if (type==0xff) {++pos;continue;}
            unsigned n=u16(header+2);
            if (n<2 || pos+n+2>length) return false;
            if (type==0xda) return w && h;
            if (type==0xe1) {
                Bytes metadata(n-2);read(pos+4,metadata.data(),n-2);
                if (!exif(metadata.data(),metadata.size())) return false;
            }
            if (type==0xc0 || type==0xc1 || type==0xc2) {
                if (n<8) return false;
                read(pos+4,header,6);
                if (header[0]!=8 || (header[5]!=1 && header[5]!=3)) return false;
                w=u16(header+3);h=u16(header+1);
            }
            pos+=uint64_t(n)+2;
        }
        return false;
    }
    bool identify() {
        Byte head[30];read(0,head,12);
        if (!memcmp(head,"\x89PNG\r\n\x1a\n",8)) return png();
        if (head[0]==0xff && head[1]==0xd8) return jpeg();
        if (!memcmp(head,"BM",2)) {
            read(0,head,30);
            if (u32(head+14,false)<40) return false;
            format=2;
            w=u32(head+18,false);h=u32(head+22,false);
            if (h>=0x80000000u) h=0u-h;
            return true;
        }
        if (!memcmp(head,"RIFF",4) && !memcmp(head+8,"WEBP",4)) {format=4;return true;}
        return false;
    }
};

struct Reference {
    int originalW=0,originalH=0,w=0,h=0,orientation=1,boundW=0,boundH=0;
    Bytes pixels;
    bool decode(const wstring &path,int limitW,int limitH) {
        Source source(path);
        if (!source.identify()) return false;
        Handle mapping;
        struct View {
            const Byte *data=nullptr;
            ~View(){if (data) UnmapViewOfFile(data);}
        } view;
        loomcast::WebpHeader header;
        if (source.format==4) {
            if (source.length>0xffffffffu || !loomcast::webp_available) return false;
            mapping.reset(CreateFileMappingW(source.file.h,nullptr,PAGE_READONLY,0,0,nullptr));
            if (!mapping.valid()) return false;
            view.data=static_cast<const Byte*>(MapViewOfFile(mapping.h,FILE_MAP_READ,0,0,0));
            if (!view.data || !header.load(view.data,size_t(source.length),&source.w,&source.h)) return false;
            const Byte *data=nullptr;
            if (header.metadata("XMP ",&data)) return false;
            size_t n=header.metadata("EXIF",&data);
            if (n && !source.exif(data,n)) return false;
        }
        require(source.w && source.h && source.w<=16384 && source.h<=16384 && uint64_t(source.w)*source.h<=40000000,
                "Reference limit is 40 megapixels and 16,384 pixels per side");
        boundW=limitW;boundH=limitH;
        orientation=source.orientation;
        bool transpose=orientation>=5;
        originalW=transpose?source.h:source.w;
        originalH=transpose?source.w:source.h;
        double ratio=std::min({1.,double(limitW)/originalW,double(limitH)/originalH});
        w=std::max(1,integer(source.w*ratio));
        h=std::max(1,integer(source.h*ratio));
        pixels.resize(size_t(w)*h*4);
        if (source.format==4)
            return loomcast::webp_preview(view.data,size_t(source.length),source.w,source.h,w,h,pixels.data());
        return loomcast::preview(path.c_str(),source.format,source.w,source.h,w,h,pixels.data());
    }
    void row(uint32_t *out,int y,int width,int height,unsigned opacity) const {
        if (pixels.empty() || !opacity || width<1 || height<1 || y<0 || y>=height) return;
        bool transpose=orientation>=5;
        bool flipX=orientation==2 || orientation==3 || orientation==6 || orientation==7;
        bool flipY=orientation==3 || orientation==4 || orientation==7 || orientation==8;
        int sy=(2*y+1)*(transpose?w:h)/(2*height);
        if (flipY) sy=(transpose?w:h)-1-sy;
        auto src=pixels.data()+(transpose?sy:sy*w)*4;
        int sw=transpose?h:w, delta=transpose?w*4:4;
        for (int x=0;x<width;++x) {
            int sx=(2*x+1)*sw/(2*width);
            auto p=src+(flipX?sw-1-sx:sx)*delta;
            unsigned a=(unsigned(p[3])*opacity+50)/100;
            out[x]=over(out[x],(unsigned(p[0])<<16)|(p[1]<<8)|p[2],a);
        }
    }
};
inline wstring chooseImage(HWND owner) {
    wstring path(32768,L'\0');
    OPENFILENAMEW dlg{sizeof dlg};
    dlg.hwndOwner=owner;
    constexpr char pattern[]="Reference images (*.jpg, *.jpeg, *.png, *.bmp, *.webp)\0*.jpg;*.jpeg;*.png;*.bmp;*.webp\0";
    const auto filter=wide(language::tr(string(pattern,sizeof(pattern)-1)));
    dlg.lpstrFilter=filter.c_str();
    const auto title=language::translated(L"Choose reference image");
    dlg.lpstrTitle=title.c_str();
    dlg.lpstrFile=path.data();
    dlg.nMaxFile=DWORD(path.size());
    dlg.Flags=OFN_FILEMUSTEXIST|OFN_PATHMUSTEXIST|OFN_NOCHANGEDIR|OFN_EXPLORER;
    if (!GetOpenFileNameW(&dlg)) return {};
    path.resize(wcslen(path.c_str()));
    return path;
}
} // namespace lc::calibration
