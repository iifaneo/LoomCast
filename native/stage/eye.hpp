#pragma once
#include "camera.hpp"

namespace lc {
inline V triple(const Json &value) {
    require(value.is_array() && value.size()==3,"Invalid gaze direction");
    for (auto &d:value) require(d.is_number() && std::abs(d.get<double>())<1e15,"Invalid gaze coordinates");
    return {value[0],value[1],value[2]};
}

// Counterpart of native/eyes.pxi. Curve indices are checked on load.
// The rigid orbital frame, corner solve and neutral angles are shared by
// every frame. The eyelid heights and iris rotate as the camera moves.
struct Eye {
    string side;
    V center,across,up,front,inner,outer,outerRay,crease;
    double radius,iris,openness;
    std::array<double,3> angles{};
    std::array<double,2> gain{};
    std::array<int,9> strokes{};
    int ring=-1, equator=-1;
    bool open=true;
    std::array<V,9> landmarks{};
    V direction{},horizontal{},verticalAxis{};
    double pitchAngle=0,amount=1;
    std::array<double,2> elevations{},shifts{};
    static V arc(V a,V b,double t) {return a*std::cos(t)+b*std::sin(t);}
    Eye(const Json &s,const vector<Guide> &guides) {
        side=s.at("side").get<string>();
        require(side=="Left" || side=="Right","Invalid eye direction");
        center=triple(s.at("center"));across=triple(s.at("across"));up=triple(s.at("up"));
        front=triple(s.at("front"));inner=triple(s.at("inner"));outer=triple(s.at("outer"));
        outerRay=triple(s.at("outer_ray"));crease=triple(s.at("crease"));
        radius=s.at("radius");iris=s.at("iris");openness=s.at("openness");
        require(radius>0 && radius<1e9 && iris>=0 && iris<=radius && openness>=0 && openness<=1,
                "Invalid eye size");
        for (auto [name,n]:{std::pair{"angles",3},{"gain",2},{"strokes",9}})
            require(s.at(name).is_array() && s.at(name).size()==size_t(n),"Invalid eyelid record length");
        angles=s.at("angles").get<std::array<double,3>>();
        gain=s.at("gain").get<std::array<double,2>>();
        require(angles[1]>-pi/2 && angles[1]<angles[2] && angles[2]<angles[0] &&
                angles[0]<pi/2 && gain[0]>=0 && gain[0]<=1 && gain[1]>=0 && gain[1]<=1,"Invalid eyelid parameters");
        const int sizes[]={97,2,0,25,2,33,25,2,33};
        auto index=[&](const char *key,int kind,int n) {
            auto &i=s.at(key);
            require(i.is_number_integer() && i>=-1 && i<int(guides.size()),"Invalid eyeball index");
            int id=i.get<int>();
            if (id>=0) {
                auto r=guides[id].record;
                require(r.kind==kind && r.count==unsigned(n),"Invalid eye stroke");
            }
            return id;
        };
        ring=index("ring",4,2);
        equator=index("equator",0,129);
        for (int k=0;k<9;k++) {
            auto load=[&](const char *name) {
                auto &v=s.at(name).at(k);
                require(v.is_number_integer() && v>=-1 && v<int(guides.size()),"Invalid gaze index");
                return v.get<int>();
            };
            strokes[k]=load("strokes");
            if (strokes[k]>=0) {
                auto &r=guides.at(strokes[k]).record;
                require(!r.kind && (k==2 ? r.count>=129 && r.count<=131 : r.count==unsigned(sizes[k])),
                        "Invalid gaze curve");
            }
        }
    }
    bool validTarget(V t) const {
        V d=t-center;
        return d.dot(front)>0 && d.dot(d)>radius*radius;
    }
    bool supports(double open) const {
        if ((open==0.)==(openness==0.)) return true;
        if (!openness) return false;
        for (int k=6;k<9;++k) if (strokes[k]<0 || strokes[k]==strokes[k-3]) return false;
        return true;
    }
    void update(vector<Guide> &guides,const Camera &cam,const Json &scene) {
        if (ring>=0) {
            auto &pts=guides[ring].points;
            pts[0]=center;
            pts[1].x=radius;
        }
        if (equator>=0) {
            auto &pts=guides[equator].points;
            for (int i=0;i<=128;++i)
                pts[i]=center+arc(front,across,rounded(-pi+i*(pi/64),1e14))*radius;
        }
        const auto *gaze=scene.contains("gaze") && scene.at("gaze").is_object()?&scene.at("gaze"):nullptr;
        V aim=front;
        if (gaze) {
            V d=gaze->contains("target") ? triple(gaze->at("target"))-center :
                cam.ortho ? cam.forward*(-1.) : cam.eye-center;
            if (d.dot(d)>eps*eps) aim=d.unit();
        }
        auto right=up.cross(aim);
        if (right.dot(right)<1e-10) right=front.cross(aim);
        right=right.unit();
        V vertical=aim.cross(right).unit();
        V pole=center+aim*radius, pupil=center+aim*std::sqrt(std::max(0.,radius*radius-iris*iris));
        auto set=[&](int n,int i,V p) {
            if (strokes[n]>=0) guides[strokes[n]].points.at(i)=p;
        };
        set(1,0,center);set(1,1,pole);
        for (int i=0;i<=96;++i) set(0,i,pupil+arc(right,vertical,i*(pi/48))*iris);
        V pins[9]={pole,pupil-right*iris,pupil+right*iris,pupil+vertical*iris,pupil-vertical*iris,
                   {},{},center+arc(front,up,angles[2])*radius,{}};
        double pitch=gaze ? std::asin(clamp(aim.dot(up),-1.,1.)) : 0.;
        double open=scene.contains("expression")?scene.at("expression").value(side+"EyeOpenness",1.):1.;
        require(open>=0. && open<=1. && supports(open), "Reload strokes to update eyelid openness");
        if (openness) for (int k=6;k<9;++k)
            if (strokes[k]>=0) guides[strokes[k]].hidden=!open;
        double levels[2]{};
        for (int k=0;k<2;++k) {
            double a=angles[k],closed=angles[2],travel=std::abs(a-closed);
            double base=closed+open*(a-closed);
            double limit=pitch*(a-closed)>0 ? std::min(travel, pi/2-std::abs(a)) : travel;
            double t=base+open*limit*std::tanh(gain[k]*pitch/limit);
            elevations[k]=t;
            shifts[k]=radius*(std::sin(t)-std::sin(base));
            levels[k]=rounded(t,1e14);
            V ray=arc(front,up,t);
            V apex=center+ray*radius;
            pins[k+5]=apex;
            if (!k) pins[8]=crease+up*(radius*(std::sin(t)-std::sin(base)));
            if (!open && k) continue;
            int n=3+3*k;
            for (int i=0;i<25;++i)
                set(n,i,center+arc(ray,across,(i-12)*0.02763437982324355)*radius);
            set(n+1,0,inner);set(n+1,1,apex);
            set(n+2,0,apex);set(n+2,32,outer);
            for (int i=1;i<32;++i) {
                double p=i/32.;
                set(n+2,i,center+(ray*(1-p)+outerRay*p).unit()*radius);
            }
        }
        if (strokes[2]>=0) {
            double values[131]{};
            for (int i=0;i<129;++i) values[i]=rounded(-pi+i*(pi/64),1e14);
            int count=129;
            for (double level:levels) {
                auto pos=std::lower_bound(values,values+count,level);
                if (pos!=values+count && *pos==level) continue;
                std::move_backward(pos,values+count,values+count+1);
                *pos=level;
                ++count;
            }
            guides[strokes[2]].points.resize(count);
            for (int i=0;i<count;++i) set(2,i,center+arc(front,up,values[i])*radius);
        }
        std::copy(pins,pins+9,landmarks.begin());
        direction=aim;horizontal=right;verticalAxis=vertical;
        pitchAngle=pitch; amount=open;
        this->open=open>0;
    }
};
} // namespace lc
