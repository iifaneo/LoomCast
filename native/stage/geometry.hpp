#pragma once
#include "details.hpp"
#include "sight.hpp"

namespace lc {
struct Model {
    wstring rigPath;
    string printTable;
    std::array<uint64_t,2> stamp{};
    bool workspaceDna() const {return stamp[0]!=0;}
    bool editable() const {return !details.path.empty() || !printTable.empty();}
    static std::array<uint64_t,2> version(const wstring &root,const string &name) {
        auto dir=root+L"\\dna";
        if (GetFileAttributesW(dir.c_str())&FILE_ATTRIBUTE_REPARSE_POINT) return {};
        auto path=dir+L"\\"+wide(name)+L".json";
        WIN32_FILE_ATTRIBUTE_DATA data{};
        if (!GetFileAttributesExW(path.c_str(),GetFileExInfoStandard,&data) ||
                (data.dwFileAttributes&(FILE_ATTRIBUTE_DIRECTORY|FILE_ATTRIBUTE_REPARSE_POINT))) return {};
        auto &time=data.ftLastWriteTime;
        return {(uint64_t(time.dwHighDateTime)<<32)|time.dwLowDateTime,
                (uint64_t(data.nFileSizeHigh)<<32)|data.nFileSizeLow};
    }
    bool current(const wstring &root,const string &name) const {
        return !workspaceDna() || version(root,name)==stamp;
    }
    std::array<string,3> fingerprints;
    Visibility sight;
    bool bindSight() {
        if (!sight.bodies.empty()) return true;
        if (details.path.empty()) return false;
        auto path=details.path;
        path.back()='v';
        try {
            if (!motion.empty() && !bindJaw()) return false;
            sight.load(path);
            return true;
        } catch (const std::exception &) {return false;}
    }
    DetailSet details;
    Jaw jaw;
    bool bindJaw() {
        if (!jaw.blocks.empty()) return true;
        if (rigPath.empty()) return false;
        Jaw current;
        current.load(rigPath,guides,pens.size());
        jaw=std::move(current);
        return true;
    }
    vector<Eye> motion, tracking;
    vector<Pen> pens;
    std::array<string,4> layers;
    vector<Guide> guides;
    size_t pointCount = 0;
    int perspectivePen = -1;

