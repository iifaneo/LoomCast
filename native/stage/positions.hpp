#pragma once
#include "state.hpp"
#include "vector_output.hpp"

namespace lc::output {
inline Json xyz(V v) {return Json::array({v.x,v.y,v.z});}
inline Json xy(Point v) {return Json::array({v.x,v.y});}
inline Point pair(const Json &p) {return {p.at(0),p.at(1)};}
inline double norm(V v) {return std::sqrt(v.dot(v));}
// Python 3.12+ uses compensated sums for the scalar path. In particular,
// a one-bit difference at the left clip plane can change the sign of zero.
inline double preciseDot(V a,V b) {
    double sum=0.,low=0.;
    for (double term:{a.x*b.x,a.y*b.y,a.z*b.z}) {
        double next=sum+term;
        low+=(std::abs(sum)>=std::abs(term))?(sum-next)+term:(term-next)+sum;
        sum=next;
    }
    return low?sum+low:sum;
}
inline V preciseUnit(V p) {
    double n=std::sqrt(preciseDot(p,p));
    require(n>eps,"Invalid axis");
    return p*(1./n);
}
inline V preciseLocal(const Camera &c,V p) {
    V d=p-c.eye;
    return {preciseDot(c.side,d),preciseDot(c.up,d),preciseDot(c.forward,d)};
}
inline bool skull(const string &name) {return name=="Head" || name=="LeftEar" || name=="RightEar";}
inline V exactApply(const Axes &a,V p) {
    return {preciseDot(a.x,p),preciseDot(a.y,p),preciseDot(a.z,p)};
}
inline Axes exactProduct(const Axes &a,const Axes &b) {
    auto t=b.transpose();
    return {exactApply(t,a.x),exactApply(t,a.y),exactApply(t,a.z)};
}
// The canthal constraint uses the sign of dist(a,point)-w at each bisection.
// Account for low product bits and the final square-root residual (math.dist).
inline double distance(V d) {
    double sum=0,low=0;
    for (double x:{d.x,d.y,d.z}) {
        double v=x*x,next=sum+v;
        low+=std::fma(x,x,-v)+(v>sum?(v-next)+sum:(sum-next)+v);
        sum=next;
    }
    if (!sum) return 0;
    double h=std::sqrt(sum+low);
    return h+(std::fma(-h,h,sum)+low)/(2*h);
}
struct HeadFrame {
    V origin;
    Axes basis;
    void load(const Json &spec,const Json &pose) {
        auto &m=spec.at("basis");
        basis=exactProduct({triple(m.at(0)),triple(m.at(1)),triple(m.at(2))},Axes::joint(pose,"Head"));
        origin=triple(spec.at("pivot"))+exactApply(basis,triple(spec.at("offset")));
    }
    V world(V p) const {return origin+exactApply(basis,p);}
    V local(V p) const {return exactApply(basis.transpose(),p-origin);}
    V point(const Json &spec,const string &name) const {return world(triple(spec.at("anchors").at(name)));}
    void box(const Json &spec,Json &corners) const {
        V center=local(point(spec,"CranialCenter")),top=local(point(spec,"Crown"));
        double y=top.y-center.y;
        double x=spec.at("width").get<double>()*y*spec.at("cut").get<double>();
        double z=spec.at("depth").get<double>()*y;
        for (int i=0;i<8;++i)
            corners.at(i)["world"]=xyz(world(center+V{i&4?x:-x,i&2?y:-y,i&1?z:-z}));
    }
    void attach(const Json &spec,const string &side,V &center,double &r,V &outer) const {
        V a=point(spec,side+"InnerCanthus"),b=point(spec,side+"OuterCanthus"),d=point(spec,side+"EyeSocket");
        V forward=basis.transpose().z;
        V ref=b+forward*(preciseDot(b-a,forward)*(spec.at("ratio").get<double>()-1.));
        double radius=spec.at("radius"),inset=spec.at("inset");
        auto solve=[&](double w) {
            center=d-forward*(inset*w);
            outer=preciseUnit(ref-center);
            r=radius*w;
            return distance(a-(center+outer*r))-w;
        };
        double lo=0,hi=distance(a-ref);
        for (int k=0;k<12 && solve(hi)>0;++k) hi*=1.5;
        for (int k=0;k<48;++k) {
            double mid=(lo+hi)*.5;
            if (solve(mid)>0) lo=mid;
            else hi=mid;
        }
        require(std::abs(solve((lo+hi)*.5))<=1.e-10 && r>eps,"Eye radius did not converge");
    }
};

struct Report {
    Model &model;
    const Json &scene;
    Camera cam;
    Json data,report;
    HeadMotion head{};
    HeadFrame frame;
    Axes jawMatrix,neckAxes;
    V hinge{};
    bool headMoved=false,jawMoved=false,neckMoved=false;
    int mode=0;
    double angle=0;
    vector<Eye> &eyes;

