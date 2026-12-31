#pragma once
#include "eye.hpp"

namespace lc {
struct Axes {
    V x{1,0,0}, y{0,1,0}, z{0,0,1};
    V apply(V v) const { return {x.dot(v),y.dot(v),z.dot(v)}; }
    Axes transpose() const {return {{x.x,y.x,z.x},{x.y,y.y,z.y},{x.z,y.z,z.z}};}
    Axes operator*(const Axes &m) const {
        auto t=m.transpose();
        return {t.apply(x),t.apply(y),t.apply(z)};
    }
    static Axes rotation(V angles) {
        V t=angles*rad;
        double u=std::cos(t.x),v=std::sin(t.x),a=std::cos(t.y),b=std::sin(t.y),
               c=std::cos(t.z),s=std::sin(t.z);
        Axes rx{{1,0,0},{0,u,-v},{0,v,u}}, ry{{a,0,b},{0,1,0},{-b,0,a}}, rz{{c,-s,0},{s,c,0},{0,0,1}};
        return rz*(ry*rx);
    }
    static Axes joint(const Json &pose,const char *name) {
        if (!pose.contains(name) || !pose.at(name).contains("rotation")) return {};
        return rotation(triple(pose.at(name).at("rotation")));
    }
};

struct HeadMotion {
    V pivot;
    Axes delta;
    V world(V p) const {return pivot+delta.apply(p-pivot);}
    V local(V p) const {return pivot+delta.transpose().apply(p-pivot);}
    Camera camera(const Camera &cam) const {
        Camera result=cam;
        result.eye=local(cam.eye);
        const auto inverse=delta.transpose();
        result.side=inverse.apply(cam.side);
        result.up=inverse.apply(cam.up);
        result.forward=inverse.apply(cam.forward);
        return result;
    }
};

inline V lerp(V a,V b,double t) {return a*(1.-t)+b*t;}
inline void path(vector<V> &out, const V *points,int n,int steps) {
    for (int i=0;i<n-1;++i)
        for (int k=0;k<steps;++k) out.push_back(lerp(points[i],points[i+1],double(k)/steps));
    out.push_back(points[n-1]);
}

// PortraitNeck in core/neck.py. Its socket follows the skull, but the neck
// column has its own absolute rotation. Muscle crossings are *inserted* in
// the rings; otherwise a side view can lose their common vertex.
struct Neck {
    using Section=std::array<double,4>;
    std::array<size_t,7> ids{};
    vector<double> heights;
    vector<Section> rows, slopes;
    V socket,origin,radii,offset;
    double top=0,bottom=0;
    std::array<double,2> levels{};
    std::array<Guide,7> curves{};
    void init(const Json &spec,const vector<Guide> &guides) {
        if (spec.is_null()) return;
        socket=triple(spec.at("socket"));origin=triple(spec.at("origin"));
        radii=triple(spec.at("radii")); offset=triple(spec.at("offset"));
        top=spec.at("top");bottom=spec.at("bottom");
        levels=spec.at("levels").get<std::array<double,2>>();
        require(radii.x>eps && radii.y>eps && radii.z>eps &&
                1.>top && top>levels[0] && levels[0]>levels[1] && levels[1]>bottom && bottom>=-1.,
                "Invalid neck section");
        heights=spec.at("heights").get<vector<double>>();
        rows=spec.at("rows").get<vector<Section>>();
        slopes=spec.at("slopes").get<vector<Section>>();
        require(heights.size()>=3 && heights.size()<=256 && rows.size()==heights.size() &&
                slopes.size()==heights.size() && heights.front()==-1. && heights.back()==1.,"Invalid neck outline");
        for (size_t i=1;i<heights.size();++i) require(heights[i]>heights[i-1],"Invalid neck height");
        ids=spec.at("ids").get<std::array<size_t,7>>();
        for (size_t i=0;i<7;++i) {
            require(ids[i]<guides.size() && (!i || ids[i]>ids[i-1]),"Invalid neck index");
            auto &src=guides[ids[i]];
            require(src.record.kind==0 && src.points.size()==(i<3?49:i<5?99:73),"Invalid neck curve");
            curves[i].record=src.record;
            curves[i].points.reserve(99);
        }
    }
    Section at(double y) const {
        auto hit=std::lower_bound(heights.begin()+1,heights.end()-1,y);
        size_t i=hit-heights.begin()-1;
        double length=heights[i+1]-heights[i], s=(y-heights[i])/length;
        Section out{};
        for (int k=0;k<4;++k) {
            double a=rows[i][k],b=rows[i+1][k],m=slopes[i][k]*length,n=slopes[i+1][k]*length;
            out[k]=a+s*(m+s*(3*(b-a)-2*m-n+s*(2*(a-b)+m+n)));
        }
        return out;
    }
    void solve(const Axes &neck, const HeadMotion &head,const vector<Guide> &guides,
               const vector<V> &mandible) {
        const auto back=neck.transpose();
        const V root=head.world(socket);
        auto place=[&](V p) {return root+neck.apply(p-socket);};
        auto &axis=guides[ids[0]].points;
        auto &occiput=guides[ids[1]].points;
        V low=place(axis[48]),notch=low+offset,neckCenter=place(origin);
        V links[][3]={{head.world(axis[0]),root,low},
                      {head.world(occiput[0]),place(occiput[24]),head.world(occiput[48])},
                      {head.world(mandible[0]),place(mandible[24]),head.world(mandible[48])}};
        for (auto &g:curves) g.points.clear();
        for (int k=0;k<3;++k) path(curves[k].points,links[k],3,24);
        const auto relative=back*head.delta;
        const auto section=at(top);
        double sx=-relative.x.y*section[2]*radii.x/radii.y;
        double sz=-relative.z.y*section[3]*radii.z/radii.y;
        double span=top-bottom,limit=std::min(1.-top,span);
        double turn=std::atan2(relative.x.z-relative.z.x,relative.x.x+relative.z.z)/rad;
        auto world=[&](double degree, double y) {
            double si=std::sin(degree*rad),co=std::cos(degree*rad),shift=sx*si+sz*co;
            double weight=std::max(0.,std::min((y-bottom)/span,(1.-y)/(1.-top)));
            double h=y+weight*limit*shift/std::hypot(limit,shift);
            auto v=at(h);
            return neckCenter+neck.apply({(v[0]+v[2]*si)*radii.x,h*radii.y,(v[1]+v[3]*co)*radii.z});
        };
        std::array<std::array<double,99>,2> knots{};
        std::array<int,2> count{97,97};
        for (auto &ring:knots)
            for (int i=0;i<=96;++i) ring[i]=-180.+i*3.75;
        for (int k=0;k<2;++k) {
            V mastoid=head.world(guides[ids[5+k]].points[0]), rel=guides[ids[5+k]].points[0]-socket;
            double side=std::atan2(rel.x/radii.x,rel.z/radii.z)/rad;
            V local=back.apply(offset);
            double base=std::atan2(local.x/radii.x,local.z/radii.z)/rad;
            double lo=std::min(bottom,back.apply(notch-neckCenter).y/radii.y);
            double hi=std::max(top,back.apply(mastoid-neckCenter).y/radii.y);
            double rate=(side+std::remainder(turn-base,360.))/(hi-lo), sweep=rate*span;
            base+=rate*(bottom-lo);
            V stops[]={{base+sweep,top,0},{0,levels[0],0},{0,levels[1],0},{base,bottom,0}};
            for (int j=0;j<2;++j) {
                double angle=base+sweep*(levels[j]-bottom)/span;
                double t=angle+360.*std::ceil((-180.-angle)/360.);
                stops[j+1].x=angle;
                auto &ring=knots[j];
                auto end=ring.begin()+count[j];
                auto it=std::lower_bound(ring.begin(),end,t);
                if (it!=ring.begin() && it!=end && *it-t>eps*3.75 && t-*(it-1)>eps*3.75) {
                    std::move_backward(it,end,end+1);
                    *it=t;
                    ++count[j];
                }
            }
            auto &points=curves[5+k].points;
            V a=world(stops[0].x,top);
            for (int j=0;j<12;++j) points.push_back(lerp(mastoid,a,j/12.));
            for (int j=0;j<3;++j) for (int i=0;i<16;++i) {
                V p=lerp(stops[j],stops[j+1],i/16.);
                points.push_back(world(p.x,p.y));
            }
            V end[]={world(base,bottom),notch};
            path(points,end,2,12);
        }
        for (int i=0;i<2;++i)
            for (int k=0;k<count[i];++k) curves[i+3].points.push_back(world(knots[i][k],levels[i]));
    }
};

struct Pose {
    struct Link {size_t index; std::array<bool,4> attached; Guide curve;};
    V pivot;
    Axes base;
    vector<bool> rigid;
    vector<Link> links;
    Neck neck;
    void init(const Json &spec, const vector<Guide> &guides) {
        auto &rows=spec.at("basis");
        base={triple(rows.at(0)),triple(rows.at(1)),triple(rows.at(2))};
        pivot=triple(spec.at("pivot"));
        rigid.assign(guides.size(),false);
        for (auto &id:spec.at("rigid")) {
            require(id.is_number_integer() && id>=0 && id<guides.size(),"Invalid head stroke");
            rigid.at(id.get<size_t>())=true;
        }
        for (auto &entry:spec.at("links")) {
            auto &item=links.emplace_back();
            item.index=entry.at(0).get<size_t>();
            auto &guide=guides.at(item.index);
            require(guide.points.size()==73 && !guide.record.kind,"Invalid neck attachment");
            item.attached=entry.at(1).get<std::array<bool,4>>();
            item.curve.record=guide.record;
            item.curve.points.reserve(73);
        }
        neck.init(spec.at("neck"),guides);
    }
    HeadMotion orientation(const Json &pose) const {
        return {pivot,Axes::joint(pose,"Head")*base.transpose()};
    }
    void move(const HeadMotion &head,const Json &pose,const vector<Guide> &guides,const Guide *jawLink) {
        for (auto &link:links) {
            V anchors[4];
            for (int j=0;j<4;++j) {
                auto p=guides[link.index].points[j*24];
                anchors[j]=link.attached[j]?head.world(p):p;
            }
            link.curve.points.clear();
            path(link.curve.points,anchors,4,24);
        }
        if (!neck.heights.empty()) {
            auto &line=jawLink?*jawLink:guides[neck.ids[2]];
            require(line.points.size()==49,"Incomplete jaw rig");
            neck.solve(Axes::joint(pose,"Neck"),head,guides,line.points);
        }
    }
    const Guide *custom(size_t index) const {
        if (!neck.heights.empty() && index>=neck.ids.front() && index<=neck.ids.back())
            for (size_t i=0;i<7;++i) if (neck.ids[i]==index) return &neck.curves[i];
        for (auto &link:links) if (link.index==index) return &link.curve;
        return nullptr;
    }
};
} // namespace lc
