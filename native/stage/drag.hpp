#pragma once
#include "quick.hpp"
#include "clipboard.hpp"
#include <ole2.h>
#include <shlobj_core.h>

namespace lc::drag {
inline vector<wstring> prepare(Stage &stage,const wstring &root,int format) {
    output::Report projection(stage);
    output::PrintGuides guides(projection);
    auto page=guides.build(false);
    // No fingerprint is exposed by a file drag. Signed zero is normalized by
    // the SVG coordinate formatter and has no effect on rasterized pixels.
    const auto &expected=stage.model.fingerprints.at(page.mode);
    if (projection.cam.ortho && guides.needsReference && (expected.empty() ||
            output::printHash(page)!=expected)) return {};
    output::Options options;
    options.layered=format==0;options.split=format==1;options.psd=format==2;options.png=format==3;
    output::Destination dest(root,outputStamp(L"",true),true);
    options.draw(page,output::display(stage.state),dest.stage);
    vector<wstring> paths;
    if (options.split) {
        for (int i=0;i<layerCount;++i) paths.push_back(dest.target+L"\\layers\\"+wide(output::splitName(i)));
    } else paths.push_back(dest.target+(options.psd?L"\\guides.psd":options.png?L"\\guides.png":L"\\guides.svg"));
    dest.commit();
    return paths;
}

// Only local file copies are offered. No virtual files, shell extensions or
// deferred rendering of files from mutable scene state.
inline FORMATETC filesFormat() {return {CF_HDROP,nullptr,DVASPECT_CONTENT,-1,TYMED_HGLOBAL};}
class FilesEnum final : public IEnumFORMATETC {
    LONG refs=1;
    bool consumed=false;
public:
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID id,void **p) override {
        if (!p) return E_POINTER;
        *p=nullptr;
        if (id!=__uuidof(IUnknown) && id!=__uuidof(IEnumFORMATETC)) return E_NOINTERFACE;
        *p=static_cast<IEnumFORMATETC*>(this);AddRef();return S_OK;
    }
    ULONG STDMETHODCALLTYPE AddRef() override {return InterlockedIncrement(&refs);}
    ULONG STDMETHODCALLTYPE Release() override {
        LONG left=InterlockedDecrement(&refs);
        if (!left) delete this;
        return left;
    }
    HRESULT STDMETHODCALLTYPE Next(ULONG n,FORMATETC *out,ULONG *read) override {
        if (!out || (!read && n!=1)) return E_POINTER;
        if (read) *read=0;
        if (!n) return S_OK;
        if (consumed) return S_FALSE;
        *out=filesFormat();
        if (read) *read=1;
        consumed=true;
        return n==1?S_OK:S_FALSE;
    }
    HRESULT STDMETHODCALLTYPE Skip(ULONG n) override {
        if (!n) return S_OK;
        bool skip=!consumed;
        consumed=true;
        return skip && n==1 ? S_OK:S_FALSE;
    }
    HRESULT STDMETHODCALLTYPE Reset() override {consumed=false;return S_OK;}
    HRESULT STDMETHODCALLTYPE Clone(IEnumFORMATETC **result) override {
        if (!result) return E_POINTER;
        auto item=new(std::nothrow) FilesEnum;
        *result=item;
        if (!item) return E_OUTOFMEMORY;
        item->consumed=consumed;
        return S_OK;
    }
};
class Files final : public IDataObject, public IDropSource {
    LONG refs=1;
    output::Bytes bytes;
public:
    explicit Files(const vector<wstring> &paths) {
        size_t size=sizeof(DROPFILES)+sizeof(wchar_t);
        for (auto &file:paths) size+=(file.size()+1)*sizeof(wchar_t);
        bytes.resize(size);
        DROPFILES header{};
        header.pFiles=sizeof(DROPFILES);
        header.fWide=TRUE;
        memcpy(bytes.data(),&header,sizeof header);
        auto p=bytes.data()+sizeof header;
        for (auto &file:paths) {
            size_t n=(file.size()+1)*sizeof(wchar_t);
            memcpy(p,file.c_str(),n);
            p+=n;
        }
    }
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID id,void **p) override {
        if (!p) return E_POINTER;
        *p=nullptr;
        if (id==__uuidof(IUnknown) || id==__uuidof(IDataObject)) *p=static_cast<IDataObject*>(this);
        else if (id==__uuidof(IDropSource)) *p=static_cast<IDropSource*>(this);
        else return E_NOINTERFACE;
        AddRef();return S_OK;
    }
    ULONG STDMETHODCALLTYPE AddRef() override {return InterlockedIncrement(&refs);}
    ULONG STDMETHODCALLTYPE Release() override {
        LONG left=InterlockedDecrement(&refs);
        if (!left) delete this;
        return left;
    }
    HRESULT STDMETHODCALLTYPE QueryContinueDrag(BOOL cancel,DWORD keys) override {
        if (cancel || (keys&MK_RBUTTON)) return DRAGDROP_S_CANCEL;
        return keys&MK_LBUTTON ? S_OK:DRAGDROP_S_DROP;
    }
    HRESULT STDMETHODCALLTYPE GiveFeedback(DWORD) override {return DRAGDROP_S_USEDEFAULTCURSORS;}
    HRESULT STDMETHODCALLTYPE QueryGetData(FORMATETC *fmt) override {
        if (!fmt) return E_POINTER;
        if (fmt->cfFormat!=CF_HDROP) return DV_E_FORMATETC;
        if (!(fmt->tymed&TYMED_HGLOBAL)) return DV_E_TYMED;
        if (fmt->dwAspect!=DVASPECT_CONTENT) return DV_E_DVASPECT;
        if (fmt->lindex!=-1) return DV_E_LINDEX;
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE GetData(FORMATETC *fmt,STGMEDIUM *out) override {
        if (!out) return E_POINTER;
        *out={};
        auto result=QueryGetData(fmt);
        if (FAILED(result)) return result;
        output::GlobalBlock block(bytes.size());
        if (!block.data || !block.assign(bytes)) return E_OUTOFMEMORY;
        out->tymed=TYMED_HGLOBAL;
        out->hGlobal=block.data;
        block.data=nullptr;
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE EnumFormatEtc(DWORD direction,IEnumFORMATETC **out) override {
        if (!out) return E_POINTER;
        *out=nullptr;
        if (direction!=DATADIR_GET) return E_NOTIMPL;
        *out=new(std::nothrow) FilesEnum;
        return *out?S_OK:E_OUTOFMEMORY;
    }
    HRESULT STDMETHODCALLTYPE GetCanonicalFormatEtc(FORMATETC *,FORMATETC *out) override {
        if (out) out->ptd=nullptr;
        return E_NOTIMPL;
    }
    HRESULT STDMETHODCALLTYPE GetDataHere(FORMATETC *,STGMEDIUM *) override {return E_NOTIMPL;}
    HRESULT STDMETHODCALLTYPE SetData(FORMATETC *,STGMEDIUM *,BOOL) override {return E_NOTIMPL;}
    HRESULT STDMETHODCALLTYPE DAdvise(FORMATETC *,DWORD,IAdviseSink *,DWORD *) override {return OLE_E_ADVISENOTSUPPORTED;}
    HRESULT STDMETHODCALLTYPE DUnadvise(DWORD) override {return OLE_E_ADVISENOTSUPPORTED;}
    HRESULT STDMETHODCALLTYPE EnumDAdvise(IEnumSTATDATA **) override {return OLE_E_ADVISENOTSUPPORTED;}

    bool verify() {
        IEnumFORMATETC *enumerator=nullptr;
        if (FAILED(EnumFormatEtc(DATADIR_GET,&enumerator))) return false;
        FORMATETC fmt{};
        bool ok=enumerator->Next(1,&fmt,nullptr)==S_OK && enumerator->Skip(1)==S_FALSE;
        enumerator->Release();
        STGMEDIUM data{};
        if (!ok || FAILED(GetData(&fmt,&data))) return false;
        auto p=GlobalLock(data.hGlobal);
        ok=p && GlobalSize(data.hGlobal)>=bytes.size() && !memcmp(p,bytes.data(),bytes.size());
        if (p) GlobalUnlock(data.hGlobal);
        GlobalFree(data.hGlobal);
        return ok && QueryContinueDrag(FALSE,MK_LBUTTON)==S_OK && QueryContinueDrag(FALSE,0)==DRAGDROP_S_DROP
                  && QueryContinueDrag(TRUE,MK_LBUTTON)==DRAGDROP_S_CANCEL;
    }
};

// Load OLE on the first actual drag only, after the last file has been closed.
inline bool start(const vector<wstring> &paths,bool inspect) {
    auto data=new Files(paths);
    if (inspect) {
        bool ok=data->verify();
        data->Release();
        return ok;
    }
    HMODULE ole=LoadLibraryExW(L"ole32.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!ole) {data->Release();return false;}
    auto init=reinterpret_cast<decltype(&OleInitialize)>(GetProcAddress(ole,"OleInitialize"));
    auto end=reinterpret_cast<decltype(&OleUninitialize)>(GetProcAddress(ole,"OleUninitialize"));
    auto run=reinterpret_cast<decltype(&DoDragDrop)>(GetProcAddress(ole,"DoDragDrop"));
    HRESULT rc=E_FAIL;
    if (init && end && run && SUCCEEDED(init(nullptr))) {
        DWORD effect=DROPEFFECT_NONE;
        rc=run(data,data,DROPEFFECT_COPY,&effect);
        end();
    }
    data->Release();
    FreeLibrary(ole);
    return SUCCEEDED(rc);
}
} // namespace lc::drag
