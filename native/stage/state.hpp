#pragma once
#include "toolbar.hpp"
#include "identifiers.hpp"

namespace lc {
struct Options {
    wstring root=appDirectory(), workspace=environment(L"LOOMCAST_WORKSPACE");
    int port=0;
    bool enabled=true, smoke=false, inspect=false, bench=false, editor=false, offscreen=false;
    int inspectPanel=-1;
    bool inspectScene=false, inspectControls=false, inspectExport=false,inspectCalibration=false,inspectTrial=false;
    string dna="base_female",model="portrait",lens="two_point";
    void parse(int argc,wchar_t **argv) {
        if (workspace.empty()) {
            auto base=environment(L"LOCALAPPDATA");
            if (base.empty()) base=environment(L"USERPROFILE")+L"\\AppData\\Local";
            workspace=base+L"\\LoomCast\\workspace";
        }
        for (int i=1;i<argc;++i) {
            string arg=utf8(argv[i]);
            auto take=[&]() {
                require(i+1<argc,"Missing command-line argument");
                return wstring(argv[++i]);
            };
            if (arg=="--workspace") workspace=take();
            else if (arg=="--dna") dna=identifiers::character(utf8(take()));
            else if (arg=="--model") model=identifiers::identifier(utf8(take()));
            else if (arg=="--lens") lens=identifiers::identifier(utf8(take()));
            else if (arg=="--port") port=std::stoi(take());
            else if (arg=="--no-ipc") enabled=false;
            else if (arg=="--smoke-test-exit") smoke=true;
            else if (arg=="--inspect-canvas") inspect=true;
            else if (arg=="--inspect-trial") {inspect=true;inspectTrial=true;}
            else if (arg=="--inspect-calibration") {inspect=true;inspectCalibration=true;}
            else if (arg=="--inspect-export") {inspect=true;inspectExport=true;}
            else if (arg=="--inspect-layers") {inspect=true;inspectPanel=1;}
            else if (arg=="--inspect-pose") {inspect=true;inspectPanel=2;}
            else if (arg=="--inspect-presets") {inspect=true;inspectPanel=3;}
            else if (arg=="--inspect-scene") {inspect=true;inspectScene=true;}
            else if (arg=="--inspect-controls") {inspect=true;inspectControls=true;}
            else if (arg=="--benchmark-canvas") bench=true;
            else if (arg=="--offscreen-stage") offscreen=true;
            else editor=true;
        }
        workspace=absolutePath(workspace);
        ensureDirectory(workspace);
    }
};

inline double monitorScale(POINT point) {
    // Qt geometry is expressed relative to the monitor's (physical) origin.
    // GetDpiForWindow supplies the final scale after creation.
    HMONITOR mon=MonitorFromPoint(point,MONITOR_DEFAULTTONEAREST);
    MONITORINFO info{sizeof info};
    GetMonitorInfoW(mon,&info);
    if (info.dwFlags&MONITORINFOF_PRIMARY) return GetDpiForSystem()/96.;
    return 1;
}
struct Settings {
    int x=160,y=120,width=620,height=760,background=2,format=0;
    double opacity=.96;
    bool pinned=true, hud=false, chinese=language::chinese;
    void read(const Json &v) {
        if (!v.is_object()) return;
        if (v.contains("geometry")) {
            auto &g=v.at("geometry");
            if (g.is_array() && g.size()==4 && std::all_of(g.begin(),g.end(),[](auto &n){return n.is_number();})) {
                x=asInt(g[0],-100000,100000); y=asInt(g[1],-100000,100000);
                width=asInt(g[2],300,16384); height=asInt(g[3],340,16384);
            }
        }
        auto flag=[&](const char *key,bool &dest) {
            if (v.contains(key) && v.at(key).is_boolean()) dest=v.at(key).get<bool>();
        };
        if (v.contains("language") && (v.at("language")=="zh" || v.at("language")=="en"))
            chinese=v.at("language")=="zh";
        flag("always_on_top",pinned); flag("hud_visible",hud);
        if (v.contains("window_opacity") && v.at("window_opacity").is_number())
            opacity=clamp(v.at("window_opacity").get<double>(),.2,1.);
        if (v.contains("background_mode") && v.at("background_mode").is_string())
            background=indexOf(backgrounds,v.at("background_mode"),2);
        if (v.contains("drag_format") && v.at("drag_format").is_string())
            format=indexOf(formats,v.at("drag_format"));
    }
    void load(const Options &opt) {
        try { read(readJson(opt.workspace+L"\\.ui_settings.json")); } catch (...) {}
    }
    void capture(HWND hwnd) {
        RECT rect;
        GetWindowRect(hwnd,&rect);
        int dpi=GetDpiForWindow(hwnd);
        width=MulDiv(rect.right-rect.left,96,dpi); height=MulDiv(rect.bottom-rect.top,96,dpi);
        MONITORINFO info{sizeof info};
        GetMonitorInfoW(MonitorFromWindow(hwnd,MONITOR_DEFAULTTONEAREST),&info);
        x=info.rcMonitor.left+MulDiv(rect.left-info.rcMonitor.left,96,dpi);
        y=info.rcMonitor.top+MulDiv(rect.top-info.rcMonitor.top,96,dpi);
    }
    RECT geometry(double scale,bool test) const {
        MONITORINFO info{sizeof info};
        GetMonitorInfoW(MonitorFromPoint({x,y},MONITOR_DEFAULTTONEAREST),&info);
        int gx=info.rcMonitor.left+integer((x-info.rcMonitor.left)*scale);
        int gy=info.rcMonitor.top+integer((y-info.rcMonitor.top)*scale);
        RECT r{gx,gy,gx+integer(width*scale),gy+integer(height*scale)};
        if (test) OffsetRect(&r,-30000-gx,-30000-gy);
        else if (!MonitorFromRect(&r,MONITOR_DEFAULTTONULL)) OffsetRect(&r,info.rcWork.left-gx,info.rcWork.top-gy);
        return r;
    }
    Json json() const {
        return {{"geometry",{x,y,width,height}},{"always_on_top",pinned},{"window_opacity",opacity},
                {"background_mode",backgrounds[background]},{"drag_format",formats[format]},{"hud_visible",hud},{"language",chinese?"zh":"en"}};
    }
    void save(const Options &opt) const {
        if (opt.smoke || opt.inspect || opt.bench) return;
        try { writeJson(opt.workspace+L"\\.ui_settings.json",json()); } catch (...) {}
    }
};

struct Stage {
    Model model;
    Drawing drawing;
    Json state,anchor;
    Json &camera() { return state.at("scene").at("camera"); }
    int background() const {return indexOf(backgrounds,state.at("background_mode"),2);}
    Camera object() {
        auto &size=state.at("size");
        return Camera(camera(),size.at(0),size.at(1));
    }
    void project() {drawing.build(model,object(),state.at("scene"),visibilityMode(state));}
    bool nativePanel(int tab) const {
        return tab<2 || ((tab==2 || tab==3) && model.editable());
    }
    void changed(const string &source="ui") {
        state["source"]=source;
        state["revision"]=state.at("revision").get<int64_t>()+1;
        state["updated_at"]=timestamp();
    }
    Json snapshot() {
        const auto &cam=camera();
        Json result=state;
        Json summary;
        for (auto key:{"lens","yaw","pitch","roll","fov","distance","extent"})
            summary[key]=cam.contains(key) ? cam.at(key) : Json(nullptr);
        summary["lock_subject_size"]=state.at("lock_subject_size");
        Json focal=nullptr;
        if (cam.contains("fov") && cam.at("lens")!="fisheye")
            focal=rounded(12/std::tan(cam.at("fov").get<double>()*rad*.5),100);
        summary["focal_mm"]=focal;
        result["focal_mm"]=focal;
        result["camera_summary"]=std::move(summary);
        return result;
    }
    bool load(const Options &opt,const Settings &settings) {
        if (opt.inspectScene) {
            Handle file;
            file.open(opt.workspace+L"\\test-scene.lcg");
            auto meta=model.load(file);
            state=meta.at("state");
            anchor=meta.at("anchor");
            return true;
        }
        if (!loadTemplate(opt.root,opt.dna,opt.model,opt.lens)) return false;
        anchor=state;
        state["background_mode"]=backgrounds[settings.background];
        changed();
        return true;
    }
    bool loadTemplate(const wstring &root,const string &dna,const string &name,const string &angle) {
        const auto path=root+L"geometry\\";
        int id;
        {
            auto catalog=readJson(path+L"index.json");
            if (!catalog.contains(dna) || !catalog.at(dna).contains(name)) return false;
            auto &entry=catalog.at(dna).at(name);
            state=entry.at("state");
            if (!entry.at("lenses").contains(angle)) return false;
            auto &lens=entry.at("lenses").at(angle);
            id=asInt(lens.at(0),1,65535);
            state.at("scene")["camera"]=lens.at(1);
            if (entry.contains("fingerprints"))
                model.fingerprints=entry.at("fingerprints").at(angle).get<std::array<string,3>>();
        }
        Handle f;
        f.open(path+std::to_wstring(id)+L".lcg");
        model.load(f);
        model.details.path=path+std::to_wstring(id)+L".lcd";
        if (!model.motion.empty()) model.rigPath=path+std::to_wstring(id)+L".lcj";
        return true;
    }
    bool matches(const Json &candidate) {
        auto &scene=candidate.at("scene");
        if (scene.contains("detail_marks")) {
            if (!model.details.load()) return false;
            for (auto &name:scene.at("detail_marks"))
                if (!model.details.groups.count(name.get_ref<const string&>())) return false;
        }
        if (scene.at("pose")!=state.at("scene").at("pose") && !model.bindJaw()) return false;
        anchor=candidate;
        return canReset();
    }
    bool catalogFor(const wstring &root,const Json &candidate) {
        auto &scene=candidate.at("scene");
        return scene.at("camera").contains("lens") &&
               loadTemplate(root,candidate.at("dna"),scene.at("model"),scene.at("camera").at("lens"))
               && matches(candidate);
    }
    bool restore(const wstring &root) {
        if (!canReset()) {
            Stage replacement;
            if (!replacement.catalogFor(root,anchor)) return false;
            model=std::move(replacement.model);
        }
        reset();
        return true;
    }
    bool canReset() {
        if (anchor.at("dna")!=state.at("dna") || (visibilityMode(anchor) && !model.bindSight()) ||
            !anchor.at("scene").at("camera").contains("lens")) return false;
        auto a=anchor.at("scene"), b=state.at("scene");
        a.erase("camera"); b.erase("camera");
        if (!model.details.groups.empty()) {
            a.erase("detail_marks"); b.erase("detail_marks");
        }
        if (!model.motion.empty()) {
            for (auto &eye:model.motion) {
                auto name=eye.side+"EyeOpenness";
                if (!eye.supports(a.contains("expression")?a.at("expression").value(name,1.):1.))
                    return false;
            }
            for (auto scene:{&a,&b}) {
                scene->erase("gaze");
                scene->erase("expression");
                if (!model.jaw.blocks.empty()) {
                    auto &pose=scene->at("pose");
                    pose.erase("Jaw");
                    for (auto joint:{"Head","Neck"})
                        if (pose.contains(joint)) pose.at(joint).erase("rotation");
                }
            }
        }
        return a==b;
    }
    void reset() {
        auto revision=state.at("revision");
        state=anchor;
        state["revision"]=revision;
        changed();
    }
    void layer(int index) {
        auto &vis=state.at("layer_visibility").at(model.layers.at(index));
        vis=!vis.get<bool>();
        changed();
    }
    void wheel(bool zoomIn) {
        auto &cam=camera();
        bool lock=state.at("lock_subject_size").get<bool>() || !cam.contains("distance");
        auto &value=cam.at(lock?"extent":"distance");
        value=rounded(std::max(lock?.15:.2,value.get<double>()*(zoomIn?.90:1.11)),10000);
        changed();
    }
    void moveCamera(int mode,const Json &initial,double dx,double dy,int height) {
        Json &cam=camera();
        cam=initial;
        if (mode==1) {
            cam["yaw"]=rounded(wrapped(initial.at("yaw").get<double>()-dx*.45),1000);
            cam["pitch"]=rounded(clamp(initial.at("pitch").get<double>()+dy*.45,-90.,90.),1000);
        } else if (mode==2) {
            cam["roll"]=rounded(wrapped(initial.at("roll").get<double>()+dx*.45),1000);
        } else {
            auto c=object();
            V p=c.target+(c.side*(-dx*c.extent/height)+c.up*(dy*c.extent/height));
            cam["target"]={rounded(p.x,1e5),rounded(p.y,1e5),rounded(p.z,1e5)};
        }
        changed();
    }
};
} // namespace lc