    Json load(const Handle &file,bool allowPreview=false) {
        Packet header;
        file.read(&header, sizeof header);
        require(!memcmp(header.magic,"LC04",4) && header.count && header.count<=16384, "不兼容的画布文件");
        Json meta = file.json(header.length);
        require(meta.at("layers").is_array() && meta.at("layers").size()==4, "无效的图层");
        layers = meta.at("layers").get<std::array<string,4>>();
        for (size_t i=0; i<layers.size(); ++i)
            require(!layers[i].empty() && std::count(layers.begin(),layers.end(),layers[i])==1, "无效的图层");
        auto &spec = meta.at("pens");
        require(spec.is_array() && spec.size() <= 256, "无效的线条样式");
        perspectivePen = -1;
        pens.clear();
        for (auto &p : spec) {
            string color = p.at("color");
            double size = p.at("size"), alpha = p.at("opacity");
            require(color.size()==7 && color[0]=='#' && color.find_first_not_of("0123456789abcdefABCDEF",1)==string::npos
                    && size>0 && size<=1000 && alpha>=0 && alpha<=1, "无效的画笔");
            require(p.at("name").is_string() && !p.at("name").get_ref<const string&>().empty() &&
                    std::none_of(pens.begin(),pens.end(),[&](const Pen &pen){return pen.name==p.at("name");}), "重复的画笔");
            if (p.at("name") == "透视") perspectivePen = int(pens.size());
            pens.push_back({std::stoul(color.substr(1), nullptr, 16),size,alpha,p.at("name")});
        }
        require(perspectivePen>=0, "缺少透视画笔");
        guides.clear();
        guides.reserve(header.count);
        pointCount = 0;
        for (unsigned i=0; i<header.count; ++i) {
            Record r;
            file.read(&r,sizeof r);
            require(!r.reserved && r.layer<4 && r.pen<pens.size() && r.kind<=4 && r.count<=1000000 &&
                    (r.kind==0 ? r.count>=2 : r.kind==4 ? r.count==2 : r.count==1), "无效的辅助线");
            pointCount += r.kind==4 ? 65 : r.count;
            require(pointCount<=1000000, "辅助线点数超出限制");
            auto &g = guides.emplace_back();
            g.record = r;
            g.points.resize(r.count);
            file.read(g.points.data(), r.count*sizeof(V));
            for (V p:g.points)
                require(std::abs(p.x)<1e15 && std::abs(p.y)<1e15 && std::abs(p.z)<1e15, "无效的辅助线坐标");
            if (r.kind==4) require(g.points[1].x>0 && !g.points[1].y && !g.points[1].z, "无效的眼球半径");
        }
        rigPath.clear();
        stamp={};printTable.clear();sight=Visibility{};
        details=DetailSet{};
        jaw=Jaw{};
        meta.erase("pens");
        meta.erase("layers");
        motion.clear();
        tracking.clear();
        if (meta.contains("motion")) {
            const auto &eyes=meta.at("motion");
            require(eyes.is_array() && (eyes.empty() || eyes.size()==2),"无效的双眼参数");
            for (auto &eye:eyes) {
                motion.emplace_back(eye,guides);
                tracking.emplace_back(eye.at("tracking"),guides);
                auto &a=motion.back(), &b=tracking.back();
                require(a.side==b.side && a.strokes==b.strokes && a.marks==b.marks &&
                        a.ring==b.ring && a.equator==b.equator && a.openness==b.openness,
                        "眼球跟踪参数不一致");
            }
            if (motion.size()==2) require(motion[0].side!=motion[1].side,"重复的眼睛方向");
            meta.erase("motion");
        }
        if (allowPreview && meta.contains("stamp")) {
            stamp=meta.at("stamp").get<std::array<uint64_t,2>>();
            require(workspaceDna(),"无法读取角色修改时间");
            if (meta.contains("tables")) {
                auto &tables=meta.at("tables");
                require(tables.is_array() && tables.size()==(motion.empty()?3:4),"角色绑定数据无效");
                auto size=[&](size_t i){return DWORD(asInt(tables.at(i),1,maxMetadata));};
                details.decode(file.json(size(0)),guides,motion,pens);
                sight.decode(file.json(size(1)));
                printTable.resize(size(2));
                file.read(printTable.data(),DWORD(printTable.size()));
                if (!motion.empty()) {
                    LARGE_INTEGER before{},after{};
                    require(SetFilePointerEx(file.h,{},&before,FILE_CURRENT),"无法读取关节位置");
                    jaw.decode(file,guides,pens.size());
                    require(SetFilePointerEx(file.h,{},&after,FILE_CURRENT) &&
                            after.QuadPart-before.QuadPart==size(3),"关节绑定异常");
                }
            }
        }
        if (!allowPreview || !meta.value("trial_preview",false)) file.expectEnd();
        return meta;
    }
};

inline bool interval(double a, double b, double low, double high, double &lo, double &hi) {
    if (std::abs(b-a)<eps) return a>=low && a<=high;
    double t = (low-a)/(b-a), u = (high-a)/(b-a);
    lo = std::max(lo,std::min(t,u));
    hi = std::min(hi,std::max(t,u));
    return lo < hi;
}
struct Span { int layer, pen; size_t start, count; bool occluded=false; };
struct Drawing {
    vector<Point> points;
    vector<Span> lines;
    int w = 0, h = 0;

