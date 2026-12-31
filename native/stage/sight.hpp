#pragma once
#include "jaw.hpp"

namespace lc {
constexpr const char *modes[]={"full","dim_occluded","visible_only"};
inline int visibilityMode(const Json &state) {
    for (int i=0;i<3;++i) if (state.at("occlusion_mode")==modes[i]) return i;
    throw std::runtime_error("Unknown occlusion mode");
}
// Same ray test and sample locations as native/sight.pxi. A thin analytic
// surface description is shared by every camera, without allocating a depth
// image or a temporary array proportional to the number of rays.
struct Solid {
    string name;
    using Section=std::array<double,4>;
    struct Curve {
        double start,length;
        Section a,b,c,d;
    };
    vector<Curve> curves;
    V center,radii,half{1,1,1},origin,hinge,normal;
    Axes basis,axes,rows,undo;
    double rear=1,base=-1,span=1;
    enum Kind {Box, Cylinder, Ellipsoid, Loft} kind;
    bool skull=false,head=false,neck=false,posed=false;
    explicit Solid(const Json &body) {
        name=body.at("name").get<string>();
        auto &shape=body.at("kind");
        head=name=="Head";
        skull=head || name=="LeftEar" || name=="RightEar";
        neck=name=="Neck";
        center=triple(body.at("origin"));
        radii=triple(body.at("radii"));
        require(radii.x>eps && radii.y>eps && radii.z>eps,"Invalid occlusion radius");
        auto &m=body.at("rows");
        basis={triple(m.at(0)),triple(m.at(1)),triple(m.at(2))};
        if (shape=="box") kind=Box;
        else if (shape=="cylinder") kind=Cylinder;
        else if (shape=="ellipsoid") kind=Ellipsoid;
        else {
            require(shape=="loft","Unknown occlusion solid");
            kind=Loft;
            half=triple(body.at("half"));
            rear=body.at("rear");base=body.at("base");
            span=body.at("center").get<double>()-base;
            auto &ys=body.at("heights"),&data=body.at("values"),&slopes=body.at("slopes");
            require(span>0 && ys.size()>=2 && ys.size()<=512 && data.size()==ys.size() &&
                    slopes.size()==ys.size(),"Invalid occlusion outline");
            curves.reserve(ys.size()-1);
            for (size_t i=0;i+1<ys.size();++i) {
                auto &seg=curves.emplace_back();
                seg.start=ys.at(i);
                seg.length=ys.at(i+1).get<double>()-seg.start;
                require(seg.length>0,"Invalid occlusion section");
                for (int k=0;k<4;++k) {
                    double a=data.at(i).at(k),b=data.at(i+1).at(k);
                    double m=slopes.at(i).at(k).get<double>()*seg.length;
                    double n=slopes.at(i+1).at(k).get<double>()*seg.length;
                    seg.a[k]=a;seg.b[k]=m;
                    seg.c[k]=3*(b-a)-2*m-n;
                    seg.d[k]=2*(a-b)+m+n;
                }
            }
        }
    }
    void update(const HeadMotion &motion,const Axes &column,const Neck &n) {
        if (skull) {
            origin=motion.world(center);
            rows=motion.delta*basis;
        } else if (neck && !n.heights.empty()) {
            origin=motion.world(n.socket)+column.apply(center-n.socket);
            rows=column;
        } else {
            origin=center;
            rows=basis;
        }
        axes=rows.transpose();
        auto divide=[](V a,double r){return V{a.x/r,a.y/r,a.z/r};};
        axes={divide(axes.x,radii.x),divide(axes.y,radii.y),divide(axes.z,radii.z)};
    }
    Section at(double y) const {
        size_t lo=0,hi=curves.size();
        while (hi-lo>1) {
            size_t mid=(hi+lo)/2;
            if (y>curves[mid].start) lo=mid;
            else hi=mid;
        }
        const auto &s=curves[lo];
        double t=(y-s.start)/s.length;
        Section out;
        for (int k=0;k<4;++k) out[k]=s.a[k]+t*(s.b[k]+t*(s.c[k]+t*s.d[k]));
        return out;
    }
    double thickness(double y,double r) const {
        double t=clamp((y-base)/span,0.,1.);
        return r*(1.+(rear-1.)*t*t*(3.-2.*t));
    }
    static bool slab(double s,double v,double r,double &lo,double &hi) {
        if (std::abs(v)<eps) v=eps;
        double a=(-r-s)/v,b=(r-s)/v;
        lo=std::max(lo,std::min(a,b));hi=std::min(hi,std::max(a,b));
        return lo<hi;
    }
    bool intersect(V start,V end,V plane) const {
        V ray=end-start,o=axes.apply(start-origin),d=axes.apply(ray);
        double lo=0,hi=1.-1.e-7;
        if (!slab(o.x,d.x,half.x,lo,hi) || !slab(o.y,d.y,half.y,lo,hi) ||
            !slab(o.z,d.z,half.z,lo,hi)) return false;
        if (posed) {
            double value=(start-hinge).dot(plane),slope=ray.dot(plane);
            if (slope>eps) lo=std::max(lo,-value/slope);
            else if (slope<-eps) hi=std::min(hi,-value/slope);
            else if (value<0) return false;
            if (lo>=hi) return false;
        }
        if (kind==Box) return true;
        if (kind!=Loft) {
            if (kind==Cylinder) o.y=d.y=0;
            V p=o+d*clamp(-o.dot(d)/std::max(eps,d.dot(d)),lo,hi);
            return p.dot(p)<1.-1.e-8;
        }
        for (int i=0;i<=32;++i) {
            V p=o+d*(lo+(hi-lo)*(i/32.));
            auto s=at(clamp(p.y,-1.,1.));
            if (p.z<s[1] && rear!=1.) s[3]=thickness(p.y,s[3]);
            double x=(p.x-s[0])/std::max(eps,s[2]),z=(p.z-s[1])/std::max(eps,s[3]);
            if (x*x+z*z<1.-1.e-6) return true;
        }
        return false;
    }
    bool blocks(V a,V b) const {
        if (intersect(a,b,normal)) return true;
        if (!posed) return false;
        return intersect(hinge+undo.apply(a-hinge),hinge+undo.apply(b-hinge),normal*(-1.));
    }
    V skin(V p,bool relief=true) const {
        V q=rows.transpose().apply(p-origin);
        double x=q.x/radii.x,y=q.y/radii.y,z=q.z/radii.z;
        if (std::abs(y)<1.) {
            auto s=at(y);
            if (std::abs(x-s[0])<s[2]) {
                double u=(x-s[0])/std::max(eps,s[2]);
                double wall=s[1]+s[3]*std::sqrt(std::max(0.,1.-u*u));
                z=relief?std::max(z,wall):wall;
            }
        }
        return origin+rows.apply({x*radii.x,y*radii.y,z*radii.z});
    }
    bool bridge(V start,V end) const {
        V a=axes.apply(start-origin),b=axes.apply(end-origin);
        double dx=b.x-a.x;
        if (std::abs(dx)<=eps) return false;
        double t=-a.x/dx;
        if (t<=eps || t>=1.-eps) return false;
        V p=a+(b-a)*t;
        if (std::abs(p.y)>=1.) return false;
        auto s=at(p.y);
        if (p.z<s[1]) s[3]=thickness(p.y,s[3]);
        double x=s[0]/std::max(eps,s[2]),z=(p.z-s[1])/std::max(eps,s[3]);
        if (x*x+z*z>=1.-eps) return false;
        return !posed || (start+(end-start)*t-hinge).dot(normal)>=0.;
    }
};

struct Visibility {
    vector<Solid> bodies;
    V pivot,normal;
    bool jaw=false;
    void load(const wstring &path) {decode(readJson(path));}
    void decode(const Json &spec) {
        const auto &objects=spec.at("bodies");
        require(objects.is_array() && !objects.empty() && objects.size()<256,"Invalid occlusion solid");
        vector<Solid> result;
        for (auto &body:objects) result.emplace_back(body);
        auto &hinge=spec.at("jaw");
        jaw=!hinge.is_null();
        if (jaw) {pivot=triple(hinge.at("pivot"));normal=triple(hinge.at("normal"));}
        bodies.swap(result);
    }
    void adjust(const HeadMotion &motion,const Json &pose,const Neck &n,double opening) {
        auto column=Axes::joint(pose,"Neck");
        for (auto &body:bodies) {
            body.update(motion,column,n);
            body.posed=body.head && jaw && opening!=0.;
            if (!body.posed) continue;
            body.hinge=motion.world(pivot);
            body.normal=motion.delta.apply(normal);
            body.undo=body.rows*Axes::rotation({-opening,0,0})*body.rows.transpose();
        }
    }
    static V ray(const Camera &cam,V target) {
        V delta=target-cam.eye;
        double z=cam.forward.dot(delta);
        if (cam.ortho) return target-cam.forward*(z-cam.nearZ);
        return cam.eye+delta*(cam.nearZ/std::max(z,cam.nearZ));
    }
    bool hidden(const Camera &cam,V p,bool eye) const {
        auto start=ray(cam,p);
        for (auto &body:bodies) {
            if (eye && body.head && body.kind==Solid::Loft) {
                auto surface=body.skin(p);
                if (body.blocks(ray(cam,surface),surface) || body.bridge(start,p)) return true;
            } else if (body.blocks(start,p)) return true;
        }
        return false;
    }
    template<typename Emit>
    void runs(const Camera &cam,const V *path,int count,const string &pen,const HeadMotion *motion,
              bool visibleOnly,Emit emit) const {
        bool eye=pen=="EyeGrid" || pen=="IrisCap" || pen=="EyeOpening";
        auto test=[&](int k) {return hidden(cam,motion?motion->world(path[k]):path[k],eye);};
        int start=0;
        bool dim=test(0);
        for (int i=1;i<count;++i) {
            bool next=test(i);
            if (next!=dim) {
                if (!dim || !visibleOnly) emit(start,i+1,dim);
                start=i;dim=next;
            }
        }
        if (start+1<count && (!dim || !visibleOnly)) emit(start,count,dim);
    }
};
} // namespace lc
