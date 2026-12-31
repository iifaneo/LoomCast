#pragma once
#include "bounded_fit.hpp"
#include "trial_records.hpp"

namespace lc::calibration {
using Triple=BoundedFit::Step;
// The head profile, radii and jaw hinge are the actual print data, not a
// linear approximation of how a landmark might move in image coordinates.
inline const Solid &cranium(const Visibility &sight) {
    for (auto &s:sight.bodies) if (s.head && !s.curves.empty()) return s;
    throw std::runtime_error("Missing head section");
}
struct Feature {
    bool jaw;
    V corner,tip,brow;
    explicit Feature(const Json &nodes,bool hinge):jaw(hinge),corner(triple(nodes.at("Head.JawAngle"))),
        tip(triple(nodes.at("Head.NoseTip"))),brow(triple(nodes.at("Head.Glabella"))) {}
    Feature changed(Triple step,Triple span) const {
        Feature result=*this;
        if (jaw) result.corner=corner+V{step[0]*span[0],step[1]*span[1],step[2]*span[2]};
        else {
            result.tip.z+=step[0]*span[0];
            result.brow.y+=step[1]*span[1];
        }
        return result;
    }
    static V surface(const Solid &body,double angle,double y) {
        auto s=body.at(y);
        double c=std::cos(angle);
        if (c<0 && body.rear!=1.) s[3]=body.thickness(y,s[3]);
        return {(s[0]+s[2]*std::sin(angle))*body.radii.x,body.radii.y*y,
                (s[1]+s[3]*c)*body.radii.z};
    }
    V local(const Solid &body,int k,double radius) const {
        if (!jaw) {
            V p=k?brow:tip;
            return surface(body,0.,p.y)+V{0.,0.,radius*p.z};
        }
        double angle=(k?corner.x:-corner.x)*rad;
        V xyz=surface(body,angle,corner.y);
        if (corner.z==0.) return xyz;
        double y=clamp(corner.y,-.99999,.99999);
        V dx=surface(body,angle+1.e-4,y)-surface(body,angle-1.e-4,y);
        V dy=surface(body,angle,y+1.e-5)-surface(body,angle,y-1.e-5);
        auto unit=output::preciseUnit;
        return xyz+unit(unit(dx).cross(unit(dy)))*corner.z;
    }
    string name(int k) const {
        if (jaw) return k?"RightJawAngle":"LeftJawAngle";
        return k?"Glabella":"NoseTip";
    }
    Ordered changes(const Json &nodes,const Ordered &adjust) const {
        Ordered records=Ordered::object();
        auto set=[&](const string &key,V value) {
            const auto &old=nodes.at(key);
            auto fresh=output::xyz(value);
            if (old!=fresh) records[key]={{"before",old},{"after",fresh}};
        };
        if (jaw) set("Head.JawAngle",corner);
        else for (auto &[component,value]:adjust.items()) {
            if (component=="Head.NoseTip[2]") set("Head.NoseTip",tip);
            else set("Head.Glabella",brow);
        }
        return records;
    }
};

inline bool nearPoint(V a,V b) {return (a-b).dot(a-b)<1.e-20;}

// Only materialize the observations, visibility bodies and camera for a
// finite-difference trial. Independent points still contribute to the cost.
struct SampleView {
    struct Pin {int index;Point target;double sigma;V original;bool surface;};
    using Triangle=output::Measurements::Triangle;
    Camera camera;
    output::HeadFrame frame;
    Visibility sight;
    vector<Triangle> wedge;
    double radius;
    V hinge,tip;
    Axes joint;
    vector<Pin> pins;
    SampleView(const output::Report &report,const output::Measurements &m):
        camera(report.cam),frame(report.frame),sight(m.sight),wedge(m.triangles),
        radius(m.pins.at("NoseTip").at("unit")),hinge(triple(report.report.at("joints").at("Jaw").at("pivot"))),
        tip(m.point("NoseTip")),joint(output::exactProduct(frame.basis,Axes::rotation({report.angle,0.,0.}))) {}
    V placed(const Feature &f,int k) const {
        auto &head=cranium(sight);
        V p=frame.world(f.local(head,k,radius));
        if (f.jaw && head.posed)
            p=hinge+output::exactApply(joint,output::exactApply(frame.basis.transpose(),p-hinge));
        return p;
    }
    bool trial(const Feature &f,BoundedFit::Residual &r) const {
        if (std::abs(f.corner.y)>1. || std::abs(f.brow.y)>1.) return false;
        V updated[]={placed(f,0),placed(f,1)};
        auto change=[&](V v){return !f.jaw && nearPoint(v,tip)?updated[0]:v;};
        for (const auto &sample:pins) {
            V world=sample.index<0?sample.original:updated[sample.index];
            auto p=output::preciseLocal(camera,world);
            if (p.z<camera.nearZ || p.z>camera.farZ) return false;
            auto screen=camera.screen(p);
            if (screen.x<0 || screen.y<0 || screen.x>=camera.w || screen.y>=camera.h) return false;
            V origin=sight.ray(camera,world);
            if (sample.index>=0)
                for (auto &body:sight.bodies) if (body.blocks(origin,world)) return false;
            if (sample.surface && (!f.jaw || sample.index>=0)) for (auto &t:wedge) {
                auto a=change(t.a);
                Triangle other{a,change(t.a+t.ab)-a,change(t.a+t.ac)-a};
                if (other.hit(origin,world-origin)) return false;
            }
            r.push_back((screen.x-sample.target.x)/sample.sigma);
            r.push_back((screen.y-sample.target.y)/sample.sigma);
        }
        return true;
    }
};

struct Capture final:Inspection {
    Json dna;
    string original;
    bool jaw;
    TrialRecords records;
    vector<SampleView> samples;
    explicit Capture(bool hinge):jaw(hinge) {}
    void observe(output::Report &source,const output::Measurements &m,const Ordered &points) override {
        if (dna.is_null()) {
            dna=source.data.at("dna");
            original=source.data.at("fingerprint");
        }
        auto &used=records.used.emplace_back();
        auto &hair=records.hair.emplace_back();
        auto &sample=samples.emplace_back(source,m);
        Feature f(dna.at("nodes"),jaw);
        for (int k=0;k<2;++k)
            require(nearPoint(sample.placed(f,k),m.point(f.name(k))),"Head parameters do not match the pose");
        for (auto &[name,entry]:points.items()) {
            if (entry.at("group")!="observed" || !entry.at("excluded_before").is_null()) continue;
            if (source.report.at("cranium").at("hair").contains(name)) {
                hair.push_back(name);
                continue;
            }
            auto &a=m.pins.at(name);
            if (a.contains("eye")) continue;
            int i=name==f.name(0)?0:name==f.name(1)?1:-1;
            double sigma=entry.at("sigma");
            require(sigma>0.,"Measurement uncertainty must be positive");
            sample.pins.push_back({i,output::pair(entry.at("target")),sigma,m.point(name),
                                   a.at("surface")==true && a.at("form")=="Head"});
            used.push_back(name);
        }
    }
};

struct Deform final:Inspection {
    struct Delta { V before,after; };
    vector<Delta> moves;
    Feature feature;
    explicit Deform(Feature next):feature(next) {}
    void prepare(output::Report &src) override {
        auto &head=cranium(src.model.sight);
        auto &pins=src.report.at("anchors");
        auto point=[&](const string &key){return triple(pins.at(key).at("world"));};
        moves.clear();
        // Print records and guide control points live in the neutral head
        // frame. Let the normal hinge, pose and camera logic act afterwards.
        V brow=point("Glabella");
        const double radius=pins.at("NoseTip").at("unit");
        for (int k=0;k<2;++k) {
            string name=feature.name(k);
            V a=point(name);
            V b=head.center+output::exactApply(head.basis,feature.local(head,k,radius));
            moves.push_back({a,b});
            pins.at(name).at("world")=output::xyz(b);
            if (feature.jaw) {
                string side=k?"Right":"Left",chord=side+"CheekSplit";
                V mid=point(chord),c=point(side+"ChinCorner"),d=c-a;
                double ratio=(mid-a).dot(d)/d.dot(d);
                require(ratio>0. && ratio<1. && nearPoint(lerp(a,c,ratio),mid),"Invalid cheek boundary");
                auto next=lerp(b,c,ratio);
                moves.push_back({mid,next});
                pins.at(chord).at("world")=output::xyz(next);
            }
        }
        if (!feature.jaw) {
            double half=output::distance(point("LeftBrowStart")-point("RightBrowStart"))*.5;
            auto axes=head.basis.transpose();
            auto span=[&](V p){return std::min(half,std::abs(axes.apply(p-point("NoseRoot")).y));};
            V now=point("Glabella");
            for (auto axis:{axes.x,axes.y}) for (double sign:{-1.,1.})
                moves.push_back({brow+axis*(span(brow)*sign),now+axis*(span(now)*sign)});
        }
    }
    void amend(vector<V> &points) const {
        if (points.empty() || (points.size()-1)%24) return;
        // Each surface-plane edge is a straight segment sampled 24 times.
        // Curves of the same length are left intact unless a vertex matched.
        for (size_t j=0;j<points.size();j+=24) for (const auto &m:moves) {
            if (!nearPoint(points[j],m.before)) continue;
            points[j]=m.after;
            if (j) for (int i=1;i<24;++i) points[j-24+i]=lerp(points[j-24],points[j],i/24.);
            if (j+24<points.size()) for (int i=1;i<24;++i) points[j+i]=lerp(points[j],points[j+24],i/24.);
            break;
        }
    }
    std::unique_ptr<Calibration::TrialPreview> preview(const wstring &root,const Json &state) {
        Stage stage;
        require(stage.catalogFor(root,state) && stage.model.bindSight(),"Full trial preview required");
        stage.state=state;
        {
            output::Report src(stage);
            prepare(src);
            for (auto &guide:stage.model.guides) amend(guide.points);
            if (src.jawMoved) {
                for (auto &m:moves) {m.before=src.lower(m.before);m.after=src.lower(m.after);}
                for (auto &block:stage.model.jaw.blocks) for (auto &curve:block.curves)
                    amend(curve.guide.points);
            }
        }
        auto candidate=std::make_unique<Calibration::TrialPreview>();
        candidate->model=std::move(stage.model);
        candidate->scene=state.at("scene");
        candidate->dna=state.at("dna").get<string>();
        return candidate;
    }
};
} // namespace lc::calibration