    bool clip(Point &a, Point &b) const {
        double lo = 0, hi = 1;
        if (!interval(a.x,b.x,0,w-1,lo,hi) || !interval(a.y,b.y,0,h-1,lo,hi)) return false;
        auto p = a;
        a = {p.x*(1-lo)+b.x*lo,p.y*(1-lo)+b.y*lo};
        b = {p.x*(1-hi)+b.x*hi,p.y*(1-hi)+b.y*hi};
        return true;
    }
    void add(int layer, int pen, Point a, Point b) {
        lines.push_back({layer,pen,points.size(),2});
        points.push_back(a);
        points.push_back(b);
    }
    void mark(const Camera &cam, V point, int layer, int pen, int kind) {
        V p=cam.local(point);
        if (p.z<cam.nearZ || p.z>cam.farZ) return;
        Point q=cam.screen(p);
        if (!(q.x>=0 && q.x<w && q.y>=0 && q.y<h)) return;
        double radius=std::max(2.,std::min(w,h)*.005);
        double half=kind==3 ? .72 : kind==2 ? .56*radius : radius;
        double l=std::max(0.,q.x-half),u=std::min(w-1.,q.x+half);
        if (u>l) add(layer,pen,{l,q.y},{u,q.y});
    }
    void project(const Camera &cam, int layer, int pen, const V *path, int count,bool dim=false) {
        size_t first = points.size();
        auto finish = [&]() {
            if (points.size()>=first+2) lines.push_back({layer,pen,first,points.size()-first,dim});
            first = points.size();
        };
        V prev = cam.local(path[0]);
        bool ok = prev.z>=cam.nearZ && prev.z<=cam.farZ;
        Point prevPt = ok ? cam.screen(prev) : Point{};
        bool inside = ok && prevPt.x>=0 && prevPt.x<=w-1 && prevPt.y>=0 && prevPt.y<=h-1;
        for (int i=1; i<count; ++i) {
            const V next = cam.local(path[i]);
            const bool depth = next.z>=cam.nearZ && next.z<=cam.farZ;
            const Point q = depth ? cam.screen(next) : Point{};
            const bool in = depth && q.x>=0 && q.x<=w-1 && q.y>=0 && q.y<=h-1;
            Point a = prevPt, b = q;
            bool hit = true;
            if (!inside || !in) {
                if (!ok || !depth) {
                    double lo=0, hi=1;
                    hit = interval(prev.z,next.z,cam.nearZ,cam.farZ,lo,hi);
                    if (hit) {
                        a = cam.screen(prev*(1-lo)+next*lo);
                        b = cam.screen(prev*(1-hi)+next*hi);
                    }
                }
                if (hit) hit = clip(a,b);
            }
            if (!hit) finish();
            else {
                if (!inside && points.size()>first &&
                    std::hypot(a.x-points.back().x,a.y-points.back().y)>1e-4) finish();
                if (points.size()==first) points.push_back(a);
                points.push_back(b);
            }
            prev=next; prevPt=q; ok=depth; inside=in;
        }
        finish();
    }
    void perspective(const Camera &cam, int pen) {
        if (!cam.ortho && !cam.fisheye) {
            const double a=cam.side.y, b=-cam.up.y, c=cam.forward.y*cam.f, d=a*a+b*b;
            if (d>eps) {
                double x=w*.5-a*c/d, y=h*.5-b*c/d, len=2.*std::hypot(w,h)/std::sqrt(d);
                Point p{x-b*len,y+a*len}, q{x+b*len,y-a*len};
                if (clip(p,q)) add(0,pen,p,q);
            }
        }
        const double factor = (cam.ortho ? 1. : cam.local(cam.target).z)/cam.f;
        const double radius = std::min(w,h)*factor;
        V path[33];
        int n = cam.fisheye ? 32 : 1;
        for (V axis : {V{1,0,0}, V{0,1,0}, V{0,0,1}}) {
            for (int sign : {-1,1}) {
                V origin = cam.target + (cam.side*(sign*.37*w*factor) + cam.up*(-.33*h*factor));
                for (int i=0;i<=n;++i) path[i] = origin + axis*(radius*(double(i)/n-.5)*.22);
                project(cam,0,pen,path,n+1);
            }
        }
    }
    void build(Model &model, const Camera &cam,const Json &scene,int visibility=0) {
        w=int(cam.w); h=int(cam.h);
        points.clear(); lines.clear();
        points.reserve(model.pointCount+model.guides.size()+256);
        lines.reserve(model.guides.size()+16);
        perspective(cam,model.perspectivePen);
        const auto &pose=scene.at("pose");
        if (visibility) require(model.bindSight(),"缺少遮挡体块");
        double open=pose.contains("下颌") && pose.at("下颌").contains("rotation") ?
            pose.at("下颌").at("rotation").at(0).get<double>() : 0.;
        auto &jaw=model.jaw;
        bool bound=!jaw.blocks.empty(), move=open!=0. && bound;
        if (move) jaw.move(open);
        auto motion=bound?jaw.pose.orientation(pose):HeadMotion{};
        auto local=bound?motion.camera(cam):cam;
        if (bound) jaw.pose.move(motion,pose,model.guides,move?jaw.neckLink():nullptr);
        if (visibility) model.sight.adjust(motion,pose,jaw.pose.neck,open);
        bool follow=scene.contains("gaze") && scene.at("gaze").is_object() && scene.at("gaze").empty();
        Json localScene;
        if (bound && scene.contains("gaze") && scene.at("gaze").contains("target")) {
            V target=motion.local(triple(scene.at("gaze").at("target")));
            localScene["gaze"]["target"]={target.x,target.y,target.z};
            if (scene.contains("expression")) localScene["expression"]=scene.at("expression");
        }
        auto &eyes=follow?model.tracking:model.motion;
        for (auto &eye:eyes)
            eye.update(model.guides,local,localScene.is_null()?scene:localScene);
        auto draw=[&](const Guide &guide,const Camera &viewCam) {
            if (guide.hidden) return;
            const auto &v=guide.points;
            const auto &r=guide.record;
            auto line=[&](const V *path,int count) {
                if (!visibility || (r.layer!=1 && r.layer!=2)) {
                    project(viewCam,r.layer,r.pen,path,count);
                    return;
                }
                model.sight.runs(cam,path,count,model.pens[r.pen].name,&viewCam==&local?&motion:nullptr,
                    visibility==2,[&](int begin,int end,bool dim) {
                        project(viewCam,r.layer,r.pen,path+begin,end-begin,dim);
                    });
            };
            if (r.kind==0) {
                line(v.data(),int(v.size()));
            } else if (r.kind==4) {
                V view=viewCam.ortho ? viewCam.forward*(-1) : (viewCam.eye-v[0]).unit();
                V right=viewCam.up.cross(view).unit(), up=view.cross(right).unit();
                V path[65];
                for (int k=0;k<=64;++k) {
                    double angle=pi*k/32;
                    path[k]=v[0]+(right*std::cos(angle)+up*std::sin(angle))*v[1].x;
                }
                line(path,65);
            } else {
                mark(viewCam,v[0],r.layer,r.pen,r.kind);
            }
        };
        size_t cursor=0;
        for (size_t i=0;i<=model.guides.size();++i) {
            if (!model.details.groups.empty() && i==model.details.before && scene.contains("detail_marks"))
                model.details.draw(scene.at("detail_marks"),eyes,motion,jaw,open,
                                   [&](V p,int pen) {mark(cam,p,3,pen,2);});
            if (i==model.guides.size()) break;
            auto &blocks=model.jaw.blocks;
            bool replace=move && cursor<blocks.size() && blocks[cursor].index==i;
            auto custom=bound?jaw.pose.custom(i):nullptr;
            const auto &projection=bound && jaw.pose.rigid[i]?local:cam;
            if (custom) draw(*custom,cam);
            else if (replace) {
                for (auto &curve:blocks[cursor].curves) draw(curve.guide,local);
            } else draw(model.guides[i],projection);
            if (replace) ++cursor;
        }
    }
};
} // namespace lc
