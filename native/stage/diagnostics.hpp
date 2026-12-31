#pragma once
#include "trial.hpp"
#include "gaze.hpp"

namespace lc {
inline Json memory() {
    PROCESS_MEMORY_COUNTERS_EX m{};
    require(GetProcessMemoryInfo(GetCurrentProcess(),reinterpret_cast<PROCESS_MEMORY_COUNTERS*>(&m),
            sizeof(m))!=FALSE,"Cannot read process memory");
    constexpr double unit=1024.*1024.;
    return {{"rss",m.WorkingSetSize/unit},{"peak",m.PeakWorkingSetSize/unit},
            {"private",m.PrivateUsage/unit},{"peak_commit",m.PeakPagefileUsage/unit}};
}
inline double now() {
    LARGE_INTEGER tick, freq;
    QueryPerformanceCounter(&tick);
    QueryPerformanceFrequency(&freq);
    return tick.QuadPart*1000./freq.QuadPart;
}
inline Json inspectDrawing(const Drawing &drawing,const Model &model) {
    Json result=Json::array();
    for (auto &s:drawing.lines) {
        Json points=Json::array();
        for (size_t j=s.start;j<s.start+s.count;++j) {
            const auto &p=drawing.points[j];
            points.push_back({p.x,p.y});
        }
        result.push_back({{"points",std::move(points)},{"layer",model.layers.at(s.layer)},{"occluded",s.occluded},
                          {"pen",model.pens.at(s.pen).name}});
    }
    return result;
}
inline void inspectTrial(const Options &opt) {
    using namespace calibration;
    Handle file;
    file.open(opt.workspace+L"\\inspect-trial.json");
    LARGE_INTEGER size;
    require(GetFileSizeEx(file.h,&size) && size.QuadPart<=maxMetadata,"Invalid trial inputs");
    string text(size.LowPart,'\0');
    file.read(text.data(),size.LowPart);
    auto request=Ordered::parse(text,[](int depth,Ordered::parse_event_t,Ordered &) {
        require(depth<48,"Nesting too deep in trial inputs");
        return true;
    });
    identifiers::settings(request);
    identifiers::settings(request.at("state"));
    auto &views=request.at("views");
    require(views.is_array() && !views.empty() && views.size()<=16,"Invalid number of trial views");
    for (auto &v:views) require(v.at("image_path").is_null(),"The self-test accepts coordinates only");
    Json result,state=request.at("state");
    Trial trial;
    double start=now();
    if (request.value("gaze",false)) {
        GazeTrial gaze;
        bool ok=gaze.solve(opt.root,state,views);
        result={{"ms",now()-start},{"accepted",ok}};
        if (ok) result["result"]=std::move(gaze.review.result);
        writeJson(opt.workspace+L"\\trial-result.json",result);
        return;
    }
    bool success=request.contains("adjust") ? trial.solve(opt.root,state,views,request.at("adjust")) :
                                              trial.review.build(opt.root,state,views);
    result["ms"]=now()-start;
    result["accepted"]=success;
    if (success) {
        result["result"]=std::move(trial.review.result);
        result["candidate"]=std::move(trial.candidate);
        result["signature"]=std::move(trial.stamp);
        if (trial.preview) {
            auto &preview=*trial.preview;
            auto &size=state.at("size");
            Camera cam(state.at("scene").at("camera"),size.at(0),size.at(1));
            preview.drawing.build(preview.model,cam,state.at("scene"));
            result["strokes"]=inspectDrawing(preview.drawing,preview.model);
        }
    }
    writeJson(opt.workspace+L"\\trial-result.json",result);
}
inline void inspect(const Options &opt,Stage &stage,const Surface &surface) {
    Json info={{"strokes",inspectDrawing(stage.drawing,stage.model)},{"state",stage.snapshot()},
               {"screen",{surface.w,surface.h}}};
    writeJson(opt.workspace+L"\\canvas-inspect.json",info);
    Handle raw(CreateFileW((opt.workspace+L"\\canvas.bgra").c_str(),GENERIC_WRITE,0,nullptr,CREATE_NEW,
                            FILE_ATTRIBUTE_NORMAL,nullptr));
    BITMAPINFO bmp{};
    auto &b=bmp.bmiHeader;
    b.biSize=sizeof(b); b.biWidth=surface.w; b.biHeight=-surface.h; b.biPlanes=1; b.biBitCount=32;
    vector<uint32_t> data(surface.w*surface.h);
    SelectObject(surface.dc,surface.original);
    int rows=GetDIBits(surface.dc,surface.bitmap,0,surface.h,data.data(),&bmp,DIB_RGB_COLORS);
    SelectObject(surface.dc,surface.bitmap);
    require(rows==surface.h,"Cannot read the canvas");
    raw.write(data.data(),DWORD(data.size()*4));
}
} // namespace lc
