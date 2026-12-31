#pragma once
#include "trial.hpp"

namespace lc::calibration {
inline wstring chooseMeasurements(HWND owner,bool save) {
    wstring path(32768,L'\0');
    if (save) wcscpy_s(path.data(),path.size(),L"measurements.json");
    OPENFILENAMEW dlg{sizeof dlg};
    dlg.hwndOwner=owner;
    constexpr char pattern[]="Measurements (*.json)\0*.json\0";
    const auto filter=wide(language::tr(string(pattern,sizeof(pattern)-1)));
    dlg.lpstrFilter=filter.c_str();
    dlg.lpstrDefExt=L"json";
    const auto title=language::translated(save?L"Export measurements":L"Import measurements");
    dlg.lpstrTitle=title.c_str();
    dlg.lpstrFile=path.data();
    dlg.nMaxFile=DWORD(path.size());
    dlg.Flags=OFN_PATHMUSTEXIST|OFN_NOCHANGEDIR|OFN_EXPLORER|(save?OFN_OVERWRITEPROMPT:OFN_FILEMUSTEXIST);
    if (!(save?GetSaveFileNameW(&dlg):GetOpenFileNameW(&dlg))) return {};
    path.resize(wcslen(path.c_str()));
    return path;
}

inline void exportMeasurements(Stage &stage,Calibration &cal,const wstring &path,bool overwrite) {
    cal.sync(stage);
    auto adjust=readAdjust(cal.draft);
    // Keep the display and parameter order, but use exactly the same fields
    // as the fit signature. Neither the trial result nor UI state is saved.
    Ordered packet={{"views",viewPayload(cal.views())},{"adjust",std::move(adjust)}};
    auto raw=packet.dump(2);
    require(raw.size()<=maxMetadata,"File is too large. Use the full editor to export");
    presets::Paths::replace(path,raw.data(),raw.size(),overwrite);
}

// Work only on the validated temporary draft. A dismissed menu cancels the
// entire import, including any earlier choices in other views.
template<typename Ask>
bool resolveLegacyCorners(Ordered &views,Ask ask) {
    int index=0;
    for (auto &view:views) {
        ++index;
        for (auto group:groups) {
            auto &pins=view.at(group);
            if (!pins.contains("MouthCorner")) continue;
            string old=language::name(group)+" "+pins.at("MouthCorner").dump();
            string prefix=language::tr("View ")+std::to_string(index)+" · "+language::tr("Legacy MouthCorner")+" "+old;
            int choice=ask({prefix+language::tr(" → LeftMouthCorner (front, paper left)"),
                            prefix+language::tr(" → RightMouthCorner (front, paper right)"),"Cancel import"});
            if (choice!=0 && choice!=1) return false;
            string side=choice==0?"LeftMouthCorner":"RightMouthCorner";
            for (auto g:groups) if (view.at(g).contains(side)) {
                auto &other=view.at(g);
                int keep=ask({prefix+language::tr(" → Keep as ")+language::tr(side),
                              language::tr("Keep existing ")+language::tr(side)+" · "+language::name(g)+" "+other.at(side).dump(),"Cancel import"});
                if (keep==0) other.erase(side);
                else if (keep==1) pins.erase("MouthCorner");
                else return false;
                break;
            }
            if (pins.contains("MouthCorner")) {
                Ordered renamed=Ordered::object();
                for (auto &[key,xy]:pins.items()) renamed[key=="MouthCorner"?side:key]=xy;
                pins=std::move(renamed);
            }
        }
    }
    return true;
}

template<typename Ask>
bool importMeasurements(Stage &stage,Calibration &cal,const Options &opt,const wstring &path,Ask ask) {
    Handle input;
    input.open(path);
    LARGE_INTEGER size{};
    if (!GetFileSizeEx(input.h,&size) || size.QuadPart>maxMetadata) return false;
    string bytes(size.LowPart,'\0');
    input.read(bytes.data(),size.LowPart);
    auto data=parseOrdered(bytes);
    require(data.is_object() && data.contains("views") && data.at("views").is_array() &&
            !data.at("views").empty(),"Measurements require a nonempty views array");
    identifiers::settings(data);
    const auto &rows=data.at("views");
    // The editor also supports relative image paths, non-orbit cameras,
    // per-view custom rigs, very large files and legacy scene descriptions.
    if (rows.size()>16 || stage.model.workspaceDna()) return false;
    Ordered next=cal.draft;
    next["views"]=Ordered::array();
    next["index"]=0;
    if (data.contains("adjust")) {
        const auto &adjust=data.at("adjust");
        require(adjust.is_object(),"adjust must be a JSON object");
        next["adjust"]=adjust.dump();
        size_t selected=0;
        for (auto &item:cal.catalog.at("adjust")) {
            if (parseOrdered(item.at(1))==adjust) break;
            ++selected;
        }
        next["preset"]=selected;
    }
    const auto controls=readJson(opt.root+L"geometry\\controls.json");
    const bool locked=stage.state.at("lock_subject_size");
    Stage first;
    for (auto &row:rows) {
        if (!row.is_object() || !row.contains("scene") ||
                (row.contains("image") && !row.at("image").is_null()) ||
                (row.contains("crown") && !row.at("crown").is_null())) return false;
        Ordered view=Calibration::newView(stage,int(next.at("views").size())+1);
        view["scene"]=row.at("scene");
        view["size"]=row.value("size",Ordered::array({960,1200}));
        Json state=stage.state;
        state["size"]=view.at("size");
        state["scene"]=view.at("scene");
        const auto &scene=state.at("scene");
        if (!Controls::validSize(state.at("size")) || scene.at("model")!="portrait") return false;
        auto &cam=state.at("scene").at("camera");
        if (!cam.contains("lens") || !cam.at("lens").is_string()) return false;
        // Public measurements may omit orbit defaults. Expand them before
        // validation so switching views and building a report use the same lens.
        const auto lens=cam.at("lens").get<string>();
        if (!controls.at("lens_angles").contains(lens)) return false;
        const auto &angles=controls.at("lens_angles").at(lens);
        if (!cam.contains("yaw")) cam["yaw"]=angles.at(0);
        if (!cam.contains("pitch")) cam["pitch"]=angles.at(1);
        if (!cam.contains("roll")) cam["roll"]=0.;
        if (!Controls::ortho(cam) && !cam.contains("fov")) cam["fov"]=controls.at("lenses").at(lens);
        view.at("scene")["camera"]=cam;
        if (!Controls::ortho(cam)) {
            if (locked) cam.erase("distance");
            else if (!cam.contains("distance")) cam["distance"]=Controls::distance(cam);
        }
        if (!presets::validCamera(cam,controls,locked)) return false;
        Stage checked;
        if (!checked.catalogFor(opt.root,state) || !presets::validRig(scene,checked.model)) return false;
        checked.state=std::move(state);
        checked.anchor=stage.anchor;
        checked.changed();
        checked.project();
        std::set<string> seen;
        for (auto group:groups) if (row.contains(group)) {
            const auto &pins=row.at(group);
            if (!pins.is_object() || pins.size()>256) return false;
            for (auto &[name,xy]:pins.items()) {
                if (presets::trim(name).empty() || name.size()>256 || !seen.insert(name).second ||
                        !xy.is_array() || xy.size()!=(std::strcmp(group,"observed")==0?3:2)) return false;
                for (auto &n:xy) if (!Controls::numeric(n,-1.e6,1.e6)) return false;
                if (xy.size()==3 && xy.at(2).get<double>()<=0) return false;
            }
            view[group]=pins;
        }
        if (row.contains("fit_gaze")) {
            const auto &flag=row.at("fit_gaze");
            if (!flag.is_boolean() && !flag.is_object()) return false;
            view["fit_gaze"]=flag;
        }
        if (next.at("views").empty()) first=std::move(checked);
        next.at("views").push_back(std::move(view));
    }
    // Commit after every view, including the last camera, has validated.
    next["summary"]="Imported "+std::to_string(rows.size())+" view(s)";
    if (next.dump().size()>maxMetadata/2) return false;
    if (!resolveLegacyCorners(next.at("views"),ask))
        throw std::runtime_error("Import canceled. Draft unchanged");
    stage=std::move(first);
    cal.draft=std::move(next);
    cal.invalidate();
    cal.image=Reference{};
    cal.picking=false;
    cal.ui.scroll=0;
    return true;
}
} // namespace lc::calibration