    Report(Stage &stage,int w=0,int h=0):model(stage.model),scene(stage.state.at("scene")),
            cam(w?Camera(stage.camera(),w,h):stage.object()),eyes(model.motion) {
        mode=w?0:visibilityMode(stage.state);
        require(model.editable() && (!mode || model.bindSight()),"Requires the full editor");
        cam.forward=preciseUnit(cam.target-cam.eye);
        cam.side=preciseUnit(cam.forward.cross(cam.tilt));
        cam.up=preciseUnit(cam.side.cross(cam.forward));
        cam.nearZ=cam.distance/1000.;
        if (model.printTable.empty()) {
            auto path=model.details.path;
            path.back()='p';
            data=readJson(path);
        } else data=Json::parse(model.printTable);
        report=std::move(data.at("report"));
        auto &pose=scene.at("pose");
        auto &jaw=model.jaw;
        if (!eyes.empty()) {
            frame.load(data.at("attachment"),pose);
            require(model.bindJaw(),"Missing head data");
            if (pose.contains("Jaw") && pose.at("Jaw").contains("rotation"))
                angle=pose.at("Jaw").at("rotation").at(0);
            jawMoved=angle!=0;
            headMoved=pose.at("Head")!=data.at("pose").at("Head");
            neckMoved=!jaw.pose.neck.heights.empty() && pose.at("Neck")!=data.at("pose").at("Neck");
            if (headMoved) head=jaw.pose.orientation(pose);
            if (jawMoved) {
                jaw.move(angle);
                hinge=triple(report.at("joints").at("Jaw").at("pivot"));
                jawMatrix=jaw.pose.base*Axes::rotation({angle,0.,0.})*jaw.pose.base.transpose();
            }
            neckAxes=Axes::joint(pose,"Neck");
            jaw.pose.move(head,pose,model.guides,jawMoved?jaw.neckLink():nullptr);
            const Camera view=headMoved?head.camera(cam):cam;
            Json relative;
            if (headMoved && scene.contains("gaze") && scene.at("gaze").contains("target")) {
                relative=scene;
                relative["gaze"]["target"]=xyz(head.local(triple(scene.at("gaze").at("target"))));
            }
            // Print uses the original orbital attachment even when the
            // interactive cache has rebound the corners for camera tracking.
            for (auto &eye:eyes) eye.update(model.guides,view,relative.is_null()?scene:relative);
        }
        if (mode) model.sight.adjust(head,pose,jaw.pose.neck,angle);
    }
    V rigid(V p) const {return headMoved?head.world(p):p;}
    V direction(V p) const {return headMoved?head.delta.apply(p):p;}
    V lower(V p) const {return jawMoved?hinge+jawMatrix.apply(p-hinge):p;}
    V neck(V p) const {
        const auto &n=model.jaw.pose.neck;
        return rigid(n.socket)+neckAxes.apply(p-n.socket);
    }
    V placed(const string &name,V p) const {
        if (skull(name)) return rigid(p);
        if (name=="Neck" && !model.jaw.pose.neck.heights.empty()) return neck(p);
        return p;
    }
    bool locate(Json &result,V p) const {
        V v=preciseLocal(cam,p);
        result["depth"]=v.z;
        bool inside=false;
        if (v.z>=cam.nearZ && v.z<=cam.farZ) {
            auto q=cam.screen(v);
            result["screen"]=xy(q);
            inside=q.x>=0 && q.x<cam.w && q.y>=0 && q.y<cam.h;
        } else result["screen"]=nullptr;
        result["in_frame"]=inside;
        return inside;
    }
    Json camera() const {
        Json c={{"target",xyz(cam.target)},{"eye",xyz(cam.eye)},{"up",xyz(cam.tilt)},
                {"near",cam.distance/1000.},{"far",cam.farZ}};
        if (cam.ortho) {
            c["type"]="orthographic";c["px_per_unit"]=cam.f;
        } else {
            c["type"]=cam.fisheye?"fisheye":"perspective";
            c["fov_y"]=scene.at("camera").value("fov",34.);
        }
        return c;
    }
    void locateForms() {
        for (auto &[name,f]:report.at("forms").items()) {
            auto p=placed(name,triple(f.at("origin")));
            f.erase("origin");
            locate(f["center"],p);
            for (auto &axis:f.at("axes")) {
                V v=placed(name,triple(axis));
                axis=Json::object();
                locate(axis,v);
            }
        }
        auto &boxes=report.at("boxes");
        if (boxes.contains("HeadBox")) frame.box(data.at("attachment"),boxes.at("HeadBox").at("corners"));
        for (auto &[name,box]:boxes.items()) for (auto &pin:box.at("corners")) {
            V p=triple(pin.at("world"));
            locate(pin,p);
        }
        Json directions=Json::array();
        for (V v:{V{1,0,0},V{0,1,0},V{0,0,1}}) {
            double z=cam.forward.dot(v);
            if (cam.ortho || cam.fisheye || std::abs(z)<=eps) directions.push_back(nullptr);
            else directions.push_back(xy({cam.w*.5+cam.f*cam.side.dot(v)/z,cam.h*.5-cam.f*cam.up.dot(v)/z}));
        }
        report["directions"]=std::move(directions);
        report["horizon"]=nullptr;
        double a=cam.side.y,b=-cam.up.y;
        if (!cam.ortho && !cam.fisheye && a*a+b*b>eps)
            report["horizon"]={a,b,cam.forward.y*cam.f-a*cam.w*.5-b*cam.h*.5};
        report["detail_marks"]=scene.value("detail_marks",Json::array());
        report["paths"]=Json::array();
    }

