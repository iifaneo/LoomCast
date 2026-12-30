#pragma once
#include "measure.hpp"

namespace lc::output {
inline double decimal4(double v) {
    const double s=v*10000.,n=std::nearbyint(s);
    if (std::abs(s-n)!=.5) return n/10000.;
    // Resolve half cases with the same decimal rounding as Python's round(v,4).
    char buf[40];double result;
    auto out=std::to_chars(buf,buf+40,v,std::chars_format::fixed,4);
    require(out.ec==std::errc() && std::from_chars(buf,out.ptr,result).ec==std::errc(),"无效的投影坐标");
    return result;
}
inline double distance2(Point a,Point b) {
    double x=a.x-b.x,y=a.y-b.y;
    return x*x+y*y;
}
inline Point mix(Point a,Point b,double t) {
    return {a.x*(1-t)+b.x*t,a.y*(1-t)+b.y*t};
}

struct PrintGuides {
    Report &source;
    const Camera &camera;
    Model &model;
    Page page;
    bool needsReference=false;
    bool dim=false;
    bool interactive=false;
    vector<Point> projected,preserve;
    vector<V> local,world;
    vector<uint8_t> keep;
    vector<std::pair<size_t,size_t>> stack;
    explicit PrintGuides(Report &current):source(current),camera(source.cam),model(source.model) {
        page.w=int(camera.w);
        page.h=int(camera.h);
        page.mode=source.mode;
        page.lines.reserve(model.guides.size()+16);
    }
    const Pen &pen(const string &name) const {
        for (auto &item:model.pens) if (item.name==name) return item;
        throw std::runtime_error("缺少打印画笔");
    }
    // Reduction is applied after clipping. Preserve explicit contacts where
    // two construction lines meet, even when both sides are collinear.
    void finish(const string &name,int layer,const Pen &ink) {
        size_t n=projected.size(),last=0;
        if (n<2) {projected.clear();return;}
        keep.assign(n,interactive?1:0);
        keep[0]=keep[n-1]=1;
        if (!interactive) for (size_t i=1;i<n-1;++i) for (auto p:preserve) {
            if (distance2(projected[i],p)<1e-14) {
                keep[i]=1;
                stack.emplace_back(last,i);
                last=i;
                break;
            }
        }
        if (!interactive) stack.emplace_back(last,n-1);
        while (!stack.empty()) {
            auto [i,j]=stack.back();
            stack.pop_back();
            if (i+1>=j) continue;
            Point a=projected[i],b=projected[j];
            double dx=b.x-a.x,dy=b.y-a.y,total=std::max(eps,dx*dx+dy*dy),best=1.;
            size_t cut=0;
            for (size_t k=i+1;k<j;++k) {
                double x=projected[k].x-a.x,y=projected[k].y-a.y;
                double t=clamp((x*dx+y*dy)/total,0.,1.);
                x-=t*dx;y-=t*dy;
                double err=(x*x+y*y)/(.38*.38);
                if (err>best) {cut=k;best=err;}
            }
            if (cut) {
                keep[cut]=1;
                stack.emplace_back(i,cut);
                stack.emplace_back(cut,j);
            }
        }
        auto &line=page.lines.emplace_back();
        line.layer=layer;
        line.occluded=dim;
        line.pen=ink;
        line.part=name;
        bool distinct=false;
        for (size_t i=0;i<n;++i) if (keep[i]) {
            Point p{decimal4(projected[i].x),decimal4(projected[i].y)};
            // The reference uses different floating point operation orders on
            // clipped scalar and SIMD paths. Its fingerprint includes -0.0.
            bool exactBox=name.rfind("头盒·",0)==0 && !camera.fisheye;
            if (!exactBox && name!="视平线" && (p.x==0 || p.y==0)) needsReference=true;
            require(p.x>=-1 && p.y>=-1 && p.x<=page.w && p.y<=page.h,"打印坐标超出画布");
            line.points.push_back(p);
            if (integer(p.x)!=integer(line.points[0].x) || integer(p.y)!=integer(line.points[0].y)) distinct=true;
        }
        if (!distinct) page.lines.pop_back();
        else if (!interactive) source.report.at("paths").push_back({
            {"part",name},{"layer",layerNames[layer]},{"pen",ink.name},{"color",color(ink)},{"opacity",ink.alpha}
        });
        projected.clear();
    }
    bool clip(Point &a,Point &b) const {
        double lo=0,hi=1;
        if (!interval(a.x,b.x,0,page.w-1,lo,hi) || !interval(a.y,b.y,0,page.h-1,lo,hi)) return false;
        auto first=a;
        a=mix(first,b,lo); b=mix(first,b,hi);
        return true;
    }
    V matrixLocal(V point) const {
        // Match the reference triple-product order for orthographic curves.
        // A symmetric arc can have equally good simplification cuts on both
        // sides of its midpoint, distinguished only by the last mantissa bit.
        V d=point-camera.eye;
        auto product=[&](V a) {
            return std::fma(d.z,a.z,std::fma(d.y,a.y,d.x*a.x));
        };
        return {product(camera.side),product(camera.up),product(camera.forward)};
    }
    void segment(const string &name,int layer,const Pen &ink,const vector<V> &path) {
        if (source.mode && (layer==1 || layer==2)) {
            model.sight.runs(camera,path.data(),int(path.size()),ink.name,nullptr,source.mode==2,
                [&](int a,int b,bool hidden) {
                    dim=hidden;
                    run(name,layer,ink,path.data()+a,b-a);
                });
            dim=false;
        } else run(name,layer,ink,path.data(),path.size());
    }
    void run(const string &name,int layer,const Pen &ink,const V *path,size_t count) {
        local.clear();
        bool inside=true,scalar=false;
        for (size_t k=0;k<count;++k) {
            auto p=path[k];
            V v=camera.ortho?(count>4?matrixLocal(p):preciseLocal(camera,p)):camera.local(p);
            local.push_back(v);
            if (v.z<camera.nearZ || v.z>camera.farZ) {inside=false;scalar=true;continue;}
            Point xy=camera.screen(v);
            if (xy.x<0 || xy.y<0) scalar=true;
            if (xy.x<0 || xy.x>page.w-1 || xy.y<0 || xy.y>page.h-1) inside=false;
            projected.push_back(xy);
        }
        if (!inside) {
            if (scalar || camera.ortho)
                for (size_t j=0;j<count;++j) local[j]=preciseLocal(camera,path[j]);
            projected.clear();
            for (size_t i=1;i<local.size();++i) {
                V p=local[i-1],q=local[i];
                double lo=0,hi=1;
                if (!interval(p.z,q.z,camera.nearZ,camera.farZ,lo,hi)) {finish(name,layer,ink);continue;}
                Point a=camera.screen(lerp(p,q,lo)),b=camera.screen(lerp(p,q,hi));
                if (!clip(a,b)) {finish(name,layer,ink);continue;}
                if (!projected.empty() && distance2(projected.back(),a)>1e-8) finish(name,layer,ink);
                if (projected.empty()) projected.push_back(a);
                projected.push_back(b);
            }
        }
        finish(name,layer,ink);
    }
    void perspective() {
        auto &cam=camera;
        auto &ink=pen("透视");
        if (!source.report.at("horizon").is_null()) {
            double a=cam.side.y,b=-cam.up.y,c=cam.forward.y*cam.f,d=a*a+b*b;
            double x=cam.w*.5-a*c/d,y=cam.h*.5-b*c/d,len=2*std::hypot(cam.w,cam.h)/std::sqrt(d);
            Point p{x-b*len,y+a*len},q{x+b*len,y-a*len};
            if (clip(p,q)) {projected={p,q};finish("视平线",0,ink);}
        }
        double factor=(cam.ortho?1.:preciseLocal(cam,cam.target).z)/cam.f;
        double radius=std::min(cam.w,cam.h)*factor;
        int n=cam.fisheye?32:1;
        V axis[]={{1,0,0},{0,1,0},{0,0,1}};
        for (int i=0;i<3;++i) for (int sign:{-1,1}) {
            V origin=cam.target+(cam.side*(sign*.37*cam.w*factor)+cam.up*(-.33*cam.h*factor));
            world.clear();
            for (int k=0;k<=n;++k) world.push_back(origin+axis[i]*(radius*(double(k)/n-.5)*.22));
            segment(string("透视轴 ")+"XYZ"[i],0,ink,world);
        }
    }
    void box(const string &name) {
        auto &corners=source.report.at("boxes").at(name).at("corners");
        for (int i=0;i<3;++i) for (int j=0;j<8;++j) {
            int step=4>>i;
            if (j&step) continue;
            V a=triple(corners.at(j).at("world")),b=triple(corners.at(j+step).at("world"));
            world.clear();
            if (camera.fisheye) {
                V ends[]={a,b};
                path(world,ends,2,16);
            } else world={a,b};
            segment(name+"·"+"XYZ"[i],0,pen("透视"),world);
        }
    }
    void mark(const string &name,bool corner) {
        auto &pin=source.report.at("anchors").at(name);
        if (!pin.at("in_frame").get<bool>()) return;
        bool detail=pin.contains("detail");
        Point p=pair(pin.at("screen"));
        double r=corner?.72:std::max(2.,std::min(page.w,page.h)*.005)*(detail?.56:1.);
        Point a{p.x-r,p.y},b{p.x+r,p.y};
        if (clip(a,b)) {
            projected={a,b};
            finish(detail?"定位·"+name:name,3,pen(corner?"眼角":detail?"细节定位":"定位"));
        }
    }
    void marks() {
        preserve.clear();
        auto &names=source.data.at("marks");
        size_t base=source.data.at("original_marks");
        require(base<=names.size(),"无效的定位点数");
        for (size_t i=0;i<base;++i) mark(names.at(i),false);
        if (source.scene.contains("detail_marks")) for (auto &g:source.scene.at("detail_marks")) {
            auto &group=g.get_ref<const string&>();
            for (auto &name:source.report.at("detail_groups").at(group)) {
                if (group=="眼睑") {
                    const auto &s=name.get_ref<const string&>();
                    auto &eye=source.eyes.at(s.rfind("左",0)==0?0:1);
                    if (s!=eye.side+"睑褶" && eye.open==(s==eye.side+"闭合点")) continue;
                }
                mark(name,false);
            }
        }
        for (size_t i=base;i<names.size();++i) mark(names.at(i),i+2*source.eyes.size()>=names.size());
    }
    void arrow(const Eye &eye,const Pen &ink) {
        auto &pins=source.report.at("anchors");
        auto &a=pins.at(eye.side+"眼球心"),&b=pins.at(eye.side+"虹膜心");
        if (a.at("screen").is_null() || !b.at("in_frame").get<bool>()) return;
        auto p=pair(a.at("screen")),q=pair(b.at("screen"));
        double dx=q.x-p.x,dy=q.y-p.y,len=std::hypot(dx,dy);
        if (len<2.) return;
        double size=std::min(std::max(3.,std::min(page.w,page.h)*.007)*.72,len*.38);
        dx/=len;dy/=len;
        Point base{q.x-dx*size,q.y-dy*size},wing{-dy*size*.48,dx*size*.48};
        projected={{base.x+wing.x,base.y+wing.y},q,{base.x-wing.x,base.y-wing.y}};
        for (auto pt:projected) if (pt.x<0 || pt.x>page.w-1 || pt.y<0 || pt.y>page.h-1) {
            projected.clear();
            return;
        }
        finish(eye.side+"视向箭头",1,ink);
    }
    void preservePoint(V p) {
        auto q=camera.local(p);
        if (q.z>=camera.nearZ && q.z<=camera.farZ) preserve.push_back(camera.screen(q));
    }
    Page build(bool diagnostics=true) {
        // In orthographic mode animated head and eye curves may have tied
        // simplification cuts. The original templates have verified hashes.
        if (camera.ortho && !source.eyes.empty()) needsReference=true;
        source.build();
        if (source.mode && diagnostics) Measurements(source).measure();
        perspective();
        auto &jaw=model.jaw;
        const auto &spec=source.data.at(source.jawMoved?"alternate":"lines");
        size_t count=source.data.at("guide_count"), before=spec.at("before");
        size_t cursor=0,block=0;
        require(count<=model.guides.size(),"无效的打印笔路数");
        auto draw=[&](const Guide &guide,bool attached) {
            if (!spec.at("boxes").empty()) {
                auto index=std::to_string(cursor);
                if (spec.at("boxes").contains(index)) {
                    preserve.clear();
                    for (auto &name:spec.at("boxes").at(index)) box(name);
                }
            }
            if (cursor==before) marks();
            const auto &entry=spec.at("lines").at(cursor++);
            if (guide.hidden) return;
            auto &r=guide.record;
            auto &ink=model.pens.at(r.pen);
            string name=entry.at(0);
            preserve.clear();
            const auto &points=guide.points;
            const vector<V> *path=&points;
            if (r.kind==4) {
                V center=source.rigid(points.at(0));
                V view=camera.ortho?camera.forward*(-1.):(camera.eye-center).unit();
                V h=camera.up.cross(view).unit(),v=view.cross(h).unit();
                world.clear();
                for (int i=0;i<=64;++i) world.push_back(center+Eye::arc(h,v,i*(pi/32))*points.at(1).x);
                path=&world;
            } else if (attached && source.headMoved) {
                world.clear();
                for (V p:points) world.push_back(source.rigid(p));
                path=&world;
            }
            bool custom=false;
            if (!jaw.pose.neck.heights.empty() && (name=="颈上截环" || name=="颈中截环")) {
                int idx=name=="颈上截环"?28:44;
                for (int k:{5,6}) preservePoint(jaw.pose.neck.curves[k].points.at(idx));
                custom=true;
            }
            for (auto &eye:source.eyes) {
                if (name==eye.side+"眼球垂直中线") {
                    preservePoint(source.rigid(eye.center+eye.front*eye.radius));
                    for (int j:{5,6}) preservePoint(source.rigid(eye.landmarks[j]));
                    custom=true;
                }
                if (!eye.open && name.rfind(eye.side+"上睑",0)==0)
                    name.replace(eye.side.size(),string("上睑").size(),"闭眼");
            }
            if (!custom) for (auto &value:entry.at(1)) {
                if (value.is_number_integer()) preservePoint(path->at(value.get<size_t>()));
                else preservePoint(attached?source.rigid(triple(value)):triple(value));
            }
            segment(name,r.layer,ink,*path);
            for (auto &eye:source.eyes) if (name==eye.side+"视轴") arrow(eye,ink);
        };
        for (size_t i=0;i<count;++i) {
            auto custom=source.eyes.empty()?nullptr:jaw.pose.custom(i);
            bool replace=source.jawMoved && block<jaw.blocks.size() && jaw.blocks[block].index==i;
            if (custom && (source.headMoved || source.neckMoved || replace)) draw(*custom,false);
            else if (replace) {
                for (auto &curve:jaw.blocks[block].curves) draw(curve.guide,true);
            } else draw(model.guides[i],!source.eyes.empty() && jaw.pose.rigid.at(i));
            if (replace) ++block;
        }
        require(cursor==spec.at("lines").size() && before<=cursor,"打印数据不匹配");
        if (cursor==before) marks();
        require(std::any_of(page.lines.begin(),page.lines.end(),[](const Stroke &s){return s.layer==1;}),
                "结构完全不可见，请检查镜头和人物位置");
        return std::move(page);
    }
};
} // namespace lc::output
