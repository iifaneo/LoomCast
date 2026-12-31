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
        if (pin.at("in_frame")==false) return "Outside frame";
        if (!pin.at("blocked_by").empty()) {
            string blocked;
            for (auto &item:pin.at("blocked_by")) {
                if (!blocked.empty()) blocked+=", ";
                blocked+=item.get<string>();
            }
            return "Occluded by "+blocked;
        }
        if (pin.contains("detail") && pin.at("detail")=="HeadMetrics") return "Use projected extrema only to review the silhouette";
        if (pin.value("estimated",false)) return "Estimated projection";
        double open=scene.contains("expression")?scene.at("expression").value(name.rfind("Left",0)==0?"LeftEyeOpenness":"RightEyeOpenness",1.):1.;
        if ((ends(name,"ClosedPoint") && open) || ((ends(name,"UpperLidPeak") || ends(name,"LowerLidLow")) && !open))
            return "Incompatible eyelid state";
        for (auto tail:{"ScalpRoot","EyeballCenter","JawPivot","EyeSocket","EarRoot","CrownSide","SkullBehindEar"})
            if (ends(name,tail)) return "Constrain internal points with measurements on the corresponding surface";
        for (auto key:{"Crown","CranialCenter","SkullBase","HeadRoot","NeckRoot","Occiput","OcciputBase","RearCrown"})
            if (name==key) return "Constrain internal points with measurements on the corresponding surface";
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
        for (string side:{"Left","Right"}) {
            string prefix=side+"Iris",pole=prefix+"Center";
            if (present(pole)) {
                evidence("Eye.RadiusRatio",pole);
                evidence("Eye.RecessionRatio",pole);
            }
            for (auto pair:{std::pair{"Left","Right"},std::pair{"Top","Bottom"}}) {
                string a=prefix+pair.first,b=prefix+pair.second;
                if (present(a) && present(b)) evidence("Eye.IrisSolidAngle",a,b);
                else if (present(pole) && (present(a) || present(b)))
                    evidence("Eye.IrisSolidAngle",present(a)?a:b,pole);
            }
        }
    }
    void collectLids() {
        auto &records=result.at("report").at("lid_calibration");
        const char *keys[]={"Eye.OuterCanthusDepthRatio","Eye.ClosedPlaneAngle","Eye.UpperLidPlaneAngle","Eye.LowerLidPlaneAngle"};
        for (int i=0;i<4;++i) {
            auto &rows=lids[i];
            auto neutral=[](const Sample &r){return r.open==1 && std::abs(r.pitch)<.00001;};
            bool prefer=i>=2 && std::any_of(rows.begin(),rows.end(),neutral);
            for (auto &r:rows) if (!prefer || neutral(r))
                records.at(keys[i]).at("evidence").push_back(r.record());
            if (i<2) continue;
            auto &follow=records.at(i==2?"Eye.UpperLidFollowRatio":"Eye.LowerLidFollowRatio").at("evidence");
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
        if (scene.at("model")!="portrait" || !view.catalogFor(root,state) || !presets::validRig(scene,view.model))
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
            string role=g==1?"Registration check":g==2?"Holdout check":skip.empty()?"Measurement check":skip;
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
                    for (string side:{"Left","Right"}) {
                        const char *names[]={"OuterCanthus","ClosedPoint","UpperLidPeak","LowerLidLow"};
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
            } else if (g) notices.push_back("View "+std::to_string(n)+" cannot use "+key+" for "+role+". "+skip);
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
        for (string side:{"Left","Right"}) {
            iris[side]=projection.at("eyes").at("spheres").at(side).at("iris");
            for (auto key:{"surface_world","reference_world","world"})
                canthi[side][key]=anchors.at(side+"OuterCanthus").at(key);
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
        if (!report.at("eye_calibration").at("fields").at("Eye.IrisSolidAngle").at("evidence").empty())
            warnings.push_back("Iris edges were used for review only. Include Eye.IrisSolidAngle in adjust to calibrate them");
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
        string msg="Source DNA · "+result.at("source").get<string>()+" · Active points · "+std::to_string(active);
        const char *labels[]={"Measured","Used","Holdout"};
        int i=0;
        for (auto key:{"observed","used","check"}) {
            auto &st=result.at("errors_px").at(key),&worst=st.at("max_after_px");
            string label=labels[i++];
            if (!st.at("total").get<int>()) continue;
            string description=worst.is_null()?"No comparable points":Panel::format(worst.at("error"),3)+" px ("+
                worst.at("point").get<string>()+")";
            msg+="\n"+label+" "+st.at("comparable").dump()+"/"+st.at("total").dump()+" · Max error "+description;
        }
        const auto &alignment=result.at("errors_px").at("register");
        if (alignment.at("total").get<int>()) {
            const auto &worst=alignment.at("max_after_px");
            string detail=worst.is_null()?"No comparable points":"View "+worst.at("view").dump()+" · "+
                worst.at("point").get<string>()+" off by "+Panel::format(worst.at("error"),2)+" px";
            msg+="\nRegistration "+alignment.at("comparable").dump()+"/"+alignment.at("total").dump()+" · "+detail;
        }
        msg+=result.at("changes").empty()?"\nNo changes suggested":"\nSuggested changes";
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
            auto signedAngle=[](double value) {
                return (std::signbit(value)?"":"+")+Panel::format(value,2)+"°";
            };
            msg+="\nView "+g.at("view").dump()+" gaze · yaw "+signedAngle(angles.at("yaw"))+
                 " · pitch "+signedAngle(angles.at("pitch"));
        }
        auto &warnings=result.at("warnings");
        if (!warnings.empty()) msg+="\nWarnings";
        for (size_t k=0;k<std::min<size_t>(5,warnings.size());++k) msg+="\n  • "+warnings.at(k).get<string>();
        return msg;
    }
};