    void placePins() {
        auto &pins=report.at("anchors");
        if (jawMoved) {
            auto &joint=report.at("joints").at("Jaw");
            joint["rotation"]={angle,0.,0.};
            for (auto &n:data.at("lower")) {
                auto &pin=pins.at(n.get_ref<const string&>());
                for (auto k:{"world","reference"}) if (pin.contains(k))
                    pin[k]=xyz(lower(triple(pin.at(k))));
            }
            for (auto &n:joint.at("moves")) pins.at(n.get_ref<const string&>())["joint"]="Jaw";
            report["planes"]=std::move(data.at("alternate").at("planes"));
        }
        if (!eyes.empty()) {
            auto &joint=report.at("joints").at("Jaw");
            joint["pivot"]=xyz(rigid(triple(joint.at("pivot"))));
            auto &skullData=report.at("cranium");
            skullData["center"]=xyz(rigid(triple(skullData.at("center"))));
            if (skullData.contains("brow_cross")) {
                auto &ideal=skullData.at("brow_cross").at("ideal");
                V p=rigid(triple(ideal.at("world")));
                ideal["world"]=xyz(p);
                locate(ideal,p);
            }
            const auto &neckData=model.jaw.pose.neck;
            int sideIndex=0;
            for (auto &eye:eyes) {
                auto &side=eye.side;
                auto &axis=report.at("face").at("ears").at(side).at("axis");
                axis=xyz(direction(triple(axis)));
                auto &cut=skullData.at(side+"SideCutCenter");
                V c=rigid(triple(cut.at("world")));
                cut["world"]=xyz(c);
                locate(cut,c);
                const char *suffix[]={"IrisCenter","IrisLeft","IrisRight","IrisTop","IrisBottom","UpperLidPeak","LowerLidLow","ClosedPoint","LidCrease"};
                for (int i=0;i<9;++i) pins.at(side+suffix[i])["world"]=xyz(eye.landmarks[i]);
                if (!neckData.heights.empty()) {
                    auto &line=neckData.curves[5+sideIndex].points;
                    pins.at(side+"NeckMuscleLine·NeckUpperSectionRing")["world"]=xyz(line.at(28));
                    pins.at(side+"NeckMuscleLine·MidNeckRing")["world"]=xyz(line.at(44));
                }
                ++sideIndex;
            }
            if (!neckData.heights.empty())
                pins.at("SternalNotch")["world"]=xyz(neckData.curves[5].points.back());
        }
        for (auto &[name,anchor]:pins.items()) {
            auto &form=anchor.at("form").get_ref<const string&>();
            if (form!="Neck" || (!anchor.value("estimated",false) && name!="SternalNotch")) {
                if (anchor.contains("radial")) anchor["radial"]=xyz(direction(triple(anchor.at("radial"))));
                for (auto k:{"world","reference","reference_world","surface_world"}) if (anchor.contains(k))
                    anchor[k]=xyz(placed(form,triple(anchor.at(k))));
            }
            locate(anchor,triple(anchor.at("world")));
        }
        for (auto &[name,m]:report.at("measurements").items()) {
            auto &pin=pins.at(name);
            m["from_world"]=pin.at("reference");m["to_world"]=pin.at("world");
            locate(m["start"],triple(m.at("from_world")));
            locate(m["end"],triple(m.at("to_world")));
        }
    }
    Json chord(const Eye &eye) const {
        auto &pins=report.at("anchors");
        auto point=[&](const char *name)->const Json & {return pins.at(eye.side+name).at("screen");};
        if (point("InnerCanthus").is_null() || point("OuterCanthus").is_null()) return nullptr;
        auto a=pair(point("InnerCanthus")),b=pair(point("OuterCanthus"));
        double dx=b.x-a.x,dy=b.y-a.y,span=std::hypot(dx,dy);
        if (span<eps) return nullptr;
        dx/=span;dy/=span;
        double sign=eye.side=="Right"?1.:-1.;
        double nx=dy*sign,ny=-dx*sign;
        V test=cam.local(rigid(eye.inner+eye.up*.01));
        auto up=test.z>=cam.nearZ && test.z<=cam.farZ ?cam.screen(test):Point{a.x,a.y-1.};
        if ((up.x-a.x)*nx+(up.y-a.y)*ny<0.) {nx=-nx;ny=-ny;}
        auto height=[&](const char *name)->Json {
            if (point(name).is_null()) return nullptr;
            auto q=pair(point(name));
            return (q.x-a.x)*nx+(q.y-a.y)*ny;
        };
        return {{"span_px",span},{"tilt_deg",std::atan2(-dy,sign*dx)/rad},
                {"upper_px",height("UpperLidPeak")},{"lower_px",height("LowerLidLow")},{"width",norm(eye.outer-eye.inner)}};
    }
    void eyeMetrics() {
        auto &face=report.at("face");
        auto &info=report.at("eyes");
        auto &fix=face.at("fixation");
        bool active=scene.contains("gaze") && scene.at("gaze").is_object();
        bool manual=active && scene.at("gaze").contains("target");
        bool finite=manual || (active && !cam.ortho);
        V target=manual?triple(scene.at("gaze").at("target")):cam.eye;
        fix["mode"]=manual?"target":active?"camera":"neutral";
        fix["target"]=finite?xyz(target):Json(nullptr);
        info["target"]=fix.at("target");
        for (auto &eye:eyes) {
            const auto &side=eye.side;
            auto &s=info.at("spheres").at(side);
            V c=rigid(eye.center),front=direction(eye.front),up=direction(eye.up);
            V axis=direction(eye.direction);
            V goal=finite?target-c:active?cam.forward*(-1.):front;
            fix.at("error")[side]=norm(axis-goal.unit());
            fix.at("miss")[side]=finite?Json(norm(goal-axis*std::max(0.,goal.dot(axis)))):Json(nullptr);
            s["center"]=xyz(c);
            s["pole"]=xyz(rigid(eye.landmarks[0]));
            s["axis"]=s.at("iris")["normal"]=xyz(axis);
            s["right"]=xyz(direction(eye.horizontal));s["up"]=xyz(direction(eye.verticalAxis));
            auto &o=face.at("openings").at(side);
            auto &grid=o.at("grid");
            grid["origin"]=xyz(c);
            grid["equator_normal"]=o["up"]=xyz(up);
            grid["meridian_normal"]=o["across"]=xyz(direction(eye.across));
            grid["front"]=o["front"]=xyz(front);
            V midpoint=rigid((eye.inner+eye.outer)*.5);
            V toward=cam.ortho?cam.forward*(-1.):(cam.eye-midpoint).unit();
            o["facing"]=o["head_front_cosine"]=toward.dot(front);
            o["pitch_deg"]=eye.pitchAngle/rad;
            o["openness"]=eye.amount;
            o["chord"]=chord(eye);
            if (!eye.open) o["edges"]=data.at("closed").at(side);
            for (int k=0;k<2;++k) {
                double t=eye.elevations[k];
                auto &p=o.at("planes").at(k?"LowerLid":"UpperLid");
                p["origin"]=xyz(c);
                p["normal"]=xyz(up*std::cos(t)-front*std::sin(t));
                p["angle_deg"]=t/rad;
                o.at("shift")[k?"LowerLidLow":"UpperLidPeak"]=eye.shifts[k];
                if (!k || eye.open) {
                    auto &e=o.at("edges").at(k+1);
                    auto ray=Eye::arc(eye.front,eye.up,t);
                    e["origin"]=xyz(c);
                    e["normal"]=xyz(direction(ray.cross(eye.outerRay).unit()*(side=="Right"?1.:-1.)));
                }
            }
        }
    }

