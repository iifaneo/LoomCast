#pragma once
#include "trial.hpp"

namespace lc::workspace {
// A workspace copy can share the original rig when every unrelated node
// matches. Unknown fields, legacy layouts and unsupported parameter changes
// are delegated to the complete DNA validator and geometry compiler.
inline bool compatible(const Json &data,const Json &base,const string &name) {
    if (data.size()!=base.size() || data.at("character")!=name || !data.at("description").is_string() ||
        data.at("format")!=base.at("format")) return false;
    for (auto k:{"version","detail_version"})
        if (!data.at(k).is_number_integer() || data.at(k)!=base.at(k)) return false;
    auto &refs=data.at("references");
    if (!refs.is_array()) return false;
    for (auto &item:refs) if (!item.is_string() || presets::trim(item.get<string>()).empty()) return false;
    if (data.at("calibration")!="uncalibrated" && (data.at("calibration")!="calibrated" || refs.empty())) return false;
    const auto &nodes=data.at("nodes"),&source=base.at("nodes");
    if (!nodes.is_object() || nodes.size()!=source.size()) return false;
    for (auto &[key,original]:source.items()) {
        auto &value=nodes.at(key);
        if (value.is_boolean()) return false;
        if (value==original) continue;
        if (key!="Head.JawAngle" && key!="Head.NoseTip" && key!="Head.Glabella") return false;
        V a=triple(value),b=triple(original);
        if (key=="Head.JawAngle") {
            if (std::abs(a.y)>1 || std::abs(a.x-b.x)>12 || std::abs(a.y-b.y)>.075 || std::abs(a.z-b.z)>.04) return false;
        } else if (a.x!=0 || std::abs(a.y-b.y)>.06 || std::abs(a.z-b.z)>.1) return false;
    }
    return true;
}

inline void replaceFeature(output::Report &source,const Json &nodes,bool jaw) {
    const auto &initial=source.data.at("dna").at("nodes");
    if (jaw ? initial.at("Head.JawAngle")==nodes.at("Head.JawAngle") :
              initial.at("Head.NoseTip")==nodes.at("Head.NoseTip") && initial.at("Head.Glabella")==nodes.at("Head.Glabella")) return;
    calibration::Deform edit(calibration::Feature(nodes,jaw));
    edit.prepare(source);
    for (auto &guide:source.model.guides) edit.amend(guide.points);
    if (jaw) {
        // Split the change in each sampled jaw curve into components parallel
        // and perpendicular to the hinge. This also updates future jaw angles.
        auto &joint=source.model.jaw;
        for (auto &block:joint.blocks) for (auto &curve:block.curves) {
            auto &points=curve.guide.points;
            for (size_t i=0;i<points.size();++i) {
                auto &vertex=curve.vertices[i];
                points[i]=vertex.center+vertex.radius;
            }
            edit.amend(points);
            for (size_t i=0;i<points.size();++i) {
                auto &vertex=curve.vertices[i];
                V delta=points[i]-(vertex.center+vertex.radius);
                V along=joint.axis*delta.dot(joint.axis);
                vertex.center=vertex.center+along;
                vertex.radius=vertex.radius+(delta-along);
            }
        }
        joint.previous=-1;
    } else {
        const Solid &head=calibration::cranium(source.model.sight);
        auto &report=source.report,&pins=report.at("anchors");
        for (string key:{"NoseTip","Glabella"}) {
            V point=triple(nodes.at("Head."+key));
            V ref=head.center+output::exactApply(head.basis,calibration::Feature::surface(head,0.,point.y));
            auto &pin=pins.at(key);
            pin["reference"]=output::xyz(ref);
            pin["relief"]=point.z;
            auto &measure=report.at("measurements").at(key);
            measure["offset"]=point.z;
            measure["distance"]=point.z*measure.at("unit").get<double>();
        }
        if (report.at("cranium").contains("brow_cross")) {
            auto &cross=report.at("cranium").at("brow_cross");
            V brow=triple(pins.at("Glabella").at("world")),ideal=triple(cross.at("ideal").at("world"));
            cross["offset_local"]=output::xyz(head.basis.transpose().apply(brow-ideal));
        }
    }
}

inline bool bindTemplate(Stage &next,const Options &opt,const vector<string> &builtins,Json data,
                         const string &name,const string &model,const string &lens) {
    for (const auto &base:builtins) {
        Stage reference;
        if (!reference.loadTemplate(opt.root,base,model,lens)) return false;
        if (!reference.model.bindSight()) return false;
        {
            output::Report source(reference);
            auto &original=source.data.at("dna");
            if (!compatible(data,original,name)) continue;
            if (data.at("nodes")!=original.at("nodes") && !reference.model.motion.empty()) {
                replaceFeature(source,data.at("nodes"),true);
                replaceFeature(source,data.at("nodes"),false);
                reference.model.fingerprints={};
            }
            source.data.at("report")=std::move(source.report);
            auto hash=calibration::fingerprint(data);
            original=std::move(data);
            source.data["fingerprint"]=std::move(hash);
            reference.model.printTable=source.data.dump();
        }
        reference.state["dna"]=name;
        next=std::move(reference);
        return true;
    }
    return false;
}

inline bool tryLoad(Stage &next,const Options &opt,const string &name,const string &model,const string &lens) {
    try {
        auto label=wide(name);
        if (!presets::validName(label)) return false;
        const auto &builtins=readJson(opt.root+L"geometry\\controls.json").at("templates").get<vector<string>>();
        if (std::find(builtins.begin(),builtins.end(),name)!=builtins.end()) return false;
        auto dir=opt.workspace+L"\\dna";
        Handle parent(CreateFileW(dir.c_str(),FILE_READ_ATTRIBUTES,FILE_SHARE_READ|FILE_SHARE_WRITE,
            nullptr,OPEN_EXISTING,FILE_FLAG_OPEN_REPARSE_POINT|FILE_FLAG_BACKUP_SEMANTICS,nullptr));
        BY_HANDLE_FILE_INFORMATION info{};
        if (!parent.valid() || !GetFileInformationByHandle(parent.h,&info) ||
            !(info.dwFileAttributes&FILE_ATTRIBUTE_DIRECTORY) || info.dwFileAttributes&FILE_ATTRIBUTE_REPARSE_POINT)
            return false;
        Handle file;
        file.open(dir+L"\\"+label+L".json");
        if (!GetFileInformationByHandle(file.h,&info) || info.nFileSizeHigh || info.nFileSizeLow>262144) return false;
        auto data=file.json(info.nFileSizeLow);
        if (data.contains("nodes")) identifiers::keyed(data.at("nodes"));
        if (data.contains("calibration") && data.at("calibration").is_string())
            data["calibration"]=identifiers::identifier(data.at("calibration"));
        Stage reference;
        if (!bindTemplate(reference,opt,builtins,std::move(data),name,model,lens)) return false;
        auto &time=info.ftLastWriteTime;
        reference.model.stamp={(uint64_t(time.dwHighDateTime)<<32)|time.dwLowDateTime,info.nFileSizeLow};
        if (!reference.model.current(opt.workspace,name)) return false;
        next=std::move(reference);
        return true;
    } catch (const std::exception &) {}
    return false;
}

inline bool loadFor(Stage &next,const Options &opt,const Json &state) {
    auto &scene=state.at("scene");
    if (!scene.at("camera").contains("lens")) return false;
    try {
        return tryLoad(next,opt,state.at("dna"),scene.at("model"),scene.at("camera").at("lens")) &&
               next.matches(state) && presets::validRig(scene,next.model);
    } catch (const std::exception &) {return false;}
}
} // namespace lc::workspace