// Compute once per selection/camera change, never in the normal canvas or export path.
inline void updateLandmark(Stage &stage,Calibration &cal) {
    string name=presets::trim(cal.draft.at("landmark"));
    bool corner=name=="LeftMouthCorner" || name=="RightMouthCorner";
    if (!cal.picking && !corner) name.clear();
    int64_t revision=stage.state.at("revision");
    if (name==cal.focusName && revision==cal.focusRevision) return;
    cal.focusName=name;
    cal.focusRevision=revision;
    cal.hasFocus=false;
    cal.focusHint.clear();
    if (name.empty()) return;
    if (name=="MouthCorner") {cal.focusHint="Choose LeftMouthCorner or RightMouthCorner";return;}
    if (stage.state.at("scene").at("model")!="portrait") {cal.focusHint="Switch to the portrait model";return;}
    try {
        require(stage.model.bindSight(),"Missing occlusion data");
        output::Report source(stage);
        source.build();
        auto &anchors=source.report.at("anchors");
        if (!anchors.contains(name)) {cal.focusHint="Unknown landmark. Check the anchor name";return;}
        const auto &pin=anchors.at(name);
        if (!pin.at("in_frame").get<bool>()) {cal.focusHint="Outside frame";return;}
        if (!source.mode)
            source.model.sight.adjust(source.head,source.scene.at("pose"),source.model.jaw.pose.neck,source.angle);
        output::Measurements(source).measure();
        cal.focusPoint=output::pair(pin.at("screen"));
        cal.hasFocus=true;
        if (!pin.at("blocked_by").empty()) cal.focusHint="Occluded at this angle";
        else if (!Review::reason(name,pin,source.scene).empty()) cal.focusHint="Reference only";
        else cal.focusHint=corner?"Use the front view for left and right. Check mirrored images":"Ready to check";
    } catch (const std::exception &) {
        cal.focusHint="Cannot preview this point in the current view";
    }
}
} // namespace lc::calibration
