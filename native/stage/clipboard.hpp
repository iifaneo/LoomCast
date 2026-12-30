#pragma once
#include "encode.hpp"

namespace lc::output {
struct GlobalBlock {
    HGLOBAL data;
    explicit GlobalBlock(size_t bytes):data(GlobalAlloc(GMEM_MOVEABLE|GMEM_ZEROINIT,bytes)) {}
    GlobalBlock(const GlobalBlock &)=delete;
    ~GlobalBlock() {if (data) GlobalFree(data);}
    bool give(UINT format) {
        if (!data || !SetClipboardData(format,data)) return false;
        data=nullptr;
        return true;
    }
    bool assign(const Bytes &bytes) {
        auto p=GlobalLock(data);
        if (!p) return false;
        memcpy(p,bytes.data(),bytes.size());
        GlobalUnlock(data);
        return true;
    }
};

// Decode only the private PNG stream produced by Png above. It always contains
// RGBA rows with filter zero. The final Windows-owned DIB is the only large
// allocation and is requested lazily by legacy clipboard readers.
struct DibRows {
    z_stream z{};
    bool active=false;
    ~DibRows() {if (active) inflateEnd(&z);}
    bool unpack(const ClipboardImage &image,uint8_t *out,size_t stride,bool alpha) {
        const auto &src=image.png;
        if (inflateInit(&z)!=Z_OK) return false;
        active=true;
        Bytes row(1+4*image.w);
        size_t next=8;
        int rc=Z_OK;
        for (int y=image.h-1;y>=0;--y) {
            z.next_out=row.data();
            z.avail_out=unsigned(row.size());
            while (z.avail_out) {
                if (rc==Z_STREAM_END) return false;
                if (!z.avail_in) {
                    for (;;) {
                        if (next+12>src.size()) return false;
                        const uint8_t *p=src.data()+next;
                        size_t n=(size_t(p[0])<<24)|(p[1]<<16)|(p[2]<<8)|p[3];
                        next+=n+12;
                        if (next>src.size()) return false;
                        if (!n || memcmp(p+4,"IDAT",4)) continue;
                        z.next_in=const_cast<uint8_t*>(p+8);
                        z.avail_in=unsigned(n);
                        break;
                    }
                }
                rc=inflate(&z,Z_NO_FLUSH);
                if (rc!=Z_OK && rc!=Z_STREAM_END) return false;
            }
            if (row[0]) return false;
            auto dest=out+size_t(y)*stride;
            for (int x=0;x<image.w;++x) {
                const auto rgba=row.data()+1+4*x;
                if (alpha) {
                    *dest++=rgba[2];*dest++=rgba[1];*dest++=rgba[0];*dest++=rgba[3];
                } else {
                    const unsigned a=rgba[3];
                    for (int j=2;j>=0;--j) *dest++=uint8_t((rgba[j]*a+(255-a)*255+127)/255);
                }
            }
        }
        return true;
    }
};
inline size_t dibStride(int w,bool alpha) {return (size_t(w)*(alpha?4:3)+3)&~size_t(3);}
inline size_t dibLength(const ClipboardImage &src,bool alpha) {
    return (alpha?sizeof(BITMAPV5HEADER):sizeof(BITMAPINFOHEADER))+dibStride(src.w,alpha)*src.h;
}
inline bool makeDib(const ClipboardImage &src,bool alpha,void *data) {
    auto header=static_cast<BITMAPINFOHEADER*>(data);
    header->biSize=alpha?sizeof(BITMAPV5HEADER):sizeof(BITMAPINFOHEADER);
    header->biWidth=src.w;header->biHeight=src.h;
    header->biPlanes=1;header->biBitCount=alpha?32:24;
    header->biCompression=alpha?BI_BITFIELDS:BI_RGB;
    size_t stride=dibStride(src.w,alpha);
    header->biSizeImage=DWORD(stride*src.h);
    if (alpha) {
        auto v5=static_cast<BITMAPV5HEADER*>(data);
        v5->bV5RedMask=0xff0000;v5->bV5GreenMask=0xff00;v5->bV5BlueMask=0xff;v5->bV5AlphaMask=0xff000000;
        v5->bV5CSType=LCS_sRGB;v5->bV5Intent=LCS_GM_IMAGES;
    }
    return DibRows{}.unpack(src,static_cast<uint8_t*>(data)+header->biSize,stride,alpha);
}

struct Clipboard {
    ClipboardImage pending;
    bool rgb=false,rgba=false;
    void clear() {pending={};rgb=rgba=false;}
    bool put(HWND hwnd,ClipboardImage &&image) {
        UINT fmt=RegisterClipboardFormatW(L"PNG"),mime=RegisterClipboardFormatW(L"image/png");
        if (!fmt || image.png.empty()) return false;
        GlobalBlock png(image.png.size()),alias(image.png.size());
        if (!png.assign(image.png)) return false;
        bool second=mime && alias.assign(image.png);
        if (!OpenClipboard(hwnd)) return false;
        bool ok=EmptyClipboard() && png.give(fmt);
        if (ok) {
            if (second) alias.give(mime);
            pending=std::move(image);
            rgb=rgba=true;
            SetClipboardData(CF_DIBV5,nullptr);
            SetClipboardData(CF_DIB,nullptr);
        }
        CloseClipboard();
        return ok;
    }
    void render(UINT id) noexcept {
        bool alpha=id==CF_DIBV5;
        if (!alpha && id!=CF_DIB) return;
        bool &needed=alpha?rgba:rgb;
        if (!needed || pending.png.empty()) return;
        GlobalBlock block(dibLength(pending,alpha));
        if (!block.data) return;
        if (auto p=GlobalLock(block.data)) {
            bool ready=false;
            try {ready=makeDib(pending,alpha,p);} catch (...) {}
            GlobalUnlock(block.data);
            if (ready && block.give(id)) needed=false;
        }
        if (!rgb && !rgba) clear();
    }
    void finish(HWND hwnd) {
        if (pending.png.empty() || !OpenClipboard(hwnd)) return;
        if (GetClipboardOwner()==hwnd) {
            render(CF_DIBV5);
            render(CF_DIB);
        }
        CloseClipboard();
    }
};
} // namespace lc::output
