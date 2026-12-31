#pragma once
#include "state.hpp"
#include <charconv>

namespace lc {
// A small, transactional subset of StageManager. Only commit a fully checked
// request. Anything else stays unread on its socket for the full validator.
struct Controls {
    Json spec;

    static bool numeric(const Json &v,double lo=-1e6,double hi=1e6) {
        return v.is_number() && v.get<double>()>=lo && v.get<double>()<=hi;
    }
    static bool validSize(const Json &value) {
        if (!value.is_array() || value.size()!=2) return false;
        for (auto &n:value) if (!n.is_number_integer() || n<1 || n>16384) return false;
        return value.at(0).get<int>()*value.at(1).get<int>()<=40000000;
    }
    static bool ortho(const Json &cam) {
        return cam.at("lens")=="orthographic" || cam.at("lens")=="isometric";
    }
    static double decimal(double value,int precision=4) {
        // Python rounds a binary double to the closest decimal, ties to even.
        char buf[64];
        auto result=std::to_chars(buf,buf+sizeof(buf),value,std::chars_format::fixed,precision);
        require(result.ec==std::errc{}, "Invalid camera parameters");
        double n=0;
        auto parsed=std::from_chars(buf,result.ptr,n);
        require(parsed.ec==std::errc{},"Invalid camera parameters");
        return n;
    }
    static double distance(const Json &cam) {
        double extent=cam.at("extent"),fov=cam.at("fov");
        double base=extent/(2.*std::tan(fov*rad*.5));
        return cam.at("lens")=="fisheye"?std::max(.64*extent,base):base;
    }
    static bool provided(const Json &d,const char *k) {
        return d.contains(k) && !d.at(k).is_null();
    }
    static bool toggleLock(const Json &d,Json &out) {
        if (!provided(d,"lock_subject_size")) return true;
        if (!d.at("lock_subject_size").is_boolean()) return false;
        bool lock=d.at("lock_subject_size");
        auto &cam=out.at("scene").at("camera");
        if (!ortho(cam) && out.at("lock_subject_size")!=lock) {
            if (lock) {
                cam["extent"]=decimal(cam.at("distance").get<double>()*2*std::tan(cam.at("fov").get<double>()*rad*.5));
                cam.erase("distance");
            } else cam["distance"]=distance(cam);
        }
        out["lock_subject_size"]=lock;
        return true;
    }
    bool orbit(const Json &d,Json &out) const {
        auto &cam=out.at("scene").at("camera");
        if (provided(d,"lens")) {
            if (!d.at("lens").is_string()) return false;
            string lens=d.at("lens");
            if (!spec.at("lenses").contains(lens)) return false;
            cam["lens"]=lens;
            if (spec.contains("lens_angles") && spec.at("lens_angles").contains(lens)) {
                auto &ang=spec.at("lens_angles").at(lens);
                if (ang.is_array() && ang.size()==2) {
                    cam["yaw"]=ang.at(0);
                    cam["pitch"]=ang.at(1);
                    cam["roll"]=0.;
                }
            }
            cam.erase("distance");
            if (ortho(cam)) cam.erase("fov");
            else {
                cam["fov"]=spec.at("lenses").at(lens);
                if (!out.at("lock_subject_size").get<bool>()) cam["distance"]=distance(cam);
            }
        }
        for (auto key:{"yaw","pitch","roll","fov","focal_mm","extent","extent_scale","distance"})
            if (provided(d,key) && !numeric(d.at(key))) return false;
        for (auto key:{"yaw","pitch","roll"}) {
            if (!provided(d,key)) continue;
            double angle=cam.at(key).get<double>()+d.at(key).get<double>();
            if (key[0]=='p') cam[key]=decimal(clamp(angle,-90.,90.));
            else {
                double v=std::fmod(angle+180.,360.);
                v=(v<0 ? v+360. : v)-180.;
                cam[key]=decimal(v==-180. && angle>0 ? 180. : v);
            }
        }
        bool fish=cam.at("lens")=="fisheye";
        if (provided(d,"fov")) {
            if (ortho(cam)) return false;
            cam["fov"]=decimal(clamp(cam.at("fov").get<double>()+d.at("fov").get<double>(),
                                     fish?20.:2.,fish?180.:178.));
        }
        if (provided(d,"focal_mm")) {
            if (ortho(cam) || fish || !numeric(d.at("focal_mm"),5,400)) return false;
            cam["fov"]=decimal(clamp(2*std::atan(12./d.at("focal_mm").get<double>())/rad,2.,178.));
        }
        if (provided(d,"extent"))
            cam["extent"]=decimal(std::max(.1,cam.at("extent").get<double>()+d.at("extent").get<double>()));
        if (provided(d,"extent_scale")) {
            if (!numeric(d.at("extent_scale"),.1,10)) return false;
            cam["extent"]=decimal(std::max(.1,cam.at("extent").get<double>()*d.at("extent_scale").get<double>()));
        }
        if (provided(d,"distance")) {
            if (ortho(cam)) return false;
            cam["distance"]=decimal(std::max(.1,cam.value("distance",distance(cam))+d.at("distance").get<double>()));
            out["lock_subject_size"]=false;
        }
        if (provided(d,"target_delta")) {
            auto &td=d.at("target_delta");
            if (!td.is_array() || td.size()!=3) return false;
            for (int i=0;i<3;++i) {
                if (!numeric(td.at(i))) return false;
                auto &x=cam.at("target").at(i);
                x=decimal(x.get<double>()+td.at(i).get<double>(),5);
            }
        }
        for (auto k:{"show_layers","hide_layers"}) {
            if (!provided(d,k)) continue;
            if (!d.at(k).is_array()) return false;
            for (auto &item:d.at(k)) {
                if (!item.is_string() || !out.at("layer_visibility").contains(item.get<string>())) return false;
                out.at("layer_visibility").at(item.get<string>())=k[0]=='s';
            }
        }
        return true;
    }
    bool display(const Json &d,Json &out) const {
        if (provided(d,"view_profile")) {
            if (!d.at("view_profile").is_string()) return false;
            string name=d.at("view_profile");
            if (!spec.at("profiles").contains(name)) return false;
            out["pen_visibility"]=spec.at("profiles").at(name);
            out["view_profile"]=name;
        }
        for (auto key:{"pen_visibility","layer_visibility","layer_opacity"}) {
            if (!provided(d,key)) continue;
            auto &fields=d.at(key);
            if (!fields.is_object()) return false;
            for (auto &[name,v]:fields.items()) {
                if (!out.at(key).contains(name)) return false;
                if (!strcmp(key,"layer_opacity") ? !numeric(v,0,1) : !v.is_boolean()) return false;
                out.at(key).at(name)=v;
            }
        }
        if (provided(d,"pen_visibility")) {
            out["view_profile"]=nullptr;
            for (auto &[name,pens]:spec.at("profiles").items())
                if (pens==out.at("pen_visibility")) {out["view_profile"]=name;break;}
        }
        if (provided(d,"stroke_scale")) {
            if (!numeric(d.at("stroke_scale"),.5,2.5)) return false;
            out["stroke_scale"]=d.at("stroke_scale");
        }
        if (provided(d,"background_mode")) {
            if (!d.at("background_mode").is_string() || indexOf(backgrounds,d.at("background_mode"),-1)<0) return false;
            out["background_mode"]=d.at("background_mode");
        }
        if (provided(d,"export_preset")) {
            if (!d.at("export_preset").is_string() || indexOf(formats,d.at("export_preset"),-1)<0) return false;
            out["export_preset"]=d.at("export_preset");
        }
        if (provided(d,"occlusion_mode")) {
            auto &value=d.at("occlusion_mode");
            if (value!=modes[0] && value!=modes[1] && value!=modes[2]) return false;
            out["occlusion_mode"]=value;
        }
        return true;
    }
    static bool expression(const Json &d,Json &out,Model &model) {
        auto &scene=out.at("scene");
        if (provided(d,"detail_marks")) {
            auto &marks=d.at("detail_marks");
            if (!marks.is_array() || !model.details.load()) return false;
            Json selected=Json::array();
            for (auto &v:marks) {
                if (!v.is_string()) return false;
                if (!model.details.groups.count(v.get_ref<const string&>())) continue;
                if (std::find(selected.begin(),selected.end(),v)!=selected.end()) return false;
                selected.push_back(v);
            }
            if (selected.empty()) scene.erase("detail_marks");
            else scene["detail_marks"]=std::move(selected);
        }
        for (auto joint:{"Head","Neck"}) {
            auto key=!strcmp(joint,"Head")?"head_rot":"neck_rot";
            if (!provided(d,key)) continue;
            auto &values=d.at(key);
            if (!values.is_array() || values.size()!=3 || !scene.at("pose").contains(joint) ||
                !model.bindJaw()) return false;
            auto &part=scene.at("pose").at(joint);
            if (!part.contains("rotation")) part["rotation"]={0.,0.,0.};
            auto &angles=part.at("rotation");
            for (int i=0;i<3;++i) {
                if (!numeric(values.at(i))) return false;
                angles.at(i)=decimal(angles.at(i).get<double>()+values.at(i).get<double>(),3);
            }
        }
        if (provided(d,"jaw_angle")) {
            if (!numeric(d.at("jaw_angle")) || !model.bindJaw()) return false;
            auto &hinge=scene.at("pose")["Jaw"];
            if (!hinge.contains("rotation")) hinge["rotation"]={0.,0.,0.};
            auto &angle=hinge.at("rotation").at(0);
            angle=decimal(clamp(angle.get<double>()+d.at("jaw_angle").get<double>(),0.,45.),3);
        }
        for (auto &eye:model.motion) {
            const char *k=eye.side=="Left"?"left_eye_open":"right_eye_open";
            if (!provided(d,k)) continue;
            if (!numeric(d.at(k))) return false;
            double v=decimal(clamp(d.at(k).get<double>(),0.,1.));
            if (!eye.supports(v)) return false;
            scene["expression"][eye.side+"EyeOpenness"]=v;
        }
        bool mode=provided(d,"gaze_mode"),offset=provided(d,"gaze_offset");
        if (model.motion.empty()) return !mode && !offset && !provided(d,"left_eye_open") && !provided(d,"right_eye_open");
        if (mode) {
            auto &name=d.at("gaze_mode");
            if (name=="straight") scene.erase("gaze");
            else if (name=="camera") scene["gaze"]=Json::object();
            else if (name=="target") {
                if (!scene.contains("gaze") || !scene.at("gaze").contains("target")) {
                    V p=triple(scene.at("camera").at("target"));
                    scene["gaze"]={{"target",{p.x,p.y,p.z+2.5}}};
                }
            } else return false;
        }
        if (offset) {
            auto &delta=d.at("gaze_offset");
            if (!delta.is_array() || delta.size()!=3) return false;
            auto target=(scene.contains("gaze") && scene.at("gaze").contains("target")?
                         scene.at("gaze"):scene.at("camera")).at("target");
            for (int i=0;i<3;++i) {
                if (!numeric(delta.at(i))) return false;
                target.at(i)=decimal(target.at(i).get<double>()+delta.at(i).get<double>());
            }
            scene["gaze"]={{"target",target}};
        }
        if (scene.contains("gaze") && scene.at("gaze").contains("target")) {
            V target=triple(scene.at("gaze").at("target"));
            if (!model.jaw.blocks.empty()) target=model.jaw.pose.orientation(scene.at("pose")).local(target);
            for (auto &eye:model.motion) if (!eye.validTarget(target)) return false;
        }
        return true;
    }
    static bool allowed(const string &k,bool adjust) {
        if (k=="dna" || (k=="model" && adjust)) return true;
        for (auto key:{"pen_visibility","layer_opacity","view_profile","occlusion_mode",
                       "background_mode","stroke_scale","lock_subject_size"})
            if (k==key) return true;
        if (!adjust) return k=="size" || k=="layer_visibility" || k=="export_preset" || k=="expected_revision" || k=="source";
        for (auto key:{"yaw","pitch","roll","fov","focal_mm","extent","extent_scale","distance",
                       "lens","target_delta","show_layers","hide_layers","left_eye_open",
                       "right_eye_open","gaze_mode","gaze_offset","jaw_angle","head_rot","neck_rot","detail_marks"})
            if (k==key) return true;
        return false;
    }
    Json apply(Stage &stage,const wstring &root,bool adjust,const Json &body) {
        if (!body.is_object() || (adjust && (!body.contains("delta") || !body.at("delta").is_object()))) return nullptr;
        if (provided(body,"expected_revision")) {
            auto &expected=body.at("expected_revision");
            auto &actual=stage.state.at("revision");
            if (!expected.is_number_integer() || !numeric(expected,-2147483648.,2147483647.)) return nullptr;
            if (expected!=actual) {
                Json details={{"expected_revision",expected},{"current_revision",actual},{"current_state",stage.snapshot()}};
                string msg="Stage revision conflict. Expected revision="+expected.dump()+", current revision="+actual.dump();
                return {{"ok",false},{"error",{{"code","CONFLICT_OR_EXISTS"},{"message",msg},
                    {"hint","The artist may have adjusted the view. Call stage_get for the latest state before retrying."},{"details",details}}}};
            }
        }
        if (body.contains("source") && !body.at("source").is_string()) return nullptr;
        auto source=body.value("source",string("mcp"));
        if (source!="mcp" && source!="ui" && source!="init" && source!="preset") return nullptr;
        auto &d=adjust?body.at("delta"):body;
        for (auto it=d.begin();it!=d.end();++it)
            if (!allowed(it.key(),adjust) && (adjust || !it->is_null())) return nullptr;
        if (spec.is_null()) spec=readJson(root+L"geometry\\controls.json");
        Json out=stage.state;
        Stage replacement;
        auto &scene=out.at("scene");
        if (!adjust && provided(d,"size")) {
            if (!validSize(d.at("size"))) return nullptr;
            out["size"]=d.at("size");
        }
        bool swapModel=adjust && provided(d,"model") && d.at("model")!=scene.at("model");
        bool swapDna=provided(d,"dna") && d.at("dna")!=out.at("dna");
        if (swapDna) out["dna"]=d.at("dna");
        auto &names=spec.at("templates");
        bool workspace=stage.model.workspaceDna() && !swapDna && !swapModel && stage.model.editable();
        if (!workspace && std::find(names.begin(),names.end(),out.at("dna"))==names.end()) return nullptr;
        if (swapModel) {
            auto &old=scene.at("camera");
            if (!replacement.loadTemplate(root,out.at("dna"),d.at("model"),old.at("lens"))
                    || out.at("size")!=replacement.state.at("size")) return nullptr;
            auto &fresh=replacement.state.at("scene");
            auto &cam=fresh.at("camera");
            for (auto k:{"yaw","pitch","roll"}) cam[k]=old.at(k);
            if (!ortho(cam) && !out.at("lock_subject_size").get<bool>()) cam["distance"]=distance(cam);
            scene=std::move(fresh);
        } else if (swapDna && !replacement.catalogFor(root,out)) return nullptr;
        Model &target=swapModel || swapDna ? replacement.model:stage.model;
        if (!toggleLock(d,out) || (adjust && (!orbit(d,out) || !expression(d,out,target)))
                || !display(d,out)) return nullptr;
        if (visibilityMode(out) && !target.bindSight()) return nullptr;
        auto &cam=out.at("scene").at("camera");
        if (!numeric(cam.at("extent"),1e-5,1e6) || (cam.contains("distance") &&
                !numeric(cam.at("distance"),1e-5,1e7))) return nullptr;
        for (auto &x:cam.at("target")) if (!numeric(x)) return nullptr;
        Camera valid(cam,out.at("size").at(0),out.at("size").at(1));
        if (swapModel || swapDna) stage.model=std::move(replacement.model);
        stage.state=std::move(out);
        stage.changed(source);
        if (source=="mcp" || (!adjust && (source=="init" || source=="preset"))) stage.anchor=stage.state;
        return {{"ok",true},{"result",stage.snapshot()}};
    }
};
} // namespace lc
