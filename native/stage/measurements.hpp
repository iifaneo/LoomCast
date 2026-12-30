#pragma once
#include "trial.hpp"

namespace lc::calibration {
inline wstring chooseMeasurements(HWND owner,bool save) {
    wstring path(32768,L'\0');
    if (save) wcscpy_s(path.data(),path.size(),L"measurements.json");
    OPENFILENAMEW dlg{sizeof dlg};
    dlg.hwndOwner=owner;
    dlg.lpstrFilter=L"量取 JSON (*.json)\0*.json\0";
    dlg.lpstrDefExt=L"json";
    dlg.lpstrTitle=save?L"导出量取 JSON":L"导入量取 JSON";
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
    require(raw.size()<=maxMetadata,"文件过大，请用完整编辑器导出");
    presets::Paths::replace(path,raw.data(),raw.size(),overwrite);
}

inline bool importMeasurements(Stage &stage,Calibration &cal,const Options &opt,const wstring &path) {
    Handle input;
    input.open(path);
    LARGE_INTEGER size{};
    if (!GetFileSizeEx(input.h,&size) || size.QuadPart>maxMetadata) return false;
    string bytes(size.LowPart,'\0');
    input.read(bytes.data(),size.LowPart);
    auto data=parseOrdered(bytes);
    require(data.is_object() && data.contains("views") && data.at("views").is_array() &&
            !data.at("views").empty(),"量取 JSON 缺少非空 views 数组");
    const auto &rows=data.at("views");
    // The editor also supports relative image paths, non-orbit cameras,
    // per-view custom rigs, very large files and legacy scene descriptions.
    if (rows.size()>16 || stage.model.workspaceDna()) return false;
    Ordered next=cal.draft;
    next["views"]=Ordered::array();
    next["index"]=0;
    if (data.contains("adjust")) {
        const auto &adjust=data.at("adjust");
        require(adjust.is_object(),"adjust 须为 JSON 对象");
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
        if (!Controls::validSize(state.at("size")) || scene.at("model")!="头像") return false;
        auto &cam=state.at("scene").at("camera");
        if (!cam.contains("lens")) return false;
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
        for (auto group:groups) if (row.contains(group)) {
            const auto &pins=row.at(group);
            if (!pins.is_object() || pins.size()>256) return false;
            for (auto &[name,xy]:pins.items()) {
                if (name.empty() || name.size()>256 || !xy.is_array() || (xy.size()!=2 && xy.size()!=3)) return false;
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
    next["summary"]="已导入 "+std::to_string(rows.size())+" 个视图";
    if (next.dump().size()>maxMetadata/2) return false;
    stage=std::move(first);
    cal.draft=std::move(next);
    cal.invalidate();
    cal.image=Reference{};
    cal.picking=false;
    cal.ui.scroll=0;
    return true;
}
} // namespace lc::calibration
