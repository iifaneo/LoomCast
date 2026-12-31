#pragma once
#include "trial_rig.hpp"

namespace lc::calibration {
// Fit a common target from the measured iris poles. All coordinates are in
// world space, including the two eye centres after head and neck rotations.
struct GazeSolver {
    using Residual=BoundedFit::Residual;
    struct Ball {
        V center,normal;
        double radius=0,sigma=0;
        Point obs{};
        string name;
    };
    std::array<Ball,2> balls;
    const Camera &cam;
    Axes head;
    V mid;
    Triple x{};
    bool stereo=false;
    string rejection;
    explicit GazeSolver(const output::Report &src):cam(src.cam),head(src.frame.basis.transpose()) {
        int i=0;
        for (string side:{"Left","Right"}) {
            auto &s=src.report.at("eyes").at("spheres").at(side);
            auto &b=balls[i++];
            b.center=triple(s.at("center"));
            b.radius=s.at("radius");
            b.name=side+"IrisCenter";
        }
        mid=(balls[0].center+balls[1].center)*.5;
    }
    bool direct(Ball &ball) {
        double dx=ball.obs.x-cam.w*.5,dy=cam.h*.5-ball.obs.y;
        auto offset=cam.side*(dx/cam.f)+cam.up*(dy/cam.f);
        V origin=cam.eye,ray=cam.forward;
        if (cam.ortho) origin=origin+offset;
        else if (cam.fisheye) {
            double r=std::hypot(dx,dy);
            if (r>eps) {
                auto radial=cam.side*(dx/r)+cam.up*(dy/r);
                ray=output::preciseUnit(radial*std::sin(r/cam.f)+cam.forward*std::cos(r/cam.f));
            }
        } else ray=output::preciseUnit(offset+cam.forward);
        V delta=origin-ball.center;
        double b=output::preciseDot(delta,ray);
        double disc=b*b-(output::preciseDot(delta,delta)-ball.radius*ball.radius);
        if (std::abs(disc)<1.e-12) return false;
        const double hit=-b-std::sqrt(std::max(0.,disc));
        if (!cam.ortho && hit<=0.) return false;
        ball.normal=output::preciseUnit((origin+ray*hit)-ball.center);
        double facing=ball.normal.dot(head.z);
        bool outside=facing<.019999;
        if (disc<0.) {
            // A miss by a few pixels can still be a valid observation.
            // Use the reference solver for borderline readings.
            auto local=output::preciseLocal(cam,ball.center+ball.normal*ball.radius);
            if (local.z<cam.nearZ || local.z>cam.farZ) outside=true;
            else {
                auto screen=cam.screen(local);
                double miss=std::hypot(screen.x-ball.obs.x,screen.y-ball.obs.y);
                outside=outside || miss>std::max(3.*ball.sigma,3.)+1.e-6;
            }
        }
        if (outside) rejection=ball.name+" lies outside the eye outline or faces away. Check registration, eye socket or radius";
        return disc>0 && facing>.020001;
    }
    V target(Triple p) const {
        V d=(head.x*std::sin(p[0])+head.z*std::cos(p[0]))*std::cos(p[1])+head.y*std::sin(p[1]);
        return mid+d*(1./p[2]);
    }
    bool evaluate(Triple p,Residual &r) const {
        V goal=target(p);
        for (auto &ball:balls) {
            auto delta=goal-ball.center;
            if (delta.dot(head.z)<=0 || output::distance(delta)<=ball.radius) return false;
            if (!ball.sigma) continue;
            V world=ball.center+output::preciseUnit(delta)*ball.radius;
            auto local=output::preciseLocal(cam,world);
            if (local.z<cam.nearZ || local.z>cam.farZ) return false;
            Point screen=cam.screen(local);
            r.push_back((screen.x-ball.obs.x)/ball.sigma);
            r.push_back((screen.y-ball.obs.y)/ball.sigma);
        }
        if (stereo) r.push_back(.001*(p[2]-1./25.));
        return true;
    }
    bool solve(const Ordered &points,const Json &scene,vector<string> &used) {
        V mean{};
        for (auto &b:balls) {
            if (!points.contains(b.name)) continue;
            auto &row=points.at(b.name);
            if (row.at("group")!="observed") continue;
            if (scene.contains("expression") &&
                scene.at("expression").value(b.name.rfind("Left",0)==0?"LeftEyeOpenness":"RightEyeOpenness",1.)==0.) continue;
            b.obs=output::pair(row.at("target"));
            b.sigma=row.at("sigma");
            if (b.sigma<.0001 || !direct(b)) return false;
            mean=mean+b.normal;
            used.push_back(b.name);
        }
        if (used.empty()) {
            rejection="Measure LeftIrisCenter or RightIrisCenter on an open eye";
            return false;
        }
        auto d=output::preciseUnit(mean);
        constexpr double init=82*rad,limit=84*rad;
        V offset=balls[0].center-balls[1].center;
        double nearest=std::max(2.5*std::max(balls[0].radius,balls[1].radius),1.25*output::distance(offset));
        double distance=25.;
        if (scene.contains("gaze") && scene.at("gaze").contains("target"))
            distance=clamp(output::distance(triple(scene.at("gaze").at("target"))-mid),nearest,200.);
        stereo=used.size()==2;
        if (stereo) {
            V a=balls[0].normal,b=balls[1].normal;
            double ab=output::preciseDot(a,b),den=1.-ab*ab;
            if (den>1.e-6) {
                double u=output::preciseDot(a,offset),v=output::preciseDot(b,offset);
                double t=(ab*v-u)/den,s=(v-ab*u)/den;
                if (t>nearest && s>nearest) {
                    V left=balls[0].center+a*t,right=balls[1].center+b*s;
                    distance=clamp(output::distance((left+right)*.5-mid),nearest,200.);
                }
            }
        }
        x={clamp(std::atan2(d.dot(head.x),std::max(1.e-4,d.dot(head.z))),-init,init),
           clamp(std::asin(clamp(d.dot(head.y),-.99,.99)),-init,init),1./distance};
        const Triple low{-limit,-limit,1./200.},high{limit,limit,1./nearest};
        BoundedFit model(stereo?3:2);
        Residual r;
        if (!evaluate(x,r)) return false;
        for (int iter=0;iter<15;++iter) {
            std::array<Residual,3> jac;
            for (int k=0;k<model.count;++k) {
                auto probe=x;
                double diff=x[k]+1.e-5<=high[k]?1.e-5:-1.e-5;
                probe[k]+=diff;
                if (probe[k]<low[k] || !evaluate(probe,jac[k])) return false;
                for (size_t j=0;j<r.size();++j) jac[k][j]=(jac[k][j]-r[j])/diff;
            }
            auto change=model.direction(jac,r,{},1.e-6);
            bool improved=false;
            for (double factor:{1.,.5,.25,.125,.0625}) {
                auto probe=x;
                double size=0.;
                for (int k=0;k<model.count;++k) {
                    if (!std::isfinite(change[k])) return false;
                    probe[k]=clamp(x[k]+factor*change[k],low[k],high[k]);
                    size=std::max(size,std::abs(x[k]-probe[k]));
                }
                if (size<1.e-7) break;
                Residual trial;
                if (evaluate(probe,trial) && model.dot(trial,trial)<model.dot(r,r)) {
                    improved=true;x=probe;r.swap(trial);break;
                }
            }
            if (!improved) break;
        }
        return true;
    }
};

// An ordinary gaze trial has no DNA writeback. Build and validate every
// view before changing the active camera, selected view or measurement draft.
struct GazeTrial final:Inspection {
    Review review;
    TrialRecords records;
    Ordered updated,solutions=Ordered::array();
    bool accepted=true;
    void observe(output::Report &source,const output::Measurements &,const Ordered &points) override {
        if (!accepted) return;
        auto &keys=records.used.emplace_back();
        records.hair.emplace_back();
        GazeSolver solver(source);
        size_t index=solutions.size();
        auto &scene=updated.at(index).at("scene");
        Ordered original=scene.value("gaze",Ordered(nullptr));
        if (!solver.solve(points,source.scene,keys)) {
            if (solver.rejection.empty()) {accepted=false;return;}
            keys.clear();
            solutions.push_back({{"view",index+1},{"fitted",false},{"before",original},{"after",original},
                {"status","Insufficient evidence. Kept the input gaze"},{"evidence",Ordered::array()},{"reason",solver.rejection}});
            return;
        }
        auto &x=solver.x;
        scene["gaze"]={{"target",output::xyz(solver.target(x))}};
        solutions.push_back({{"view",index+1},{"fitted",true},{"before",original},{"after",scene.at("gaze")},
            {"status","Fitted independently. Review required"},{"evidence",Ordered::array()},
            {"head_angles_deg",{{"yaw",x[0]/rad},{"pitch",x[1]/rad}}},
            {"distance",1./x[2]},{"vergence_fitted",solver.stereo}});
    }
    bool solve(const wstring &root,const Json &state,const Ordered &views) {
        if (!views.is_array() || views.empty() || views.size()>16) return false;
        updated=views;
        // The dedicated gaze command overrides per-view gaze settings.
        for (auto &v:updated) v["fit_gaze"]=true;
        Ordered before=updated;
        if (!review.build(root,state,before,this) || !accepted) return false;
        Review next;
        if (!next.build(root,state,updated)) return false;
        auto &report=next.result.at("report");
        auto &fields=report.at("eye_calibration").at("fields");
        // The depth pass uses the original eyes, before target calibration.
        report.at("lid_calibration").at("Eye.OuterCanthusDepthRatio")=
            review.result.at("report").at("lid_calibration").at("Eye.OuterCanthusDepthRatio");
        // Sphere size and depth must only use views with known gaze. None
        // of the submitted views are eligible in this independent solve.
        for (auto k:{"Eye.RadiusRatio","Eye.RecessionRatio"}) fields.at(k).at("evidence")=Ordered::array();
        Ordered warnings=Ordered::array(),gazes=Ordered::array();
        for (size_t i=0;i<views.size();++i) {
            auto &s=solutions.at(i);
            auto &row=report.at("views").at(i);
            auto &original=review.result.at("report").at("views").at(i);
            original["gaze_after"]=s.at("after");
            gazes.push_back({{"view",i+1},{"gaze",s.at("after")}});
            if (s.at("fitted")==false) {
                warnings.push_back("View "+std::to_string(i+1)+" gaze remains uncalibrated. "+s.at("reason").get<string>());
                continue;
            }
            s["fixation"]=row.at("face").at("fixation");
            for (string side:{"Left","Right"}) s["normals"][side]=row.at("irises").at(side).at("normal");
            for (const auto &name:records.used.at(i)) {
                auto &p=row.at("points").at(name);
                if (!p.at("in_frame").get<bool>()) return false;
                for (auto &reason:p.at("blocked_by")) {
                    if (reason!="Eyelids") return false;
                    warnings.push_back("View "+std::to_string(i+1)+" has "+name+
                                       " behind the eyelid after fitting gaze. Check lid plane angles and openness");
                }
                s.at("evidence").push_back({{"point",name},{"sigma_px",p.at("sigma")},
                    {"before_px",original.at("points").at(name).at("before_px")},{"after_px",p.at("after_px")}});
            }
            for (const auto &point:s.at("evidence")) if (point.at("after_px")>point.at("sigma_px")) {
                warnings.push_back("View "+std::to_string(i+1)+
                    " still has an iris center residual above uncertainty. Check registration, eye socket, radius and shared fixation");
                break;
            }
        }
        if (!records.finish(review,next,Ordered::object(),Ordered::array(),Ordered::object(),&warnings)) return false;
        auto &out=review.result;
        out.at("report").erase("limits_reached");
        out.at("report").at("gaze_calibration")=solutions;
        out.at("gaze_calibration")=std::move(solutions);
        out.at("gaze_after")=std::move(gazes);
        return true;
    }
    bool apply(const wstring &root,Stage &stage,Calibration &cal) {
        if (stage.state.at("scene").at("model")!="portrait" || !solve(root,stage.state,cal.views())) return false;
        for (const auto &view:updated) if (!view.at("scene").contains("gaze")) return false;
        auto &current=updated.at(cal.index()).at("scene");
        Json next=stage.state;
        next.at("scene")=current;
        if (!presets::validRig(next.at("scene"),stage.model)) return false;
        auto summary=review.summary();
        cal.invalidate();
        for (size_t i=0;i<updated.size();++i)
            cal.views().at(i).at("scene")=std::move(updated.at(i).at("scene"));
        cal.draft.at("summary")=std::move(summary);
        cal.draft.at("last_result")=std::move(review.result);
        stage.state=std::move(next);
        stage.changed();
        cal.ui.scroll=cal.ui.overflow;
        return true;
    }
};
} // namespace lc::calibration
