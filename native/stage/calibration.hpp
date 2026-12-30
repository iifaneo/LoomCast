#pragma once
#include "preset_panel.hpp"
#include "reference.hpp"

namespace lc::calibration {
// Keep pin order stable across an attachment. Solver input, selection rows and
// serialized drafts all depend on the order in which the artist placed pins.
using Ordered=nlohmann::ordered_json;
inline Ordered parseOrdered(const string &raw) {
    return Ordered::parse(raw,[](int depth,Ordered::parse_event_t,Ordered &) {
        require(depth<48,"量取数据嵌套过深");
        return true;
    });
}
inline Ordered readAdjust(const Ordered &draft) {
    auto text=presets::trim(draft.at("adjust").get<string>());
    Ordered adjust;
    try {adjust=text.empty()?Ordered::object():parseOrdered(text);}
    catch (const Ordered::parse_error &err) {
        auto position=std::min(text.size(),err.byte?err.byte-1:size_t(0));
        auto line=1+std::count(text.begin(),text.begin()+position,'\n');
        throw std::runtime_error("参数 JSON 格式有误，请检查第 "+std::to_string(line)+" 行附近的内容");
    } catch (const Ordered::out_of_range &) {
        throw std::runtime_error("参数超出有效数值范围");
    }
    require(adjust.is_object(),"adjust 须为 JSON 对象");
    return adjust;
}
constexpr const char *groups[]={"observed","register","check"};
const uint32_t pinColors[]={0x00cbd4,0xf4a42d,0x4ade80};
struct Pin {
    string name;
    uint32_t rgb;
    double x,y;
    const Label *caption;
};
struct Calibration {
    struct TrialPreview {
        Model model;
        Drawing drawing;
        Json scene;
        string dna;
        bool valid(const Stage &stage) const {
            if (stage.state.at("dna")!=dna || visibilityMode(stage.state)) return false;
            const auto &now=stage.state.at("scene");
            if (now.size()!=scene.size()) return false;
            for (const auto &[key,value]:scene.items()) {
                if (key!="camera" && (!now.contains(key) || now.at(key)!=value)) return false;
            }
            return true;
        }
    };
    std::unique_ptr<TrialPreview> preview;
    bool showing() const {return ui.visible && preview && draft.at("preview").get<bool>();}
    bool project(Stage &stage,bool rebuild) {
        if (!showing()) return false;
        if (!preview->valid(stage)) return false;
        if (rebuild || preview->drawing.lines.empty())
            preview->drawing.build(preview->model,stage.object(),stage.state.at("scene"));
        return true;
    }
    void received(const string &drafts,std::unique_ptr<TrialPreview> model) {
        auto data=parseOrdered(drafts);
        draft=std::move(data.at("calibration"));
        preview=std::move(model);
        wrapped.clear();summary.clear();
        ui.scroll=ui.overflow;
    }
    string summary;
    int wrapWidth=0;
    vector<string> wrapped;
    void wrap(int width) {
        const auto &text=draft.at("summary").get_ref<const string&>();
        if (width==wrapWidth && text==summary) return;
        summary=text;
        wrapWidth=width;
        wrapped.clear();
        auto s=wide(text);
        size_t start=0;
        int used=0;
        for (size_t i=0;i<s.size();++i) {
            int advance=s[i]<128?8:13;
            if (s[i]=='\n' || (used+advance>width && !IS_LOW_SURROGATE(s[i]))) {
                wrapped.push_back(utf8(s.substr(start,i-start)));
                start=i+(s[i]=='\n');
                used=0;
            }
            if (s[i]!='\n') used+=advance;
        }
        if (start<s.size()) wrapped.push_back(utf8(s.substr(start)));
    }
    struct Target {Point a,b;bool blocked;};
    vector<Target> targets;
    void connectors(Raster &r) const {
        for (const auto &pair:targets) {
            Point t=r.device(pair.a),a=r.device(pair.b);
            int extent=ui.px(5);
            if (std::min(t.y,a.y)>r.bottom+extent || std::max(t.y,a.y)<r.top-extent) continue;
            double length=std::hypot(a.x-t.x,a.y-t.y);
            if (length>=.5 && length<1e6) {
                const double dx=(a.x-t.x)/length,dy=(a.y-t.y)/length;
                double from=0,to=length;
                if (std::abs(dy)>1.e-8) {
                    double s=(r.top-t.y-1)/dy,e=(r.bottom-t.y+1)/dy;
                    from=std::max(0.,std::floor(std::min(s,e)));
                    to=std::min(length,std::ceil(std::max(s,e)));
                }
                for (double pos=from;pos<to;pos+=1.) {
                    if (int(pos/ui.dpi)%7>=4) continue;
                    int x=integer(t.x+dx*pos),y=integer(t.y+dy*pos);
                    if (x<0 || x>=r.w || y<r.top || y>=r.bottom) continue;
                    auto &p=r.pixels[(y-r.top)*r.w+x];
                    p=over(p,0xffa078,180);
                }
            }
            int x=integer(a.x),y=integer(a.y),rad=ui.px(4);
            int edge=std::max(1,ui.px(1));
            for (int j=std::max(y-rad,r.top);j<std::min(y+rad+1,r.bottom);++j)
                for (int i=std::max(0,x-rad);i<std::min(x+rad+1,r.w);++i) {
                    auto &dst=r.pixels[(j-r.top)*r.w+i];
                    dst=(std::abs(j-y)>rad-edge || std::abs(i-x)>rad-edge)?0xffffffff:
                        pair.blocked?0xff9a899f:0xffff5533;
                }
        }
    }
    Panel ui;
    Reference image;
    Ordered draft;
    Json catalog;
    vector<Pin> pins;
    RECT opacity{};
    bool picking=false;
    enum : int {
        Close=401,Views,Add,Remove,Browse,ClearImage,Visible,Opacity,Camera,Pick,Name,Custom,Group,Sigma,PinList,
        RemovePin,ClearPins,Gaze,Adjust,Check,Solve,SolveGaze,Advanced,Scroll,Preview,Import,Export,SaveCopy,EditAdjust
    };
    Ordered &views(){return draft.at("views");}
    int index() const {return draft.at("index").get<int>();}
    Ordered &current() {return views().at(index());}
    static Ordered newView(Stage &stage,int n) {
        auto &state=stage.state;
        return {{"name","视图 "+std::to_string(n)},{"image_path",nullptr},{"size",state.at("size")},
            {"scene",state.at("scene")},{"observed",Ordered::object()},{"register",Ordered::object()},
            {"check",Ordered::object()},{"fit_gaze",false}};
    }
    void init(Stage &stage,const wstring &root,const string &drafts) {
        if (catalog.is_null()) catalog=readJson(root+L"geometry\\calibration.json");
        if (!draft.is_object()) {
            auto data=parseOrdered(drafts);
            if (data.contains("calibration")) draft=std::move(data.at("calibration"));
            else draft={{"views",Ordered::array({newView(stage,1)})},{"index",0},{"last_result",nullptr},
                {"signature",nullptr},{"candidate",nullptr},{"visible",true},{"opacity",55},
                {"landmark",catalog.at("landmarks").at(0)},{"group",0},{"sigma",1.5},{"row",-1},
                {"preset",0},{"adjust","{}"},{"preview",true},{"summary",""},{"dest",""},{"suggestion",""}};
        }
        if (draft.at("dest")==draft.at("suggestion")) {
            auto suggestion=stage.state.at("dna").get<string>()+"_校准";
            draft["dest"]=suggestion;
            draft["suggestion"]=suggestion;
        }
    }
    void save(string &drafts) const {
        if (draft.is_object()) {
            auto data=parseOrdered(drafts);
            data["calibration"]=draft;
            drafts=data.dump();
        }
    }
    void hide() {
        picking=false;
        image=Reference{};
        pins.clear();
        ui.hide();
    }
    void invalidate() {
        preview.reset();
        targets.clear();
        for (auto k:{"last_result","signature","candidate"}) draft[k]=nullptr;
        draft["row"]=-1;
    }
    void sync(Stage &stage) {
        if (stage.state.at("scene").at("model")=="头像") {
            auto &v=current();
            v["scene"]=stage.state.at("scene");v["size"]=stage.state.at("size");
        }
    }
    void reload(int w,int h) {
        auto &v=current();
        image=Reference{};
        if (!v.at("image_path").is_string()) return;
        Reference decoded;
        require(decoded.decode(wide(v.at("image_path").get<string>()),w,h),"请在完整编辑器中打开参考图");
        auto &size=v.at("size");
        require(size.at(0)==decoded.originalW && size.at(1)==decoded.originalH,"参考图尺寸已变化，请重新载入");
        image=std::move(decoded);
    }
    bool open(Stage &stage,const wstring &root,const string &drafts,int w,int h) {
        if (!stage.model.editable() || stage.state.at("scene").at("model")!="头像") return false;
        init(stage,root,drafts);
        if (!draft.at("candidate").is_null() && (!preview || !preview->valid(stage))) return false;
        if (current().at("scene").at("model")!="头像") return false;
        reload(w,h);
        ui.visible=true;
        return true;
    }
    bool attach(Stage &stage,const wstring &path,int w,int h) {
        if (stage.state.at("scene").at("model")!="头像") return false;
        Reference decoded;
        if (!decoded.decode(path,w,h)) return false;
        auto name=utf8(path);
        Json size={decoded.originalW,decoded.originalH};
        lc::Camera camera(stage.camera(),decoded.originalW,decoded.originalH);
        auto &v=current();
        v["image_path"]=name;
        v["size"]=size;
        stage.state["size"]=size;
        stage.changed();
        invalidate();
        image=std::move(decoded);
        return true;
    }
    void add(Stage &stage) {
        sync(stage);
        int n=int(views().size());
        views().push_back(newView(stage,n+1));
        draft["index"]=n;
        image=Reference{};
        invalidate();
    }
    bool select(Stage &stage,const wstring &root,int number,bool remove=false) {
        if (remove) {
            if (views().size()<=1) throw std::runtime_error("至少保留一个校准视图");
            number=index()+1<int(views().size())?index()+1:index()-1;
        } else {
            if (number==index()) return true;
            sync(stage);
        }
        auto &view=views().at(number);
        Json state=stage.state;
        state["scene"]=view.at("scene");state["size"]=view.at("size");
        auto &cam=state.at("scene").at("camera");
        if (!cam.contains("lens") || !Controls::validSize(state.at("size"))) return false;
        if (!Controls::ortho(cam)) {
            if (state.at("lock_subject_size").get<bool>()) cam.erase("distance");
            else if (!cam.contains("distance")) cam["distance"]=Controls::distance(cam);
        }
        Stage next;
        if (!next.catalogFor(root,state) || !presets::validRig(state.at("scene"),next.model)) return false;
        next.state=std::move(state);next.anchor=stage.anchor;
        next.changed();
        next.project();
        stage=std::move(next);
        if (remove) {
            int prev=index();
            views().erase(views().begin()+prev);
            if (number>prev) --number;
            invalidate();
        }
        draft["index"]=number;
        draft["row"]=-1;
        return true;
    }
    void removePin(const string &name) {
        for (auto group:groups) current().at(group).erase(name);
        invalidate();
    }
    bool pick(const Raster &r,int x,int y,string &feedback) {
        if (!picking || !ui.visible) return false;
        double ix=(x-r.ox)/r.scale,iy=(y-r.oy)/r.scale;
        if (ix<0 || iy<0 || ix>r.sourceWidth || iy>r.sourceHeight) return false;
        string name=presets::trim(draft.at("landmark"));
        if (name.empty()) {feedback="请选择或输入锚点名称";return true;}
        int group=draft.at("group");
        ix=Controls::decimal(std::min(ix,double(r.sourceWidth-1)),3);
        iy=Controls::decimal(std::min(iy,double(r.sourceHeight-1)),3);
        removePin(name);
        Ordered xy={ix,iy};
        if (!group) xy.push_back(draft.at("sigma"));
        current().at(groups[group])[name]=std::move(xy);
        feedback="已标点 "+name+" ("+Panel::format(ix,1)+", "+Panel::format(iy,1)+")";
        return true;
    }
    static string title(const Ordered &v) {
        int count=0;
        for (auto group:groups) count+=int(v.at(group).size());
        return v.at("name").get<string>()+(v.at("image_path").is_string()?" [图]":"")+
            " ("+std::to_string(count)+"点)";
    }
    void slide(int x) {
        draft["opacity"]=clamp(integer((x-opacity.left)*100./std::max(1L,opacity.right-opacity.left)),0,100);
    }
    void plan(const Toolbar &tb,int w,int h) {
        auto &p=ui;
        p.dpi=tb.dpi;p.items.clear();
        p.masks.prepare(p.px(12));
        auto px=[&](int n){return p.px(n);};
        p.width=std::min(324,integer(w/p.dpi)-20);
        p.x0=px(10);p.y0=tb.outer.bottom+px(6);
        p.outer={p.x0,p.y0,p.x0+px(p.width),h-px(10)};
        p.body={p.x0,p.y0+px(45),p.outer.right,p.outer.bottom-px(7)};
        int right=p.width-16,space=right-12;
        p.add(0,p.outer,"",p.fg,0x141a25,p.edge,11,0,true);
        p.add(0,p.rect(13,5,180,32),"参考图校准",p.fg,p.none,p.none,0,-1,true);
        p.button(Close,p.rect(right-37,8,40,24),"收起",false,true);
        wrap(space-6);
        const int screen=std::max(1L,p.body.bottom-p.body.top);
        const int length=px(481+int(wrapped.size())*21);
        p.overflow=std::max(0,length-screen);
        p.scroll=clamp(p.scroll,0,p.overflow);p.y0=p.body.top-p.scroll;
        auto &v=current();
        p.button(Views,p.rect(12,0,space-104,28),title(v));
        p.button(Add,p.rect(right-98,0,57,28),"+ 视图");
        p.button(Remove,p.rect(right-36,0,36,28),"删");
        p.button(Browse,p.rect(12,34,space-80,28),"载入参考图…");
        p.button(ClearImage,p.rect(right-74,34,74,28),"清除底图");
        p.button(Visible,p.rect(12,68,60,27),"底图",draft.at("visible"));
        int op=draft.at("opacity");
        opacity=p.rect(82,70,right-132,23);
        auto line=p.rect(82,80,right-132,4);
        p.add(Opacity,opacity);
        p.add(0,line,"",p.fg,0x404c63,p.none,2);
        line.right=line.left+MulDiv(line.right-line.left,op,100);
        p.add(0,line,"",p.fg,0x6396ee,p.none,2);
        p.add(0,{line.right-px(5),line.top-px(4),line.right+px(5),line.bottom+px(4)},"",p.fg,0x9fbcf0,p.none,5);
        p.text(p.rect(right-43,67,43,28),std::to_string(op)+"%",p.fg,Opacity,1);
        int half=(space-6)/2;
        p.button(Camera,p.rect(12,104,half,28),"配准相机",!picking);
        p.button(Pick,p.rect(18+half,104,half,28),"画布标点",picking);
        p.button(Name,p.rect(12,138,half-31,27),draft.at("landmark").get<string>());
        p.button(Custom,p.rect(half-16,138,28,27),"…");
        p.button(Group,p.rect(18+half,138,half-66,27),groups[draft.at("group").get<int>()]);
        p.button(Sigma,p.rect(right-61,138,61,27),"σ "+Panel::format(draft.at("sigma"),2));
        pins.clear();
        for (int g=0;g<3;++g) for (auto &[name,xy]:v.at(groups[g]).items())
            pins.push_back({name,pinColors[g],xy.at(0),xy.at(1),p.masks.get(name)});
        int sel=draft.at("row");
        if (sel<0 || sel>=int(pins.size())) sel=int(pins.size())-1;
        string info=pins.empty()?"切换到画布标点后，点击参考图":std::to_string(sel+1)+"/"+
            std::to_string(pins.size())+"  "+pins[sel].name+" ("+Panel::format(pins[sel].x,1)+", "+
            Panel::format(pins[sel].y,1)+")";
        p.button(PinList,p.rect(12,172,space,29),info);
        p.button(RemovePin,p.rect(12,207,half,26),"删除选中点");
        p.button(ClearPins,p.rect(18+half,207,half,26),"清空本图");
        p.button(Gaze,p.rect(12,242,space,27),"当前视图参与视线拟合",v.at("fit_gaze")!=false);
        p.text(p.rect(12,278,space,22),"多视图检查与试算",p.accent);
        auto &choices=catalog.at("adjust");
        int selected=draft.at("preset");
        auto label=selected<int(choices.size())?choices.at(selected).at(0).get<string>():"自定义 adjust JSON";
        p.button(Adjust,p.rect(12,304,space-51,27),label);
        p.button(EditAdjust,p.rect(right-45,304,45,27),"编辑");
        int third=(space-10)/3;
        p.button(Check,p.rect(12,338,third,28),"检查");
        p.button(Solve,p.rect(17+third,338,third,28),"试算",true);
        p.button(SolveGaze,p.rect(22+2*third,338,third,28),"反解视线");
        p.button(Import,p.rect(12,374,third,28),"导入量取");
        p.button(Advanced,p.rect(17+third,374,third,28),"完整编辑器");
        p.button(Export,p.rect(22+2*third,374,third,28),"导出量取");
        p.button(Preview,p.rect(12,411,half,26),"预览拟合结果",draft.at("preview"));
        p.button(SaveCopy,p.rect(18+half,411,half,26),"写入新副本…",draft.at("candidate").is_object());
        targets.clear();
        if (draft.at("preview").get<bool>() && draft.at("last_result").is_object()) {
            auto &res=draft.at("last_result");
            if (res.contains("report") && res.at("report").is_object()) {
                auto &rows=res.at("report").at("views");
                if (size_t(index())<rows.size()) for (auto &point:rows.at(index()).at("points")) {
                    if (!point.at("in_frame").get<bool>() || !point.at("after").is_array()) continue;
                    auto &a=point.at("target"),&b=point.at("after"),&blocked=point.at("blocked_by");
                    targets.push_back({{a.at(0),a.at(1)},{b.at(0),b.at(1)},!blocked.empty()});
                }
            }
        }
        int row=0;
        for (auto &line:wrapped) {
            p.text(p.rect(12,467+row*21,space,21),line,row?p.muted:p.accent);
            ++row;
        }
        if (v.at("image_path").is_string()) {
            auto path=v.at("image_path").get<string>();
            p.text(p.rect(12,439,space,23),path.substr(path.find_last_of("\\/")+1),p.fg);
        }
        if (p.overflow) {
            int thumb=std::max(px(20),screen*screen/length);
            p.scrollbar={p.outer.right-px(9),p.body.top,p.outer.right-px(2),p.body.bottom};
            int at=p.body.top+integer(double(p.scroll)*(screen-thumb)/p.overflow);
            p.add(Scroll,p.scrollbar);
            p.add(0,{p.scrollbar.left+px(1),at,p.scrollbar.right-px(1),at+thumb},"",p.fg,0x506483,p.none,3);
        }
    }
    void marks(Raster &r) const {
        if (!ui.visible) return;
        connectors(r);
        for (auto &pin:pins) {
            auto pt=r.device({pin.x,pin.y});
            int x=integer(pt.x),y=integer(pt.y),radius=ui.px(8);
            if (y+radius<r.top || y-radius>r.bottom || x+radius<0 || x-radius>=r.w) continue;
            for (int j=std::max(r.top,y-radius);j<std::min(r.bottom,y+radius+1);++j)
                for (int i=std::max(0,x-radius);i<std::min(r.w,x+radius+1);++i) {
                    auto &dest=r.pixels[(j-r.top)*r.w+i];
                    double d=std::abs(std::hypot(i-pt.x,j-pt.y)-5.5*ui.dpi);
                    if (d<1.65*ui.dpi) dest=over(dest,0,180);
                    double alpha=clamp(.5+.9*ui.dpi-d,0.,1.);
                    if (alpha>0) dest=over(dest,pin.rgb,integer(255*alpha));
                }
            if (pin.caption) {
                auto &label=*pin.caption;
                int left=x+ui.px(7),top=y-label.h/2;
                RECT bounds{left,top,left+label.w,top+label.h};
                label.draw(r,bounds,0xf4f7ff);
            }
        }
    }
};
} // namespace lc::calibration
