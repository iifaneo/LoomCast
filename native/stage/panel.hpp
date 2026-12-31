#pragma once
#include "controls.hpp"
#include <map>

namespace lc {
// Only single-line text masks are cached, never a second full window. Windows
// selects the UI font, including for names that are not part of the product.
struct TextMasks {
    HDC dc=nullptr;
    HFONT font=nullptr;
    HGDIOBJ previous=nullptr;
    int height=0;
    size_t bytes=0;
    std::map<wstring,Label> labels;
    ~TextMasks() { release(); }
    void release() {
        if (dc && previous) SelectObject(dc,previous);
        if (font) DeleteObject(font);
        if (dc) DeleteDC(dc);
        dc=nullptr; font=nullptr; previous=nullptr;
        labels.clear(); bytes=0;
    }
    void prepare(int px) {
        if (height!=px) release();
        if (labels.size()>128 || bytes>1024*1024) {labels.clear();bytes=0;}
        if (dc) return;
        height=px;
        dc=CreateCompatibleDC(nullptr);
        font=CreateFontW(-px,0,0,0,FW_NORMAL,FALSE,FALSE,FALSE,DEFAULT_CHARSET,OUT_DEFAULT_PRECIS,
                         CLIP_DEFAULT_PRECIS,ANTIALIASED_QUALITY,DEFAULT_PITCH,L"Microsoft YaHei UI");
        require(dc && font,"Cannot create panel text");
        previous=SelectObject(dc,font);
        SetTextColor(dc,RGB(255,255,255));
        SetBkColor(dc,0);
        SetBkMode(dc,OPAQUE);
    }
    const Label *get(const string &text) {
        if (text.empty()) return nullptr;
        auto s=wide(text);
        if (s.size()>128) s.resize(128);
        auto &result=labels[s];
        if (result.w) return &result;
        SIZE size{};
        if (!GetTextExtentPoint32W(dc,s.data(),int(s.size()),&size)) return nullptr;
        int w=clamp(int(size.cx)+2,1,4096),h=clamp(int(size.cy)+2,1,192);
        result.pixels.resize(w*h);
        BITMAPINFO info{};
        auto &header=info.bmiHeader;
        header.biSize=sizeof header;header.biWidth=w;header.biHeight=-h;
        header.biPlanes=1;header.biBitCount=32;
        void *buffer=nullptr;
        HBITMAP bmp=CreateDIBSection(dc,&info,DIB_RGB_COLORS,&buffer,nullptr,0);
        require(bmp && buffer,"Cannot draw panel text");
        auto old=SelectObject(dc,bmp);
        RECT area{0,0,w,h};
        ExtTextOutW(dc,1,1,ETO_OPAQUE|ETO_CLIPPED,&area,s.data(),UINT(s.size()),nullptr);
        GdiFlush();
        for (int i=0;i<w*h;++i) result.pixels[i]=static_cast<unsigned char*>(buffer)[4*i+1];
        SelectObject(dc,old);
        DeleteObject(bmp);
        result.w=uint16_t(w);result.h=uint16_t(h);
        bytes+=result.pixels.size();
        return &result;
    }
};

struct PanelItem {
    int id;
    RECT box;
    const Label *text;
    uint32_t fg, bg, edge;
    int radius, align;
};
struct Slider {
    RECT track{};
    double low=0, high=1, value=0, step=.5, initial=0;
    int precision=1;
    bool enabled=false;
};
struct Panel {
    enum : int {
        Close=1, Tabs=2, Dna=6, ModelChoice=7, Lens=8, Lock=9, Background=10, Pens=14,
        Scroll=15, Profile=16, Layer=22, PenChoice=26, Occlusion=38, Linked=41, Gaze=42,
        Pad=45, Track=56, Numeric=76, Caption=96, Count=116
    };
    enum : int { Yaw,Pitch,Roll,Focal,Fov,Extent,Weight,Opacity,Head=11,Neck=14,JawKey=17,EyeOpen=18,Sliders=20 };
    static_assert(Track+Sliders==Numeric && Numeric+Sliders==Caption && Caption+Sliders==Count);
    static constexpr uint32_t none=0xffffffff, fg=0xf0f4fc, muted=0xa8b5cc, accent=0x90beff,
                              edge=0x353f53, dark=0x171d28, mid=0x222b3a, blue=0x275192;
    int tab=0,hover=0,scroll=0,overflow=0,editing=-1,dragging=-1,press=0;
    bool pens=false, visible=false, overwrite=true, linked=true, invalid=false;
    Json solo=nullptr,visibility=nullptr;
    RECT outer{}, body{},scrollbar{},pad{};
    TextMasks masks;
    vector<PanelItem> items;
    std::array<Slider,Sliders> sliders{};
    double dpi=1., startValue=0;
    int x0=0, y0=0, width=0, startX=0, startY=0;
    string typed;