    // Match the continuous lowest-point reading. The model's loft consists of
    // monotone cubic sections. Refine around the best sample six times.
    void outline() {
        const auto &s=data.at("shell");
        Neck profile;
        profile.heights=s.at("heights").get<vector<double>>();
        profile.rows=s.at("rows").get<vector<Neck::Section>>();
        profile.slopes=s.at("slopes").get<vector<Neck::Section>>();
        auto &levels=profile.heights;
        require(levels.size()>=3 && levels.size()<=256 && levels.size()==profile.rows.size() &&
                levels.size()==profile.slopes.size() && levels.front()==-1. && levels.back()==1.,
                "Invalid head outline");
        for (size_t i=1;i<levels.size();i++) require(levels[i]>levels[i-1],"Invalid head column height");
        V origin=triple(s.at("origin")),r=triple(s.at("radii")),normal=triple(s.at("normal"));
        auto &axes=s.at("axes");
        auto row=[&](int i){V v=triple(axes.at(i));return V{r.x*v.x,r.y*v.y,r.z*v.z};};
        Axes scaled{row(0),row(1),row(2)};
        double base=s.at("base"),center=s.at("center"),posterior=s.at("posterior");
        vector<double> heights=levels,angles;
        for (int i=-64;i<=64;++i) heights.push_back(i/64.);
        std::sort(heights.begin(),heights.end());
        heights.erase(std::unique(heights.begin(),heights.end()),heights.end());
        for (int j=0;j<128;++j) angles.push_back(j*(pi/64)-pi);
        double dy=1./64,da=pi/64,bestY=0,bestA=0,bottom=0;
        V hit{};
        for (int k=0;k<7;++k) {
            if (k) {
                heights.clear();angles.clear();
                for (int i=-8;i<=8;++i) {
                    heights.push_back(clamp(bestY+dy*(i/8.),-1.,1.));
                    angles.push_back(bestA+da*(i/8.));
                }
                dy*=.25;da*=.25;
            }
            vector<Point> circle;
            for (double t:angles) circle.push_back({std::sin(t),std::cos(t)});
            bool found=false;
            for (double y:heights) {
                auto v=profile.at(y);
                double t=clamp((y-base)/(center-base),0.,1.);
                double back=v[3]*(1.+(posterior-1.)*t*t*(3.-2.*t));
                for (size_t i=0;i<circle.size();++i) {
                    Point a=circle[i];
                    V p=origin+scaled.apply({v[0]+v[2]*a.x,y,v[1]+(a.y>=0?v[3]:back)*a.y});
                    if (jawMoved && (p-hinge).dot(normal)<0.) p=lower(p);
                    p=rigid(p);
                    V q=cam.local(p);
                    if (q.z<cam.nearZ || q.z>cam.farZ) continue;
                    double screen=cam.screen(q).y;
                    if (!found || screen>bottom) {
                        found=true;bottom=screen;bestY=y;bestA=angles[i];hit=p;
                    }
                }
            }
            if (!found) return;
        }
        auto &outline=report.at("face").at("outline");
        auto &shell=outline["shell_lowest"];
        shell["world"]=xyz(hit);
        locate(shell,hit);
        string source="Head.Section";
        auto &pins=report.at("anchors");
        for (auto &label:data.at("candidates")) {
            const auto &name=label.get_ref<const string&>();
            auto &pin=pins.at(name);
            auto suffix=[&](string tail) {
                return name.size()>=tail.size() && !name.compare(name.size()-tail.size(),tail.size(),tail);
            };
            if (pin.at("form")!="Head" || pin.value("detail",string())=="HairVolume" ||
                (!pin.at("surface").get<bool>() && !suffix("EarRoot")) || pin.at("screen").is_null()) continue;
            if (suffix("ClosedPoint") && (name==eyes.at(0).side+"ClosedPoint"?eyes.at(0):eyes.at(1)).open) continue;
            double y=pin.at("screen").at(1);
            if (y>bottom+eps) {bottom=y;hit=triple(pin.at("world"));source=name;}
        }
        auto &pin=pins["LowestFacePoint"];
        pin={{"form","Head"},{"surface",true},{"detail","HeadMetrics"},{"estimated",true},
             {"blocked_by",nullptr},{"world",xyz(hit)}};
        locate(pin,hit);
        outline["lowest"]="LowestFacePoint";
        outline["lowest_source"]=source;
    }
    void build() {
        locateForms();
        placePins();
        if (!eyes.empty()) eyeMetrics();
        if (data.contains("shell")) outline();
    }
    Json summary() const {
        if (eyes.empty()) return nullptr;
        auto &pins=report.at("anchors");
        auto &face=report.at("face");
        Json result;
        result["chin"]=pins.at("Chin").at("screen");
        auto &a=pins.at("LeftInnerCanthus").at("screen"),&b=pins.at("RightInnerCanthus").at("screen");
        result["inner_distance_px"]=a.is_null() || b.is_null()?Json(nullptr):
            Json(std::hypot(pair(a).x-pair(b).x,pair(a).y-pair(b).y));
        result["fixation"]=face.at("fixation");
        if (face.contains("outline")) {
            auto &item=result["outline"];
            item["base"]=pins.at("ChinBottom").at("screen");
            item["lowest"]=pins.contains("LowestFacePoint")?pins.at("LowestFacePoint").at("screen"):Json(nullptr);
            item["source"]=face.at("outline").value("lowest_source",Json(nullptr));
        }
        for (auto &eye:eyes) {
            auto &side=eye.side;
            auto &item=result["eyes"][side];
            auto &op=face.at("openings").at(side);
            for (auto k:{"chord","pitch_deg","openness","facing","depth_to_width","planes",
                        "corners","grid","edges","equator_heights"}) item[k]=op.at(k);
            item["iris"]=report.at("eyes").at("spheres").at(side).at("iris");
            item["ear"]=face.at("ears").at(side);
            item["nostril_blockers"]=pins.at(side+"Nostril").at("blocked_by");
            item["iris_bottom_blockers"]=pins.at(side+"IrisBottom").at("blocked_by");
            item["inner_blockers"]=pins.at(side+"InnerCanthus").at("blocked_by");
            item["outer_blockers"]=pins.at(side+"OuterCanthus").at("blocked_by");
            item["iris_blockers"]=pins.at(side+"IrisCenter").at("blocked_by");
            if (op.contains("visibility")) {
                item["visibility"]=op.at("visibility");
                item["exposed"]=op.at("exposed");
            }
            if (face.contains("nostrils")) item["nostril"]=face.at("nostrils").at(side);
            auto &r=pins.at(side+"EarRoot").at("screen");
            auto &e=report.at("cranium").at(side+"SideCutCenter").at("screen");
            item["ear_dy_px"]=r.is_null()||e.is_null()?Json(nullptr):Json(pair(r).y-pair(e).y);
        }
        return result;
    }
};
} // namespace lc::output
