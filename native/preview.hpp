#pragma once
#ifdef _WIN32
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <wincodec.h>
#include <cstdint>
#ifdef LOOMCAST_WEBP
#include "src/webp/decode.h"
#include "src/webp/demux.h"
#endif
#pragma comment(lib, "windowscodecs.lib")
#pragma comment(lib, "ole32.lib")

namespace loomcast {
#ifdef LOOMCAST_WEBP
constexpr bool webp_available=true;
struct WebpHeader {
    WebPDemuxer *mux=nullptr;
    WebpHeader()=default;
    WebpHeader(const WebpHeader&)=delete;
    ~WebpHeader() {if (mux) WebPDemuxDelete(mux);}
    bool load(const unsigned char *data, size_t size, unsigned int *width, unsigned int *height) {
        WebPData input={data,size};
        mux=WebPDemux(&input);
        if (!mux || WebPDemuxGetI(mux,WEBP_FF_FORMAT_FLAGS)&ANIMATION_FLAG) return false;
        *width=WebPDemuxGetI(mux,WEBP_FF_CANVAS_WIDTH);
        *height=WebPDemuxGetI(mux,WEBP_FF_CANVAS_HEIGHT);
        return true;
    }
    size_t metadata(const char *tag, const unsigned char **out) {
        WebPChunkIterator iter;
        if (!WebPDemuxGetChunk(mux,tag,1,&iter)) return 0;
        // Chunks point into the caller-owned, read-only input buffer.
        *out=iter.chunk.bytes;
        auto n=iter.chunk.size;
        WebPDemuxReleaseChunkIterator(&iter);
        return n;
    }
};
inline bool webp_preview(const unsigned char *data, size_t size, unsigned int sw,unsigned int sh,
                         unsigned int w,unsigned int h,unsigned char *pixels) {
    WebPDecoderConfig config;
    if (!WebPInitDecoderConfig(&config) ||
        WebPGetFeatures(data,size,&config.input)!=VP8_STATUS_OK ||
        config.input.has_animation || config.input.width!=int(sw) || config.input.height!=int(sh))
        return false;
    config.options.use_scaling=1;
    config.options.scaled_width=w;
    config.options.scaled_height=h;
    config.output.colorspace=MODE_RGBA;
    config.output.is_external_memory=1;
    config.output.u.RGBA={pixels,int(w*4),size_t(w)*h*4};
    auto status=WebPDecode(data,size,&config);
    WebPFreeDecBuffer(&config.output);
    return status==VP8_STATUS_OK;
}
#else
constexpr bool webp_available=false;
struct WebpHeader {
    bool load(const unsigned char *,size_t,unsigned int *,unsigned int *) {return false;}
    size_t metadata(const char *,const unsigned char **) {return 0;}
};
inline bool webp_preview(const unsigned char *,size_t,unsigned int,unsigned int,
                         unsigned int,unsigned int,unsigned char *) {return false;}
#endif
template<typename T> struct ComPtr {
    T *ptr=nullptr;
    ComPtr()=default;
    ComPtr(const ComPtr&)=delete;
    ComPtr &operator=(const ComPtr&)=delete;
    ~ComPtr() {if (ptr) ptr->Release();}
    T *Get() const {return ptr;}
    T *operator->() const {return ptr;}
    T **operator&() {return &ptr;}
};
struct Apartment {
    HRESULT state=CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    ~Apartment() {if (SUCCEEDED(state)) CoUninitialize();}
};

inline bool preview(const wchar_t *path, int format, unsigned int sw,unsigned int sh,
                    unsigned int w,unsigned int h, unsigned char *rgba) {
    if (!w || !h || w>sw || h>sh || sw>16384 || sh>16384 ||
        uint64_t(sw)*sh>40000000 || !rgba) return false;
    Apartment thread;
    if (FAILED(thread.state) && thread.state!=RPC_E_CHANGED_MODE) return false;
    ComPtr<IWICImagingFactory> factory;
    if (FAILED(CoCreateInstance(CLSID_WICImagingFactory, nullptr, CLSCTX_INPROC_SERVER,
                                IID_PPV_ARGS(&factory)))) return false;
    ComPtr<IWICBitmapDecoder> decoder;
    const CLSID &type=format==1?CLSID_WICPngDecoder:format==3?CLSID_WICJpegDecoder:CLSID_WICBmpDecoder;
    if (FAILED(CoCreateInstance(type,nullptr,CLSCTX_INPROC_SERVER,IID_PPV_ARGS(&decoder)))) return false;
    ComPtr<IWICStream> stream;
    if (FAILED(factory->CreateStream(&stream)) ||
        FAILED(stream->InitializeFromFilename(path,GENERIC_READ)) ||
        FAILED(decoder->Initialize(stream.Get(),WICDecodeMetadataCacheOnDemand))) return false;
    ComPtr<IWICBitmapFrameDecode> frame;
    UINT iw=0,ih=0;
    if (FAILED(decoder->GetFrame(0,&frame)) || FAILED(frame->GetSize(&iw,&ih)) ||
        iw!=sw || ih!=sh) return false;
    ComPtr<IWICBitmapScaler> scaler;
    if (FAILED(factory->CreateBitmapScaler(&scaler)) ||
        FAILED(scaler->Initialize(frame.Get(),w,h,WICBitmapInterpolationModeFant))) return false;
    ComPtr<IWICFormatConverter> converted;
    if (FAILED(factory->CreateFormatConverter(&converted)) ||
        FAILED(converted->Initialize(scaler.Get(),GUID_WICPixelFormat32bppRGBA,WICBitmapDitherTypeNone,
                                      nullptr,0.,WICBitmapPaletteTypeCustom))) return false;
    return SUCCEEDED(converted->CopyPixels(nullptr,w*4,w*h*4,rgba));
}
}
#endif