    Json snapshot() const {
        return {{"tab",tab},{"pens",pens},{"solo",solo},{"visibility",visibility},{"linked",linked}};
    }
    void restore(const Json &data) {
        if (!data.is_object()) return;
        tab=asInt(data.at("tab"),0,3);
        pens=data.at("pens");solo=data.at("solo");visibility=data.at("visibility");
        linked=data.value("linked",true);
        scroll=0;
    }
    void hide() {
        visible=false;
        hover=press=0;editing=dragging=-1;
        items.clear();
        masks.release();
    }
    int px(int n) const {return integer(n*dpi);}
    RECT rect(int left,int top,int w,int h) const {
        return {x0+px(left),y0+px(top),x0+px(left+w),y0+px(top+h)};
    }
    bool inside(int x,int y) const {return visible && inRect(outer,x,y);}
    int hit(int x,int y) const {
        if (!inside(x,y)) return 0;
        for (auto it=items.rbegin();it!=items.rend();++it)
            if (it->id>0 && inRect(it->box,x,y)) return it->id;
        return -1;
    }
    void add(int id, RECT box, const string &s="",uint32_t color=fg,uint32_t fill=none,
             uint32_t border=none,int radius=5,int align=0,bool fixed=false) {
        if (!fixed) {
            if (box.bottom<=body.top || box.top>=body.bottom) return;
            box.top=std::max(box.top,body.top);box.bottom=std::min(box.bottom,body.bottom);
        }
        if (box.bottom<=box.top || box.left>=box.right) return;
        items.push_back({id,box,masks.get(s),color,fill,border,radius,align});
    }
    void text(RECT bounds,const string &caption,uint32_t color=fg,int id=0,int align=-1,bool literal=false) {
        add(id,bounds,literal?caption:language::name(caption),color,none,none,0,align);
    }
    void button(int id,RECT bounds,const string &caption,bool active=false,bool fixed=false) {
        add(id,bounds,id==Dna?language::character(caption):language::name(caption),active?0xffffff:fg,active?blue:hover==id?0x364764:mid,
            active?0x5797f5:hover==id?0x657eaa:edge,5,0,fixed);
    }
    void draw(Raster &r,const Toolbar &tb) const {
        if (!visible || r.top>=outer.bottom || r.bottom<=outer.top) return;
        for (const auto &item:items) {
            RECT b=item.box;
            if (r.top>=b.bottom || r.bottom<=b.top) continue;
            if (item.bg!=none) tb.box(r,b,item.radius,item.bg,item.edge==none?item.bg:item.edge);
            if (!item.text) continue;
            auto &label=*item.text;
            if (b.bottom-b.top<label.h-1) continue;
            // Clip exceptionally long user labels at the edge of the field.
            int w=std::min<int>(b.right-b.left,label.w);
            int l=item.align<0 ? b.left : item.align>0 ? b.right-w : (b.left+b.right-w)/2;
            int t=(b.top+b.bottom-label.h)/2;
            int first=std::max(r.top,t),last=std::min(r.bottom,t+label.h);
            for (int y=first;y<last;++y) {
                auto pixels=label.pixels.data()+(y-t)*label.w;
                auto dest=r.pixels.data()+(y-r.top)*r.w;
                for (int x=std::max(0,l);x<std::min(r.w,l+w);++x)
                    dest[x]=over(dest[x],item.fg,pixels[x-l]);
            }
        }
    }
    static string format(double value,int digits) {
        char output[64];
        auto end=std::to_chars(output,output+sizeof(output),value,std::chars_format::fixed,digits);
        return end.ec==std::errc{} ? string(output,end.ptr) : "-";
    }
    void slider(int key,int y,const string &name,double val,double lo,double hi,double initial,
                const string &unit="",bool enabled=true,int precision=1,double step=.5) {
        int left=12,right=width-15;
        bool opacity=key>=Opacity && key<Head;
        RECT track=rect(opacity?110:left,y+(opacity?0:24),opacity?right-110-55:right-left,22);
        val=clamp(val,lo,hi);
        sliders[key]={track,lo,hi,val,step,initial,precision,enabled};
        if (!opacity) text(rect(left,y,right-left-85,23),name,enabled?fg:0x6f7889,enabled?Caption+key:0);
        bool focus=key==editing;
        string shown=!enabled ? "—" : focus ? typed+"|" : format(val,precision)+unit;
        int n=opacity?49:77;
        add(enabled?Numeric+key:0,rect(right-n,y,n,23),shown,enabled?accent:muted,
            focus?0x2e4666:dark,focus?0x86bcff:edge,4);
        int cx=track.left+px(6),ex=track.right-px(6),cy=(track.top+track.bottom)/2;
        int pos=cx+integer((val-lo)/(hi-lo)*(ex-cx));
        int t=std::max(1,px(2));
        add(0,{cx,cy-t,ex,cy+t},"",fg,0x3a4558,none,2);
        if (enabled) {
            add(0,{cx,cy-t,pos,cy+t},"",fg,0x568ff1,none,2);
            int d=px(hover==Track+key || dragging==key?6:5);
            add(0,{pos-d,cy-d,pos+d,cy+d},"",fg,0xd8ebff,0x98bdff,6);
            add(Track+key,track);
        }
    }
    void camera(Stage &stage) {
        auto &s=stage.state;
        auto &cam=stage.camera();
        const string caption[]={"Character","Model","Camera","Backdrop"};
        const string selected[]={s.at("dna"),s.at("scene").at("model"),cam.at("lens")};
        for (int i=0;i<4;i++) {
            text(rect(12,i*33,65,26),caption[i],muted);
            if (i<3) {
                button(Dna+i,rect(78,i*33,width-93,26),selected[i]);
                for (int j=0;j<4;++j)
                    add(0,rect(width-32+j,i*33+11+j,8-j*2,1),"",fg,muted,none,0);
            }
        }
        const string bg[]={"Clear","White","Gray","Grid"};
        int bw=(width-93-9)/4;
        for (int i=0;i<4;i++) button(Background+i,rect(78+i*(bw+3),99,bw,26),bg[i],stage.background()==i);
        text(rect(12,138,width-25,22),"Angles and 35 mm focal length",accent);
        slider(Yaw,166,"Yaw",cam.at("yaw"),-180.,180.,32.,"°");
        slider(Pitch,215,"Pitch",cam.at("pitch"),-90.,90.,0.,"°");
        slider(Roll,264,"Roll",cam.at("roll"),-180.,180.,0.,"°");
        bool ortho=Controls::ortho(cam),fish=cam.at("lens")=="fisheye";
        bool lock=s.at("lock_subject_size");
        button(ortho?0:Lock,rect(12,316,width-27,26),ortho?"Orthographic · Fixed subject size":
               lock?"✓  Lock subject size · Dolly zoom":"○  Lock subject size · Dolly zoom",lock && !ortho);
        double fov=cam.value("fov",34.);
        slider(Focal,351,"Focal length (35 mm)",12./std::tan(fov*rad*.5),12.,200.,39.," mm",!fish&&!ortho);
        slider(Fov,400,"Vertical FOV",fov,fish?20.:6.,fish?180.:178.,34.,"°",!ortho);
        slider(Extent,449,"Extent",cam.at("extent"),.3,16.,1.45,"",true,2,.05);
        text(rect(12,502,width-24,24),"16 wide · 35 normal · 85 portrait (mm)",muted);
        text(rect(12,528,width-24,24),"Shift for precision · Right-click to reset",muted);
    }
    void layers(Stage &stage,const Json &spec) {
        const auto &s=stage.state;
        const auto &profiles=spec.at("profile_labels");
        text(rect(12,0,width-24,22),"View profiles",accent);
        int w=(width-32)/2;
        for (int i=0;i<6;++i) {
            auto &p=profiles.at(i);
            button(Profile+i,rect(12+i%2*(w+5),25+i/2*30,w,25),p.at(1),s.at("view_profile")==p.at(0));
        }
        text(rect(12,124,width-24,22),"Layers  ·  Alt-click to isolate",accent);
        for (int i=0;i<layerCount;++i) {
            auto &name=stage.model.layers[i];
            int y=151+i*32;
            button(Layer+i,rect(12,y,92,24),std::to_string(i+1)+"  "+language::tr(name),s.at("layer_visibility").at(name));
            slider(Opacity+i,y,"",s.at("layer_opacity").at(name).get<double>()*100,0.,100.,100.,"%",true,0,1.);
        }
        button(Pens,rect(12,254,width-27,26),pens?"Hide all 9 pen controls":"Show all 9 pen controls",pens);
        int top=292;
        if (pens) {
            int third=(width-37)/3;
            for (size_t i=0;i<stage.model.pens.size() && i<Occlusion-PenChoice;++i) {
                auto &name=stage.model.pens[i].name;
                button(PenChoice+int(i),rect(12+int(i%3)*(third+5),top+int(i/3)*29,third,24),
                       name,s.at("pen_visibility").at(name));
            }
            top+=95;
        }
        text(rect(12,top,width-24,22),"Occlusion and strokes",accent);
        const string modes[]={"X-ray","Fade hidden","Visible only"};
        int third=(width-37)/3;
        for (int i=0;i<3;++i)
            button(Occlusion+i,rect(12+i*(third+5),top+28,third,26),modes[i],i==visibilityMode(s));
        slider(Weight,top+74,"Stroke width",s.at("stroke_scale"),.5,2.5,1.,"×",true,2,.05);
    }
    void pose(Stage &stage) {
        auto &scene=stage.state.at("scene");
        auto &joints=scene.at("pose");
        bool face=scene.at("model")!="hand";
        int top=0;
        if (face) {
            text(rect(12,0,width-24,22),"Head, neck and jaw",accent);
            auto angles=[&](const char *joint) {
                if (joints.contains(joint) && joints.at(joint).contains("rotation"))
                    return joints.at(joint).at("rotation").get<std::array<double,3>>();
                return std::array<double,3>{};
            };
            const string labels[]={"Head X  Pitch","Head Y  Yaw","Head Z  Roll","Neck X  Pitch","Neck Y  Yaw","Neck Z  Roll"};
            const double limits[]={45,60,45,35,45,35};
            int n=joints.contains("Neck")?6:3;
            for (int i=0;i<n;++i) {
                auto values=angles(i<3?"Head":"Neck");
                slider(Head+i,25+47*i,labels[i],values[i%3],-limits[i],limits[i],0,"°");
            }
            top=25+n*47;
            slider(JawKey,top,"Jaw opening",angles("Jaw")[0],0.,40.,0.,"°");
            top+=54;
            text(rect(12,top,width-157,24),"Expression and gaze",accent);
            button(Linked,rect(width-141,top,126,24),linked?"✓ Link eyelids":"○ Link eyelids",linked);
            auto expression=scene.value("expression",Json::object());
            for (int i=0;i<2;++i) {
                string label=i?"RightEyeOpenness":"LeftEyeOpenness";
                slider(EyeOpen+i,top+30+i*47,label,expression.value(label,1.)*100,0.,100.,100.,"%",true,0,1.);
            }
            top+=128;
            int mode=!scene.contains("gaze")?0:scene.at("gaze").empty()?1:2;
            const string names[]={"Forward","At camera","Target"};
            int third=(width-37)/3;
            for (int i=0;i<3;++i) button(Gaze+i,rect(12+i*(third+5),top,third,25),names[i],i==mode);
            top+=34;
            pad=rect(12,top,112,82);
            add(0,pad,"",fg,dark,edge,6);
            add(0,rect(68,top+6,1,70),"",fg,edge,none,0);
            add(0,rect(19,top+41,98,1),"",fg,edge,none,0);
            double gx=0.,gy=0.;
            if (mode==2) {
                auto delta=triple(scene.at("gaze").at("target"))-triple(stage.camera().at("target"));
                gx=clamp(delta.x/2.,-1.,1.);gy=clamp(delta.y/1.5,-1.,1.);
            }
            add(0,rect(63+integer(gx*46),top+36-integer(gy*32),11,11),"",fg,mode==2?0x528aff:0x556477,edge,6);
            if (mode==2) add(Pad,pad);
            text(rect(134,top+14,width-149,25),mode==2?"Drag the blue dot":"Choose Target",fg);
            text(rect(134,top+40,width-149,25),"Aim both eyes together",muted);
        } else {
            text(rect(12,0,width-24,24),"Use Camera to rotate the hand",muted);
        }
    }
    void plan(const Toolbar &tb,Stage &stage,const Json &spec,int w,int h,int galleryHeight=0) {
        dpi=tb.dpi;
        items.clear();
        masks.prepare(px(12));
        sliders={};
        width=std::min(322,integer(w/dpi)-20);
        x0=w-px(width+10);y0=tb.outer.bottom+px(6);
        outer={x0,y0,w-px(10),h-px(10)};
        body={x0,y0+px(80),outer.right,outer.bottom-px(7)};
        add(0,outer,"",fg,0x141a25,edge,11,0,true);
        add(0,rect(13,5,145,32),language::tr("Controls"),fg,none,none,0,-1,true);
        add(0,rect(width-153,5,99,32),"r"+stage.state.at("revision").dump(),muted,none,none,0,1,true);
        button(Close,rect(width-37,8,25,24),"×",false,true);
        const string captions[]={"Camera","Layers","Pose","Presets"};
        int bw=(width-36)/4;
        for (int i=0;i<4;++i)
            button(Tabs+i,rect(12+i*(bw+4),41,bw,27),captions[i],tab==i,true);
        int length=px(tab==0?560:pens?519:424);
        if (tab==3) length=px(galleryHeight);
        if (tab==2) {
            auto &scene=stage.state.at("scene");
            length=px(scene.at("model")=="hand"?62:scene.at("pose").contains("Neck")?617:476);
        }
        int screen=std::max(1L,body.bottom-body.top);
        overflow=std::max(0,length-screen);
        scroll=clamp(scroll,0,overflow);
        y0=body.top-scroll;
        if (tab==0) camera(stage);
        else if (tab==1) layers(stage,spec);
        else if (tab==2) pose(stage);
        if (overflow) {
            int thumb=std::max(px(20),screen*screen/length);
            scrollbar={outer.right-px(9),body.top,outer.right-px(2),body.bottom};
            int p=body.top+integer(double(scroll)*(screen-thumb)/overflow);
            add(Scroll,scrollbar);
            add(0,{scrollbar.left+px(1),p,scrollbar.right-px(1),p+thumb},"",fg,0x506483,none,3);
        }
    }
    void beginNumeric(int key) {
        const auto &slider=sliders.at(key);
        if (!slider.enabled) return;
        editing=key;
        typed=format(slider.value,slider.precision);
        overwrite=true;
    }
    void adjustment(Stage &stage,const Json &delta) {
        auto next=stage.state;
        if (!Controls::expression(delta,next,stage.model)) {invalid=true;return;}
        stage.state=std::move(next);
        stage.changed();
    }
    void commit(Stage &stage,int key,double value) {
        const auto &s=sliders.at(key);
        if (!s.enabled || !std::isfinite(value)) return;
        value=Controls::decimal(clamp(value,s.low,s.high),s.precision);
        auto &cam=stage.camera();
        if (key==Yaw) cam["yaw"]=value;
        else if (key==Pitch) cam["pitch"]=value;
        else if (key==Roll) cam["roll"]=value;
        else if (key==Focal) cam["fov"]=Controls::decimal(2*std::atan(12./value)/rad);
        else if (key==Fov) cam["fov"]=value;
        else if (key==Extent) cam["extent"]=value;
        else if (key==Weight) stage.state["stroke_scale"]=value;
        else if (key<Head) stage.state.at("layer_opacity").at(stage.model.layers.at(key-Opacity))=value/100.;
        else {
            Json d=Json::object();
            if (key>=EyeOpen) {
                if (linked || key==EyeOpen) d["left_eye_open"]=value/100.;
                if (linked || key==EyeOpen+1) d["right_eye_open"]=value/100.;
            } else {
                auto &joints=stage.state.at("scene").at("pose");
                string joint=key==JawKey?"Jaw":key<Neck?"Head":"Neck";
                int i=(key-Head)%3;
                double previous=joints.contains(joint) && joints.at(joint).contains("rotation")?
                    joints.at(joint).at("rotation").at(i).get<double>():0.;
                if (key==JawKey) d["jaw_angle"]=value-previous;
                else {
                    Json delta={0.,0.,0.};
                    delta[i]=value-previous;
                    d[key<Neck?"head_rot":"neck_rot"]=std::move(delta);
                }
            }
            adjustment(stage,d);
            return;
        }
        stage.changed();
    }
    void finishNumeric(Stage &stage,bool save) {
        int key=editing;
        editing=-1;
        if (!save || key<0 || overwrite) return;
        double value;
        auto end=std::from_chars(typed.data(),typed.data()+typed.size(),value,std::chars_format::fixed);
        if (end.ec==std::errc{} && end.ptr==typed.data()+typed.size()) commit(stage,key,value);
    }
    void character(char ch) {
        if (ch==8) {
            if (overwrite) typed.clear();
            else if (!typed.empty()) typed.pop_back();
            overwrite=false;
        } else if ((ch>='0' && ch<='9') || ch=='-' || ch=='.') {
            if (overwrite) {typed.clear();overwrite=false;}
            if (typed.size()<15) typed.push_back(ch);
        }
    }
    void move(Stage &stage,int x,int y,bool fine) {
        if (dragging==Sliders+1) {
            double gx=clamp((x-(pad.left+pad.right)*.5)/(.42*(pad.right-pad.left)),-1.,1.);
            double gy=clamp(((pad.top+pad.bottom)*.5-y)/(.40*(pad.bottom-pad.top)),-1.,1.);
            V p=triple(stage.camera().at("target"))+V{gx*2.,gy*1.5,2.5};
            auto next=stage.state;
            next.at("scene")["gaze"]={{"target",{Controls::decimal(p.x),Controls::decimal(p.y),Controls::decimal(p.z)}}};
            if (Controls::expression(Json::object(),next,stage.model)) {
                stage.state=std::move(next);
                stage.changed();
            } else invalid=true;
        } else if (dragging==Sliders) {
            int height=scrollbar.bottom-scrollbar.top;
            scroll=integer(clamp(startValue+double(y-startY)*(height+overflow)/std::max(1,height),0.,double(overflow)));
        } else if (dragging>=0) {
            auto &s=sliders.at(dragging);
            double width=std::max(1L,s.track.right-s.track.left-2*px(6));
            double value=fine ? startValue+(x-startX)*.1*(s.high-s.low)/width :
                                s.low+(x-s.track.left-px(6))*(s.high-s.low)/width;
            value=clamp(std::nearbyint(value/s.step)*s.step,s.low,s.high);
            if (std::abs(s.value-value)>1.e-9) commit(stage,dragging,value);
        }
    }
    void layer(Stage &stage,int index,bool alt) {
        auto &name=stage.model.layers.at(index);
        auto &vis=stage.state.at("layer_visibility");
        if (!alt) {
            solo=visibility=nullptr;
            stage.layer(index);
            return;
        }
        if (solo==name && !visibility.is_null()) {
            vis=visibility;
            solo=visibility=nullptr;
        } else {
            if (visibility.is_null()) visibility=vis;
            solo=name;
            for (auto &key:stage.model.layers) vis.at(key)=(key==name);
        }
        stage.changed();
    }
};
} // namespace lc
