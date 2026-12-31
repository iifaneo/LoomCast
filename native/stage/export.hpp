#pragma once
#include "project_print.hpp"

namespace lc::output {
inline double decimal2(double x) {
    char buf[40];double v;
    auto w=std::to_chars(buf,buf+40,x,std::chars_format::fixed,2);
    require(w.ec==std::errc() && std::from_chars(buf,w.ptr,v).ec==std::errc(),"Invalid landmark");
    return v;
}
inline Json landmarks(Stage &stage) {
    Report report(stage);
    report.build();
    auto state=stage.snapshot();
    auto &landmarks=state["landmarks"]=Json::object();
    auto &pins=report.report.at("anchors");
    for (auto &[key,pin]:pins.items()) if (pin.at("in_frame").get<bool>()) {
        auto pt=pair(pin.at("screen"));
        landmarks[key]={{"screen",{decimal2(pt.x),decimal2(pt.y)}},{"depth",decimal4(pin.at("depth"))},
                        {"form",pin.at("form")},{"detail",pin.value("detail",Json(nullptr))}};
    }
    state["landmark_count"]=landmarks.size();
    return {{"ok",true},{"result",std::move(state)}};
}
inline bool safeLabel(const wstring &name) {
    if (name.empty() || name.size()>60 || name.front()==' ' || name.back()==' ') return false;
    wstring upper=name;
    for (auto &c:upper) {
        if (c>='a' && c<='z') c-=32;
        if (!((c>='0' && c<='9') || (c>='A' && c<='Z') || (c>=0x4e00 && c<=0x9fff)
                || c=='_' || c=='-' || c==' ')) return false;
    }
    if (upper==L"CON" || upper==L"NUL" || upper==L"PRN" || upper==L"AUX") return false;
    return !(upper.size()==4 && (upper.rfind(L"COM",0)==0 || upper.rfind(L"LPT",0)==0)
             && upper[3]>='0' && upper[3]<='9');
}
struct Destination {
    Checksums sums;
    Handle parent;
    wstring stage,target;
    bool committed=false;
    Destination(const wstring &root,const wstring &name,bool drag=false) {
        require(safeLabel(name),"Invalid export name");
        auto dir=root+(drag?L"\\.drag_cache":L"\\projections");
        ensureDirectory(dir);
        parent.reset(CreateFileW(dir.c_str(),FILE_READ_ATTRIBUTES,FILE_SHARE_READ|FILE_SHARE_WRITE,
                                 nullptr,OPEN_EXISTING,FILE_FLAG_OPEN_REPARSE_POINT|FILE_FLAG_BACKUP_SEMANTICS,nullptr));
        BY_HANDLE_FILE_INFORMATION info{};
        require(parent.valid() && GetFileInformationByHandle(parent.h,&info) &&
                (info.dwFileAttributes&FILE_ATTRIBUTE_DIRECTORY) && !(info.dwFileAttributes&FILE_ATTRIBUTE_REPARSE_POINT),
                "Export folder must be inside the workspace");
        target=dir+L"\\"+name;
        require(GetFileAttributesW(target.c_str())==INVALID_FILE_ATTRIBUTES && GetLastError()==ERROR_FILE_NOT_FOUND,
                "Folder already exists. Choose a new name");
        stage=dir+L"\\.staging_"+wide(randomHex());
        require(CreateDirectoryW(stage.c_str(),nullptr)!=FALSE,"Cannot create the export folder");
    }
    void commit() {
        require(MoveFileExW(stage.c_str(),target.c_str(),0)!=FALSE,"Cannot save projection. Check for a name conflict");
        committed=true;
    }
    static bool directory(const wstring &path) {
        auto a=GetFileAttributesW(path.c_str());
        return a!=INVALID_FILE_ATTRIBUTES && (a&FILE_ATTRIBUTE_DIRECTORY) && !(a&FILE_ATTRIBUTE_REPARSE_POINT);
    }
    ~Destination() {
        // The only cleanup targets are the files created for this transaction.
        if (committed || !directory(stage)) return;
        auto split=stage+L"\\layers";
        if (directory(split)) {
            for (int i=0;i<4;++i) DeleteFileW((split+L"\\"+wide(splitName(i))).c_str());
            RemoveDirectoryW(split.c_str());
        }
        for (auto name:{L"positions.json",L"scene.json",L"guides_ir.json",L"guides.svg",L"guides.psd",L"guides.png"})
            DeleteFileW((stage+L"\\"+name).c_str());
        RemoveDirectoryW(stage.c_str());
    }
    Json artifact(const wstring &file,const string &known="") {
        return {{"path",utf8(target+L"\\"+file)},{"sha256",known.empty()?sums.at(stage+L"\\"+file).finish():known}};
    }
};
struct Options {
    bool ir=false,layered=false,split=false,psd=false,png=false;
    bool transparent=true,copy=false;
    int scale=1;
    wstring name;
    bool parse(const Json &data) {
        if (!data.is_object()) return false;
        name=wide(data.value("out_name",string("stage_export")));
        if (!safeLabel(name)) return false;
        if (data.contains("scale") && (!data.at("scale").is_number_integer() ||
            data.at("scale")<1 || data.at("scale")>4)) return false;
        scale=data.value("scale",1);
        copy=data.value("copy_to_clipboard",false);
        transparent=data.value("transparent",true);
        if (!data.contains("formats")) {layered=split=psd=png=true;return true;}
        auto &formats=data.at("formats");
        if (!formats.is_array() || formats.empty()) return false;
        for (auto &format:formats) {
            if (format=="ir") ir=true;
            else if (format=="svg_layered") layered=true;
            else if (format=="svg_split") split=true;
            else if (format=="psd") psd=true;
            else if (format=="png") png=true;
            else return false;
        }
        return true;
    }
    void draw(const Page &page,const Json &filters,const wstring &directory,ClipboardImage *image=nullptr,Checksums *sums=nullptr) const {
        if (layered || split) svg(page,filters,directory,transparent,layered,split,sums);
        if (png || psd || image) rasterize(page,filters,scale,transparent,directory,psd,png,image,sums);
    }
};

inline Json display(const Json &state) {
    Json filters;
    for (auto key:{"view_profile","layer_visibility","pen_visibility","layer_opacity","stroke_scale","occlusion_mode"})
        filters[key]=state.at(key);
    return filters;
}

// Freeze the source revision and finish all geometry access on the UI thread.
// Only value-owned strokes, display filters and this export's private directory
// cross the thread boundary. A concurrent edit cannot change an in-flight file.
struct PrintJob {
    Options options;
    Page page;
    Json filters,result;
    string hash;
    std::unique_ptr<Destination> directory;

