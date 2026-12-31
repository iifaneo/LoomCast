#pragma once
#include "positions.hpp"

namespace lc::output {
// Landmark and exposure diagnostics use the same sampling grids as the
// reference renderer. Accumulate weighted samples in place, one eye at a time.
struct Measurements {
    Report &src;
    Visibility &sight;
    const Camera &cam;
    Json &pins;
    const Solid *skull=nullptr;
    struct Triangle {
        V a,ab,ac;
        bool hit(V from,V ray) const {
            V p=ray.cross(ac);
            double det=p.dot(ab);
            if (std::abs(det)<=1.e-12) return false;
            V offset=from-a;
            double inv=1./det,u=offset.dot(p)*inv;
            if (u< -eps) return false;
            V q=offset.cross(ab);
            double v=ray.dot(q)*inv;
            if (v< -eps || u+v>1.+eps) return false;
            double t=q.dot(ac)*inv;
            return t>eps && t<1.-1.e-5;
        }
    };
    vector<Triangle> triangles;
    Measurements(Report &r):src(r),sight(r.model.sight),cam(r.cam),pins(r.report.at("anchors")) {}
    V point(const string &key) const {return triple(pins.at(key).at("world"));}
    Point screen(V p) const {
        auto v=cam.local(p);
        v.z=std::max(v.z,cam.nearZ);
        return cam.screen(v);
    }
    bool inside(V p) const {
        auto v=cam.local(p);
        if (v.z<cam.nearZ || v.z>cam.farZ) return false;
        Point q=cam.screen(v);
        return q.x>=0 && q.x<cam.w && q.y>=0 && q.y<cam.h;
    }
    V toward(V p) const {return cam.ortho?cam.forward*(-1.):cam.eye-p;}
    bool nose(V p) const {
        V a=sight.ray(cam,p),d=p-a;
        for (const auto &t:triangles) if (t.hit(a,d)) return true;
        return false;
    }
    static bool has(const Json &list,const Json &name) {return std::find(list.begin(),list.end(),name)!=list.end();}
    void landmarks() {
        bool joints=src.report.contains("joints") && !src.report.at("joints").empty();
        for (auto &a:pins) a["blocked_by"]=Json::array();
        for (const auto &body:sight.bodies) {
            if (body.head) skull=&body;
            for (auto &[key,a]:pins.items()) {
                if (!a.at("in_frame").get<bool>()) continue;
                auto &name=body.name;
                bool surface=a.at("surface"),own=a.at("form")==name;
                if (!surface && (own || (joints && key==name+"Root") ||
                        (src.report.contains("neck") && name=="Neck" && key=="HeadRoot"))) continue;
                V end=triple(a.at("world")),start=sight.ray(cam,end);
                bool hit;
                if (body.head && (a.value("detail",string())=="Eyelids" || a.value("attachment",string())=="Eyeball")) {
                    V skin=body.skin(end);
                    hit=body.blocks(sight.ray(cam,skin),skin) || body.bridge(start,end);
                } else hit=body.blocks(start,end);
                if (hit) a.at("blocked_by").push_back(name);
            }
        }
        for (auto &a:pins) if (a.contains("chord") && a.at("in_frame").get<bool>()) {
            auto &list=a.at("blocked_by"),&owner=a.at("form");
            auto i=std::find(list.begin(),list.end(),owner);
            if (i==list.end()) continue;
            bool clear=true;
            for (auto &key:a.at("chord")) {
                auto &pin=pins.at(key.get_ref<const string&>());
                if (!pin.at("in_frame").get<bool>() || has(pin.at("blocked_by"),owner)) clear=false;
            }
            if (clear) list.erase(i);
        }
    }
    void wedge() {
        auto add=[&](V a,V b,V c) {triangles.push_back({a,b-a,c-a});};
        for (string s:{"Left","Right"}) {
            V root=point("NoseRoot"),tip=point("NoseTip"),bend=point("NasalBreak"),foot=point("Subnasale"),
                base=point("NoseBase"),a=point(s+"NoseRootSide"),b=point(s+"NoseBridgeSide"),
                c=point(s+"NoseWingRoot"),d=point(s+"NoseWing");
            add(root,a,b);add(root,b,bend);add(bend,b,tip);add(tip,b,c);
            add(tip,c,d);add(tip,d,foot);add(foot,d,base);
            V edge[]={root,a,b,c,d,base};
            for (int i=0;i<5;++i) {
                V u=skull->skin(edge[i],false),v=skull->skin(edge[i+1],false);
                add(edge[i],edge[i+1],u);add(edge[i+1],v,u);
            }
        }
        for (auto &[name,p]:pins.items()) {
            if (p.at("form")!="Head" || !p.at("in_frame").get<bool>()) continue;
            if (!p.at("surface").get<bool>() && (!p.contains("eye") || name==p.at("eye").get<string>()+"EyeballCenter")) continue;
            if (nose(triple(p.at("world")))) p.at("blocked_by").push_back("NoseWedge");
        }
    }
    void ear(const string &side) {
        auto &head=*skull;
        auto &r=head.radii;
        auto &root=pins.at(side+"EarRoot");
        V q=head.rows.transpose().apply(triple(root.at("world"))-head.origin);
        double x=q.x/r.x,y=q.y/r.y,z=q.z/r.z;
        auto s=head.at(clamp(y,-1.,1.));
        double v=(z-s[1])/std::max(eps,z<s[1]?head.thickness(y,s[3]):s[3]);
        double limit=s[2]*std::sqrt(std::max(0.,1.-v*v)),sign=side=="Left"?-1.:1.;
        double edge=s[0]+sign*std::max(sign*(x-s[0]),limit);
        V p=head.origin+head.rows.apply({edge*r.x,y*r.y,z*r.z});
        auto &blocked=root.at("blocked_by");
        if (head.blocks(sight.ray(cam,p),p) && !has(blocked,"Head")) blocked.push_back("Head");
    }
    void nostril(const string &side) {
        if (!pins.contains("Columella")) return;
        auto &pin=pins.at(side+"Nostril");
        V center=triple(pin.at("world")),wing=point(side+"NoseWing"),root=point(side+"NoseWingRoot");
        V foot=point("Subnasale"),base=point("NoseBase"),column=point("Columella");
        V across=(wing-foot).unit();
        V normal=across.cross((wing-root).unit()+(column-base).unit()).unit();
        if (normal.dot(skull->rows.transpose().y)>0.) normal=normal*(-1.);
        double cos=normal.dot(toward(center).unit());
        double u=std::min(norm(foot-center),norm(wing-center))*.5;
        double v=std::min(norm(base-column),norm(root-wing))*.25;
        int count=0;
        for (int j=0;j<6;++j) for (int i=0;i<20;++i) {
            double r=std::sqrt((j+.5)/6.),a=i*pi/10.;
            V p=center+across*(r*std::cos(a)*u)+normal.cross(across)*(r*std::sin(a)*v);
            if (inside(p) && !nose(p) && !sight.hidden(cam,p,false)) ++count;
        }
        double clear=count/120.;
        auto &list=pin.at("blocked_by");
        src.report.at("face")["nostrils"][side]={{"anchor",side+"Nostril"},{"normal",xyz(normal)},{"facing",cos},
            {"pin_clear",pin.at("in_frame").get<bool>() && list.empty()},{"clear_fraction",clear},
            {"exposure",std::max(0.,cos)*clear},{"estimated",true}};
        if (cos<=eps) list.push_back("NoseBaseBack");
        else if (!count && list.empty()) list.push_back("NoseBaseOcclusion");
    }

