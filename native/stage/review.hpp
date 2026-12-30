#pragma once
#include "calibration.hpp"

namespace lc::calibration {
// Checks and trial reports share the print path. Materialize just one
// full projection at a time, even if the artist has many reference views.
struct Inspection {
    virtual ~Inspection()=default;
    virtual void prepare(output::Report &) {}
    virtual void observe(output::Report &,const output::Measurements &,const Ordered &) {}
};
struct Review {
    Ordered result,errors=Ordered::object();
    vector<string> notices;
    int active=0;
    struct Sample {
        int view;
        string name,side;
        double pitch,open,error,sigma;
        bool gaze;
        Ordered record() const {
            return {{"view",view},{"point",name},{"pitch_deg",pitch},{"openness",open},
                    {"before_px",error},{"sigma_px",sigma}};
        }
    };
    vector<Sample> lids[4];
    static bool ends(const string &s,const string &part) {
        return s.size()>=part.size() && !s.compare(s.size()-part.size(),part.size(),part);
    }
    static string reason(const string &name,const Json &pin,const Json &scene) {
        if (pin.at("in_frame")==false) return "投影出框";
        if (!pin.at("blocked_by").empty()) {
            string blocked;
            for (auto &item:pin.at("blocked_by")) {
                if (!blocked.empty()) blocked+="、";
                blocked+=item.get<string>();
            }
            return "遮挡 "+blocked;
        }
        if (pin.contains("detail") && pin.at("detail")=="头面读数") return "投影极值只复查外形";
        if (pin.value("estimated",false)) return "投影估计点";
        double open=scene.contains("expression")?scene.at("expression").value(name.substr(0,3)+"眼开度",1.):1.;
        if ((ends(name,"闭合点") && open) || ((ends(name,"上睑峰") || ends(name,"下睑低点")) && !open))
            return "眼睑状态不符";
        for (auto tail:{"基点","眼球心","颌枢","眼窝","耳根","顶侧点","耳后颅面"})
            if (ends(name,tail)) return "内部点需由相关表面实测约束";
        for (auto key:{"颅顶","颅心","颅底","头根","颈根","枕后点","枕底点","顶后点"})
            if (name==key) return "内部点需由相关表面实测约束";
        return "";
    }
    void collectEyes(int n,const Ordered &points) {
        auto &fields=result.at("report").at("eye_calibration").at("fields");
        auto present=[&](const string &name) {
            return points.contains(name) && points.at(name).at("group")=="observed" &&
                   points.at(name).at("excluded_before").is_null();
        };
        auto evidence=[&](const string &key,const string &a,const string &b="") {
            auto &p=points.at(a);
            double sigma=p.at("sigma"),error=p.at("before_px");
            Ordered list=Ordered::array({a});
            if (!b.empty()) {
                auto &q=points.at(b);
                auto &x=p.at("delta_px"),&y=q.at("delta_px");
                error=std::hypot(y.at(0).get<double>()-x.at(0).get<double>(),
                                 y.at(1).get<double>()-x.at(1).get<double>());
                sigma=std::hypot(sigma,q.at("sigma").get<double>());
                list.push_back(b);
            }
            fields.at(key).at("evidence").push_back({{"view",n},{"points",std::move(list)},
                                                    {"sigma_px",sigma},{"before_px",error}});
        };
        for (string side:{"左","右"}) {
            string prefix=side+"虹膜",pole=prefix+"心";
            if (present(pole)) {
                evidence("眼.球半径比",pole);
                evidence("眼.球心后退比",pole);
            }
            for (auto pair:{std::pair{"左","右"},std::pair{"上","下"}}) {
                string a=prefix+pair.first,b=prefix+pair.second;
                if (present(a) && present(b)) evidence("眼.虹膜立体角",a,b);
                else if (present(pole) && (present(a) || present(b)))
                    evidence("眼.虹膜立体角",present(a)?a:b,pole);
            }
        }
    }
    void collectLids() {
        auto &records=result.at("report").at("lid_calibration");
        const char *keys[]={"眼.外眦退深比","眼.闭合切面角","眼.上睑切面角","眼.下睑切面角"};
        for (int i=0;i<4;++i) {
            auto &rows=lids[i];
            auto neutral=[](const Sample &r){return r.open==1 && std::abs(r.pitch)<.00001;};
            bool prefer=i>=2 && std::any_of(rows.begin(),rows.end(),neutral);
            for (auto &r:rows) if (!prefer || neutral(r))
                records.at(keys[i]).at("evidence").push_back(r.record());
            if (i<2) continue;
            auto &follow=records.at(i==2?"眼.上睑随动比":"眼.下睑随动比").at("evidence");
            vector<std::pair<string,double>> seen;
            for (auto &first:rows) if (first.gaze) {
                auto label=std::make_pair(first.side,first.open);
                if (std::find(seen.begin(),seen.end(),label)!=seen.end()) continue;
                seen.push_back(label);
                double low=first.pitch,high=low;
                auto matches=[&](const Sample &s){return s.gaze && s.side==first.side && s.open==first.open;};
                for (auto &r:rows) if (matches(r)) {
                    low=std::min(low,r.pitch);high=std::max(high,r.pitch);
                }
                if (high-low>1e-5) for (auto &r:rows) if (matches(r)) follow.push_back(r.record());
            }
        }
    }
    bool add(const wstring &root,const Json &base,const Ordered &v,int n,Inspection *inspection) {
        if (v.at("image_path").is_string()) {
            Handle file;file.open(wide(v.at("image_path").get<string>()));
        }
        if (v.at("fit_gaze").is_object()) return false;
        Stage view;
        Json state=base;
        state["scene"]=v.at("scene");
        state["size"]=v.at("size");
        state["occlusion_mode"]="dim_occluded";
        const auto &scene=state.at("scene");
        if (scene.at("model")!="头像" || !view.catalogFor(root,state) || !presets::validRig(scene,view.model))
            return false;
        view.state=state;
        output::Report source(view);
        if (inspection) inspection->prepare(source);
        source.build();
        output::Measurements measurements(source);
        measurements.measure();
        auto &projection=source.report,&anchors=projection.at("anchors"),&face=projection.at("face");
        Ordered points=Ordered::object();
        for (int g=0;g<3;++g) for (auto &[key,xy]:v.at(groups[g]).items()) {
            if (!anchors.contains(key) || points.contains(key) || xy.size()!=(g?2:3)) return false;
            double x=xy.at(0),y=xy.at(1);
            if (x<0 || x>=source.cam.w || y<0 || y>=source.cam.h) return false;
            auto &pin=anchors.at(key);
            string skip=reason(key,pin,scene);
            auto &screen=pin.at("screen");
            auto reasonText=skip.empty()?Ordered(nullptr):Ordered(skip);
            string role=g==1?"配准复查":g==2?"留出复核":skip.empty()?"实测对照":skip;
            Ordered delta=nullptr,err=nullptr,sigma=g?Ordered(nullptr):xy.at(2);
            if (!g && (!sigma.is_number() || !(sigma.get<double>()>0.))) return false;
            if (!screen.is_null()) {
                auto point=output::pair(screen);
                delta={point.x-x,point.y-y};
                err=std::hypot(point.x-x,point.y-y);
            }
            auto &stats=errors.at(groups[g]);
            stats["total"]=stats.at("total").get<int>()+1;
            if (skip.empty()) {
                if (screen.is_null()) return false;
                if (!g) {
                    ++active;
                    for (string side:{"左","右"}) {
                        const char *names[]={"外眦","闭合点","上睑峰","下睑低点"};
                        for (int i=0;i<4;++i) if (key==side+names[i]) {
                            auto &eye=face.at("openings").at(side);
                            lids[i].push_back({n,key,side,eye.at("pitch_deg"),eye.at("openness"),err,sigma,scene.contains("gaze")});
                        }
                    }
                }
                stats["comparable"]=stats.at("comparable").get<int>()+1;
                auto &big=stats.at("max_before_px");
                if (big.is_null() || err>big.at("error")) {
                    big={{"view",n},{"point",key},{"error",err}};
                    stats["max_after_px"]=big;
                }
            } else if (g) notices.push_back("视图 "+std::to_string(n)+" "+key+" 无法作有效的"+role+"，"+skip);
            int id=int(points.size())+1;
            points[key]={{"id",id},{"group",groups[g]},{"role",role},{"used",false},{"target",{x,y}},
                         {"sigma",sigma},{"excluded_before",reasonText},{"excluded_after",reasonText},
                         {"before",screen},{"after",screen},{"before_px",err},{"after_px",err},{"delta_px",delta},
                         {"in_frame",pin.at("in_frame")},{"blocked_by",pin.at("blocked_by")},{"visibility_changed",false}};
        }
        if (points.empty()) return false;
        if (inspection) inspection->observe(source,measurements,points);
        collectEyes(n,points);
        Ordered iris=Ordered::object(),canthi=Ordered::object();
        for (string side:{"左","右"}) {
            iris[side]=projection.at("eyes").at("spheres").at(side).at("iris");
            for (auto key:{"surface_world","reference_world","world"})
                canthi[side][key]=anchors.at(side+"外眦").at(key);
        }
        result.at("report").at("views").push_back({{"points",std::move(points)},{"size",v.at("size")},
            {"scene",v.at("scene")},{"face_before",face},{"face",face},{"irises_before",iris},{"irises",iris},
            {"canthi_before",canthi},{"canthi",canthi}});
        return true;
    }
    bool build(const wstring &root,const Json &state,const Ordered &views,Inspection *inspection=nullptr) {
        auto templates=readJson(root+L"geometry\\check.json");
        result=templates.at(state.at("dna").get<string>());
        for (auto group:{"observed","register","check","used"})
            errors[group]={{"total",0},{"comparable",0},{"max_before_px",nullptr},{"max_after_px",nullptr}};
        auto &report=result.at("report");
        report["views"]=Ordered::array();
        int n=0;
        for (const auto &view:views) if (!add(root,state,view,++n,inspection)) return false;
        collectLids();
        auto &warnings=report.at("warnings");
        if (!report.at("eye_calibration").at("fields").at("眼.虹膜立体角").at("evidence").empty())
            warnings.push_back("虹膜边缘本轮仅对照，校准时将眼.虹膜立体角列入 adjust");
        for (auto &notice:notices) warnings.push_back(notice);
        report["active_points"]=active;
        report["errors_px"]=std::move(errors);
        result.at("view_count")=n;
        // ordered_json stores its members in vectors. Copy before adding keys
        // to the outer object, which can relocate the report itself.
        for (auto key:{"warnings","active_points","eye_calibration","lid_calibration","errors_px"}) {
            auto copy=result.at("report").at(key);
            result[key]=std::move(copy);
        }
        return true;
    }
    string summary() const {
        string msg="来源 DNA: "+result.at("source").get<string>()+" · 参与实测点: "+std::to_string(active);
        const char *labels[]={"实测","参与","留出"};
        int i=0;
        for (auto key:{"observed","used","check"}) {
            auto &st=result.at("errors_px").at(key),&worst=st.at("max_after_px");
            string label=labels[i++];
            if (!st.at("total").get<int>()) continue;
            string description=worst.is_null()?"无可比点":Panel::format(worst.at("error"),3)+" px ("+
                worst.at("point").get<string>()+")";
            msg+="\n"+label+" "+st.at("comparable").dump()+"/"+st.at("total").dump()+" · 最大偏差: "+description;
        }
        msg+="\n建议修改:";
        if (result.at("changes").empty()) msg+=" 无";
        for (const auto &[key,value]:result.at("changes").items()) {
            auto display=[](const Ordered &v) {
                if (!v.is_array()) return v.dump();
                string text="[";
                for (auto &part:v) {if (text.size()>1) text+=", ";text+=part.dump();}
                return text+"]";
            };
            msg+="\n  "+key+": "+display(value.at("before"))+" → "+display(value.at("after"));
        }
        for (const auto &g:result.at("gaze_calibration")) if (g.at("fitted")==true) {
            auto &angles=g.at("head_angles_deg");
            msg+="\n视图"+g.at("view").dump()+"视线: yaw="+Panel::format(angles.at("yaw"),2)+
                 "° pitch="+Panel::format(angles.at("pitch"),2)+"°";
        }
        auto &warnings=result.at("warnings");
        if (!warnings.empty()) msg+="\n警告:";
        for (size_t k=0;k<std::min<size_t>(5,warnings.size());++k) msg+="\n  • "+warnings.at(k).get<string>();
        return msg;
    }
};
} // namespace lc::calibration