    explicit PrintJob(const Options &settings):options(settings) {}
    bool prepare(Stage &stage,const wstring &root) {
        const auto &state=stage.state;
        const auto &scene=state.at("scene");
        filters=display(state);
        Report projection(stage);
        PrintGuides guides(projection);
        page=guides.build();
        const auto &expected=stage.model.fingerprints.at(page.mode);
        if (guides.needsReference && (expected.empty() || printHash(page)!=expected)) return false;
        directory=std::make_unique<Destination>(root,options.name);
        auto &dest=*directory;
        hash=printHash(page,options.ir?dest.stage+L"\\guides_ir.json":L"");
        auto &pins=projection.report.at("anchors");
        size_t inFrame=0;
        for (auto &a:pins) inFrame+=a.at("in_frame").get<bool>();
        Json counts={{"strokes",page.lines.size()},{"anchors",pins.size()},{"in_frame_anchors",inFrame}};
        std::array<int,layerCount> byLayer{};
        for (auto &stroke:page.lines) ++byLayer[stroke.layer];
        for (int i=0;i<layerCount;++i) if (byLayer[i]) counts["by_layer"][layerNames[i]]=byLayer[i];
        result={{"name",utf8(options.name)},{"out_dir",utf8(dest.target)},{"dna",state.at("dna")},
            {"size",state.at("size")},{"projection_hash",hash},{"occlusion_mode",state.at("occlusion_mode")},
            {"view_profile",state.at("view_profile")},{"counts",std::move(counts)},
            {"face_summary",projection.summary()},{"revision",state.at("revision")}};
        textFile(dest.stage+L"\\scene.json",scene.dump(2));
        {
            Json payload={{"dna",state.at("dna")},{"dna_source",stage.model.workspaceDna()?"workspace":"builtin"},
                {"dna_fingerprint",projection.data.at("fingerprint")},{"scene",scene},{"size",state.at("size")},
                {"camera",projection.camera()},{"lens_override",nullptr},{"projection_hash",hash},{"display_filters",filters}};
            payload["dna_snapshot"]=std::move(projection.data.at("dna"));
            payload["projection"]=std::move(projection.report);
            projection.data=nullptr;
            textFile(dest.stage+L"\\positions.json",payload.dump(2),&dest.sums);
        }
        return true;
    }
    Json finish(ClipboardImage *image) {
        auto &dest=*directory;
        options.draw(page,filters,dest.stage,image,&dest.sums);
        auto &artifacts=result["artifacts"];
        artifacts["positions"]=dest.artifact(L"positions.json");
        if (options.ir) artifacts["ir"]=dest.artifact(L"guides_ir.json",hash);
        if (options.layered) artifacts["svg_layered"]=dest.artifact(L"guides.svg");
        if (options.split) {
            auto &layers=artifacts["svg_split"];
            layers["dir"]=utf8(dest.target+L"\\layers");
            for (int i=0;i<layerCount;++i) layers["files"].push_back(dest.artifact(L"layers\\"+wide(splitName(i))));
        }
        if (options.psd) artifacts["psd"]=dest.artifact(L"guides.psd");
        if (options.png) artifacts["png"]=dest.artifact(L"guides.png");
        Json answer;
        answer["ok"]=true;
        answer["result"]=std::move(result);
        dest.commit();
        return answer;
    }
};

inline Json publish(Stage &stage,const wstring &root,const Options &options,ClipboardImage *image=nullptr) {
    PrintJob job(options);
    return job.prepare(stage,root)?job.finish(image):Json(nullptr);
}
} // namespace lc::output
