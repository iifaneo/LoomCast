#pragma once
#include "export.hpp"
#include "controls.hpp"

namespace lc::presets {
using output::Bytes;
constexpr const char *scopes[]={"camera_only","camera_and_pose","full"};
constexpr const char *captions[]={"Camera only","Camera + pose","Full setup"};
inline int scope(const Json &value) {
    for (int i=0;i<3;++i) if (value==scopes[i]) return i;
    return -1;
}
inline string trim(const string &value) {
    // Match str.strip() for names, references and IME input.
    static constexpr wchar_t blanks[]=L" \t\n\v\f\r\x1c\x1d\x1e\x1f\x85\xa0\u1680"
        L"\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
        L"\u2028\u2029\u202f\u205f\u3000";
    auto text=wide(value);
    auto first=text.find_first_not_of(blanks);
    return first==wstring::npos?"":utf8(text.substr(first,text.find_last_not_of(blanks)+1-first));
}
inline bool validName(const wstring &name) {
    if (output::safeLabel(name)) return true;
    // The JSON word ranges come from the same Python version as validation.slug.
    // Always reject ASCII punctuation and Win32 device names independent of data.
    if (name.empty() || name.size()>120 || name.front()==' ' || name.back()==' ') return false;
    int count=0;
    bool international=false;
    for (size_t i=0;i<name.size();++i) {
        unsigned value=name[i];
        if (++count>60) return false;
        if (value<128) {
            if (!((value>='A' && value<='Z') || (value>='a' && value<='z') ||
                  (value>='0' && value<='9') || value==' ' || value=='_' || value=='-')) return false;
            continue;
        }
        international=true;
        if (IS_HIGH_SURROGATE(value)) {
            if (++i>=name.size() || !IS_LOW_SURROGATE(name[i])) return false;
            value=0x10000+((value-0xd800)<<10)+name[i]-0xdc00;
        }
        static const auto ranges=readJson(appDirectory()+L"geometry\\word.json").get<vector<std::array<unsigned,2>>>();
        auto found=std::lower_bound(ranges.begin(),ranges.end(),value,
            [](const auto &range,unsigned cp){return range[1]<cp;});
        if (found==ranges.end() || value<found->at(0)) return false;
    }
    if (name.size()==4 && wcschr(L"¹²³",name[3]) &&
        (!_wcsnicmp(name.c_str(),L"COM",3) || !_wcsnicmp(name.c_str(),L"LPT",3))) return false;
    return international;
}

struct Paths {
    wstring base;
    Handle parent;
    explicit Paths(const wstring &workspace,bool create=false) {
        base=workspace+L"\\presets";
        if (create) ensureDirectory(base);
        parent.reset(CreateFileW(base.c_str(),FILE_READ_ATTRIBUTES,FILE_SHARE_READ|FILE_SHARE_WRITE,
            nullptr,OPEN_EXISTING,FILE_FLAG_OPEN_REPARSE_POINT|FILE_FLAG_BACKUP_SEMANTICS,nullptr));
        if (!parent.valid() && !create && GetLastError()==ERROR_FILE_NOT_FOUND) return;
        BY_HANDLE_FILE_INFORMATION info{};
        require(parent.valid() && GetFileInformationByHandle(parent.h,&info) &&
                (info.dwFileAttributes&FILE_ATTRIBUTE_DIRECTORY) && !(info.dwFileAttributes&FILE_ATTRIBUTE_REPARSE_POINT),
                "Preset folder unavailable");
    }
    static bool exists(const wstring &path) {
        auto attr=GetFileAttributesW(path.c_str());
        if (attr==INVALID_FILE_ATTRIBUTES) {
            require(GetLastError()==ERROR_FILE_NOT_FOUND,"Cannot inspect the preset file");
            return false;
        }
        require(!(attr&(FILE_ATTRIBUTE_REPARSE_POINT|FILE_ATTRIBUTE_DIRECTORY)),"Preset file cannot be a link or folder");
        return true;
    }
    wstring path(const string &name,bool png=false) const {
        auto file=wide(name);
        require(validName(file),"Use 1–60 letters, digits, spaces, hyphens or underscores");
        return base+L"\\"+file+(png?L".png":L".json");
    }
    Json get(const string &name) const {
        auto data=readJson(path(name));
        require(data.at("name")==name && data.at("data").is_object() && scope(data.at("scope"))>=0,"Invalid preset");
        identifiers::settings(data.at("data"));
        return data;
    }
    static void replace(const wstring &path,const void *data,size_t size,bool overwrite) {
        auto tmp=path+L"."+wide(randomHex())+L".tmp";
        Handle file;
        output::create(file,tmp);
        try {
            require(size<=maxMetadata,"Preset file too large");
            file.write(data,DWORD(size));
            file.reset();
            // Readers that do not share FILE_SHARE_DELETE can briefly block
            // atomic replacement. Never turn a create into an overwrite.
            for (int retry=0;;++retry) {
                if (MoveFileExW(tmp.c_str(),path.c_str(),overwrite?MOVEFILE_REPLACE_EXISTING:0)) break;
                DWORD err=GetLastError();
                require(overwrite && retry<4 && (err==ERROR_SHARING_VIOLATION || err==ERROR_ACCESS_DENIED),
                        "File already exists or is in use");
                Sleep(2u<<retry);
            }
        } catch (...) {
            file.reset();DeleteFileW(tmp.c_str());throw;
        }
    }
    static Bytes bytes(const wstring &file) {
        Handle input;
        input.open(file);
        LARGE_INTEGER size;
        require(GetFileSizeEx(input.h,&size) && size.QuadPart<=maxMetadata,"Thumbnail too large");
        Bytes raw(size.LowPart);
        input.read(raw.data(),size.LowPart);
        return raw;
    }
    static void persist(const wstring &file,const Json &obj,bool overwrite) {
        auto data=obj.dump(2);
        replace(file,data.data(),data.size(),overwrite);
    }
    void pin(const string &name,bool pinned) const {
        auto obj=get(name);
        obj["updated_at"]=timestamp();
        obj["pinned"]=pinned;
        persist(path(name),obj,true);
    }
    void rename(const string &name,const string &target) const {
        auto obj=get(name);
        const auto oldFile=path(name),file=path(target),oldImage=path(name,true),image=path(target,true);
        require(!exists(file) && !exists(image),"Name already in use");
        obj["name"]=target;
        obj["updated_at"]=timestamp();
        bool move=obj.value("thumbnail",Json(nullptr)).is_string() && exists(oldImage);
        if (move) {
            obj["thumbnail"]=target+".png";
            require(CopyFileW(oldImage.c_str(),image.c_str(),TRUE)!=FALSE,"Cannot copy thumbnail");
        }
        try {persist(file,obj,false);}
        catch (...) {if (move) DeleteFileW(image.c_str());throw;}
        if (!DeleteFileW(oldFile.c_str())) {
            DeleteFileW(file.c_str());
            if (move) DeleteFileW(image.c_str());
            throw std::runtime_error("Original preset in use");
        }
        if (move) DeleteFileW(oldImage.c_str());
    }
    void erase(const string &name) const {
        auto file=path(name),image=path(name,true);
        bool hasImage=exists(image);
        require(exists(file) && DeleteFileW(file.c_str()),"Cannot delete preset");
        if (hasImage) require(DeleteFileW(image.c_str())!=FALSE,"Preset deleted. Thumbnail cleanup failed");
    }
    static Json extract(const Json &state,int which) {
        const auto &scene=state.at("scene");
        Json out={{"lock_subject_size",state.at("lock_subject_size")}};
        if (which<2) out["camera"]=scene.at("camera");
        if (which==1) out["model"]=scene.at("model");
        if (which>0) out["scene"]=scene;
        if (which==2) {
            out["dna"]=state.at("dna");out["size"]=state.at("size");
            out.update(output::display(state));
        }
        return out;
    }
    static Bytes thumbnail(Stage &stage) {
        auto &size=stage.state.at("size");
        double w=size.at(0),h=size.at(1),ratio=std::min({240./w,240./h,1.});
        output::Report report(stage,std::max(64,integer(w*ratio)),std::max(64,integer(h*ratio)));
        output::PrintGuides guides(report);
        guides.interactive=true;
        auto page=guides.build(false);
        auto filters=output::display(stage.state);
        filters["stroke_scale"]=std::max(1.,filters.at("stroke_scale").get<double>());
        filters["occlusion_mode"]="full";
        output::ClipboardImage image;
        output::rasterize(page,filters,1,false,L"",false,false,&image);
        return std::move(image.png);
    }
    Json save(Stage &stage,const string &name,int which,const Json &description,bool overwrite,
              const Json &pinned=nullptr,bool createIfMissing=false) const {
        require(which>=0 && which<3,"Invalid preset type");
        const auto file=path(name),image=path(name,true);
        bool found=exists(file),hasImage=exists(image);
        if (overwrite) require(found || (createIfMissing && !hasImage),"Preset no longer exists");
        else require(!found && !hasImage,"Preset name already exists. Choose another");
        auto now=timestamp();
        Json obj={{"version",1},{"scope",scopes[which]},{"name",name},{"created_at",now},{"updated_at",now},
                  {"pinned",false},{"description",""},{"data",extract(stage.state,which)},{"thumbnail",name+".png"}};
        if (found) {
            auto prev=get(name);
            for (auto k:{"created_at","pinned","description"}) if (prev.contains(k)) obj[k]=prev.at(k);
        }
        if (!description.is_null()) obj["description"]=description;
        if (!pinned.is_null()) obj["pinned"]=pinned;
        Json response=obj;
        response.erase("data");
        response.erase("version");
        response.erase("thumbnail");
        auto &data=obj.at("data");
        auto &cam=stage.camera();
        auto summary=Json::object();
        for (auto k:{"dna","model"}) summary[k]=data.value(k,Json(nullptr));
        if (data.contains("scene")) summary["model"]=data.at("scene").at("model");
        for (auto k:{"lens","yaw","pitch","fov"}) summary[k]=cam.value(k,Json(nullptr));
        response["summary"]=std::move(summary);
        response["path"]=utf8(file);
        response["thumbnail_path"]=utf8(image);
        auto png=thumbnail(stage);
        auto old=hasImage?bytes(image):Bytes{};
        replace(image,png.data(),png.size(),hasImage);
        try {persist(file,obj,found);}
        catch (...) {
            if (hasImage) replace(image,old.data(),old.size(),true);
            else DeleteFileW(image.c_str());
            throw;
        }
        return response;
    }
};

// Accept only normalized templates, including presets produced by previous
// releases. Leave hand-authored rigs and unusual camera laws to StageManager.
inline bool validCamera(const Json &cam,const Json &spec,bool lock) {
    if (!cam.contains("lens") || !cam.at("lens").is_string() ||
        !spec.at("lenses").contains(cam.at("lens").get<string>())) return false;
    bool ortho=Controls::ortho(cam);
    if (cam.size()!=size_t(ortho?6:lock?7:8) || !Controls::numeric(cam.at("extent"),.00001,1.e6)) return false;
    for (auto key:{"yaw","pitch","roll"}) if (!Controls::numeric(cam.at(key))) return false;
    triple(cam.at("target"));
    if (!ortho && (!Controls::numeric(cam.at("fov"),.001,cam.at("lens")=="fisheye"?180.:179.999) ||
                   (!lock && !Controls::numeric(cam.at("distance"),.00001,1.e6)))) return false;
    return true;
}
inline bool validRig(const Json &scene,Model &model) {
    auto &pose=scene.at("pose");
    for (auto joint:{"Head","Neck","Jaw"}) if (pose.contains(joint)) {
        auto &node=pose.at(joint);
        if (!node.is_object()) return false;
        if (node.contains("rotation")) {
            auto v=triple(node.at("rotation"));
            if (!strcmp(joint,"Jaw") && (node.size()!=1 || v.x<0 || v.x>45 || v.y || v.z)) return false;
        }
    }
    if (scene.contains("expression")) {
        auto &e=scene.at("expression");
        if (!e.is_object() || model.motion.empty()) return false;
        for (auto &[key,value]:e.items())
            if ((key!="LeftEyeOpenness" && key!="RightEyeOpenness") || !Controls::numeric(value,0.,1.)) return false;
    }
    if (scene.contains("gaze")) {
        auto &g=scene.at("gaze");
        if (!g.is_object() || model.motion.empty() || g.size()>1) return false;
        if (!g.empty()) {
            V target=triple(g.at("target"));
            if (!model.jaw.blocks.empty()) target=model.jaw.pose.orientation(pose).local(target);
            for (auto &eye:model.motion) if (!eye.validTarget(target)) return false;
        }
    }
    if (scene.contains("detail_marks")) {
        auto &d=scene.at("detail_marks");
        if (!d.is_array()) return false;
        for (auto &name:d) if (std::count(d.begin(),d.end(),name)!=1) return false;
    }
    return true;
}
// Prepare a candidate without touching the live stage. The caller must bind
// either an installed template or the current workspace copy before commit.
inline bool prepare(Json &out,const wstring &root,Controls &controls,const Json &record) {
    auto &data=record.at("data");
    int which=scope(record.at("scope"));
    if (which<0) return false;
    if (controls.spec.is_null()) controls.spec=readJson(root+L"geometry\\controls.json");
    if (data.contains("lock_subject_size")) out["lock_subject_size"]=data.at("lock_subject_size");
    if (!which) out["scene"]["camera"]=data.at("camera");
    else out["scene"]=data.at("scene");
    if (which==2) {
        if (data.contains("dna")) out["dna"]=data.at("dna");
        if (data.contains("size")) {
            if (!Controls::validSize(data.at("size"))) return false;
            out["size"]=data.at("size");
        }
        Json display=Json::object();
        for (auto key:{"view_profile","pen_visibility","layer_visibility","layer_opacity","stroke_scale","occlusion_mode"})
            if (data.contains(key)) display[key]=data.at(key);
        // Read pre-0.4.4 full presets without mutating their on-disk data.
        for (auto key:{"layer_visibility","layer_opacity","pen_visibility"})
            if (display.contains(key) && display.at(key).is_object()) display.at(key).erase("Markers");
        if (display.contains("pen_visibility") && display.at("pen_visibility").is_object()) {
            display.at("pen_visibility").erase("EyeCorners");
            display.at("pen_visibility").erase("DetailMarkers");
        }
        if (!controls.display(display,out)) return false;
    }
    return validCamera(out.at("scene").at("camera"),controls.spec,out.at("lock_subject_size"));
}
} // namespace lc::presets