    struct Aperture {
        Measurements &m;
        Eye &eye;
        V center,front,across,up,inner,outer,axis,right,vertical;
        V rays[2],normals[2];
        double sign,radius,iris;
        Point medial,edges[2];
        Aperture(Measurements &measure,Eye &e):m(measure),eye(e) {
            auto &src=m.src;
            sign=e.side=="Left"?-1.:1.;
            auto &spec=src.data.at("attachment");
            auto axes=src.frame.basis.transpose();
            front=axes.z;across=axes.x*sign;up=axes.y;
            src.frame.attach(spec,e.side,center,radius,outer);
            inner=src.frame.point(spec,e.side+"InnerCanthus");
            iris=radius*spec.at("iris").get<double>();
            axis=front;
            if (src.scene.contains("gaze")) {
                auto &g=src.scene.at("gaze");
                if (g.contains("target")) axis=preciseUnit(triple(g.at("target"))-center);
                else axis=m.cam.ortho?m.cam.forward*(-1.):preciseUnit(m.cam.eye-center);
            }
            right=up.cross(axis);
            if (right.dot(right)<1.e-10) right=front.cross(axis);
            right=preciseUnit(right);
            vertical=preciseUnit(axis.cross(right));
            const char *marks[]={"IrisCenter","IrisLeft","IrisRight","IrisTop","IrisBottom"};
            for (int i=0;i<5;++i) {
                double u=i==1?-iris:i==2?iris:0.,v=i==3?iris:i==4?-iris:0.;
                double z=std::sqrt(std::max(0.,radius*radius-(u*u+v*v)));
                auto &pin=m.pins.at(e.side+marks[i]);
                pin["world"]=xyz(center+axis*z+right*u+vertical*v);
            }
            medial=m.screen(inner);
            for (int i=0;i<2;++i) {
                rays[i]=Eye::arc(front,up,e.elevations[i]);
                normals[i]=rays[i].cross(outer).unit()*sign;
                edges[i]=m.screen(center+rays[i]*radius);
            }
        }
        bool contains(V p) const {
            if (!eye.open) return false;
            V q=p-center;
            q={q.x/radius,q.y/radius,q.z/radius};
            if (q.dot(front)< -eps) return false;
            // NumPy's matrix-vector test is a scalar three-term sum, unlike
            // the fused matrix-matrix product for projecting whole curves.
            double offset=q.dot(across);
            if (offset>=0.) return q.dot(normals[0])<=eps && q.dot(normals[1])>=-eps;
            Point xy=m.screen(p);
            auto side=[&](Point a) {return sign*((a.x-medial.x)*(xy.y-medial.y)-(a.y-medial.y)*(xy.x-medial.x));};
            return side(edges[0])>=-eps && side(edges[1])<=eps;
        }
        bool facing(V p) const {return (p-center).dot(m.toward(p))>0.;}
        bool innerVisible(V p) const {
            V q=p-center,sight=m.toward(p);
            double d=q.dot(sight);
            return d>0. || q.dot(q)-d*d/std::max(sight.dot(sight),eps)>radius*radius;
        }
        bool obstructed(V p) const {return m.sight.hidden(m.cam,p,true);}
        bool visible(V p) const {return m.inside(p) && facing(p) && contains(p) && !m.nose(p) && !obstructed(p);}
        double weight(V p) const {
            auto &cam=m.cam;
            auto sight=m.toward(p);
            double value=std::max(0.,(p-center).dot(sight));
            if (cam.ortho) return value;
            double z=std::max(cam.nearZ,-sight.dot(cam.forward));
            value/=z*z*z;
            if (cam.fisheye) {
                double t=std::atan2(std::hypot(sight.dot(cam.side),sight.dot(cam.up)),z);
                if (t>eps) value*=t/std::tan(t)*std::cos(t)*std::cos(t);
            }
            return value;
        }
        Json exposure() const {
            double sum=0,seen=0;
            for (int j=0;j<16;++j) for (int k=0;k<40;++k) {
                double angle=(k+j*.381966)*2*pi/40,r=std::sqrt((j+.5)/16.);
                double u=r*std::cos(angle)*iris,v=r*std::sin(angle)*iris;
                V p=center+axis*std::sqrt(std::max(0.,radius*radius-(u*u+v*v)))+right*u+vertical*v;
                double w=weight(p)/(p-center).dot(axis);
                sum+=w;
                if (visible(p)) seen+=w;
            }
            return sum>eps?Json(seen/sum):Json(nullptr);
        }
        void sclera(Json &upper,Json &lower) const {
            double white[2]{},sum=0;
            for (int j=0;j<80;++j) {
                V f=Eye::arc(front,up,((j+.5)/80.-.5)*pi);
                for (int i=0;i<80;++i) {
                    double x=(i+.5)/40.-1.;
                    V p=center+(across*x+f*std::sqrt(std::max(0.,1.-x*x)))*radius;
                    if (!visible(p)) continue;
                    V q=p-center;
                    double u=q.dot(right),v=q.dot(vertical),w=weight(p);
                    sum+=w;
                    if (std::abs(u)<iris && (u*u+v*v>iris*iris || q.dot(axis)<=0.) && v)
                        white[v>0?0:1]+=w;
                }
            }
            if (sum>eps) {upper=white[0]/sum;lower=white[1]/sum;}
        }
        void measure() {
            bool exposed=false;
            int noseCount=0,clearCount=0;
            for (int j=0;j<3;++j) {
                V ray=j==1?Eye::arc(front,up,(eye.elevations[0]+eye.elevations[1])*.5):rays[j/2];
                V apex=center+ray*radius;
                for (int i=0;i<=64;++i) {
                    V p=i<=32?lerp(inner,apex,i/32.):center+lerp(ray,outer,(i-32)/32.).unit()*radius;
                    bool nose=m.nose(p),clear=(i<32?innerVisible(p):facing(p)) && !nose && !obstructed(p);
                    exposed|=clear;
                    if (j==1) {
                        int count=i==0 || i==64?1:2;
                        if (nose) noseCount+=count;
                        if (clear) clearCount+=count;
                    }
                }
            }
            Json area=0.,upper=nullptr,lower=nullptr;
            if (eye.open && exposed) {area=exposure();sclera(upper,lower);}
            auto &info=m.src.report.at("face").at("openings").at(eye.side);
            info["exposed"]=exposed;
            info["visibility"]={{"iris",area},{"sclera_upper",upper},{"sclera_lower",lower},
                                {"nose_on_axis",noseCount/128.},{"clear_axis",clearCount/128.}};
            auto &side=eye.side;
            if (!innerVisible(inner)) m.pins.at(side+"InnerCanthus").at("blocked_by").push_back("Eyeball");
            for (auto key:{"OuterCanthus","ClosedPoint","UpperLidPeak","LowerLidLow"})
                if (!facing(m.point(side+key))) m.pins.at(side+key).at("blocked_by").push_back("EyeballBack");
            for (auto &[key,pin]:m.pins.items()) if (pin.value("eye",string())==side && key!=side+"EyeballCenter") {
                auto &list=pin.at("blocked_by");
                V p=triple(pin.at("world"));
                if (list.empty() && obstructed(p)) list.push_back("SocketOcclusion");
                if (!facing(p)) list.push_back("EyeballBack");
                if (!eye.open) list.push_back("ClosedEye");
                else if (!contains(p) || pin.at("screen").is_null()) list.push_back("Eyelids");
            }
        }
    };
    void measure() {
        landmarks();
        if (src.eyes.empty()) return;
        require(skull && skull->kind==Solid::Loft,"Missing head visibility data");
        wedge();
        for (auto &eye:src.eyes) {
            ear(eye.side);
            nostril(eye.side);
            Aperture(*this,eye).measure();
        }
    }
};
} // namespace lc::output
