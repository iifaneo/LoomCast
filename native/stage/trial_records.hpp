#pragma once
#include "review.hpp"
#include <charconv>

namespace lc::calibration {
// core.validation.fingerprint sorts keys and distinguishes integers from
// floats. Keep the signature compatible with the editor's stale-write check.
inline void pythonJson(string &dest,const Json &item) {
    if (item.is_number_float()) {
        double x=item.get<double>();
        require(std::isfinite(x),"Trial parameters must be finite");
        bool decimal=x==0. || (std::abs(x)>=1.e-4 && std::abs(x)<1.e16);
        char text[48];
        auto p=std::to_chars(text,text+sizeof(text),x,decimal?std::chars_format::fixed:std::chars_format::scientific);
        require(p.ec==std::errc(),"Invalid trial parameters");
        dest.append(text,p.ptr);
        if (decimal && std::find(text,p.ptr,'.')==p.ptr) dest+=".0";
    } else if (item.is_object() || item.is_array()) {
        bool object=item.is_object(),first=true;
        dest+=object?'{':'[';
        for (auto &[key,value]:item.items()) {
            if (!first) dest+=',';
            first=false;
            if (object) {dest+=Json(key).dump();dest+=':';}
            pythonJson(dest,value);
        }
        dest+=object?'}':']';
    } else dest+=item.dump();
}
inline string fingerprint(const Json &item) {
    string data;
    pythonJson(data,item);
    output::Digest digest;
    digest.update(data.data(),data.size());
    return digest.finish();
}
inline Json viewPayload(const Ordered &views) {
    Json payload=Json::array();
    for (auto &v:views) {
        Json entry={{"size",v.at("size")},{"scene",v.at("scene")}};
        if (v.at("image_path").is_string()) entry["image"]=v.at("image_path");
        for (auto group:groups) if (!v.at(group).empty()) entry[group]=v.at(group);
        if (v.at("fit_gaze")!=false && !v.at("fit_gaze").is_null()) entry["fit_gaze"]=v.at("fit_gaze");
        payload.push_back(std::move(entry));
    }
    return payload;
}
inline Json signature(const Json &state,const string &original,const Ordered &views,const Ordered &adjust) {
    return Json::array({state.at("dna"),original,fingerprint(viewPayload(views)),fingerprint(adjust)});
}

struct TrialRecords {
    using Keys=vector<string>;
    vector<Keys> used,hair;
    static bool contains(const Keys &keys,const string &name) {
        return std::find(keys.begin(),keys.end(),name)!=keys.end();
    }
    static void count(Ordered &stats,const Ordered &point,int n,const string &name) {
        stats["total"]=stats.at("total").get<int>()+1;
        if (!point.at("excluded_before").is_null() || !point.at("excluded_after").is_null()) return;
        stats["comparable"]=stats.at("comparable").get<int>()+1;
        for (string metric:{"before_px","after_px"}) {
            const auto &value=point.at(metric);
            auto &maximum=stats.at("max_"+metric);
            if (maximum.is_null() || value>maximum.at("error"))
                maximum={{"view",n},{"point",name},{"error",value}};
        }
    }
    // Merge the two measured states without overwriting the original pins
    // or counting points that were hidden in either view as comparable.
    bool finish(Review &before,const Review &after,const Ordered &adjust,const Ordered &limits,
                const Ordered &changes,const Ordered *gazeWarnings=nullptr) const {
        auto &result=before.result;
        auto &report=result.at("report");
        const auto &updated=after.result.at("report");
        report["limits_reached"]=limits;
        report["changes"]=changes;
        report["adjust"]=adjust;
        const auto &eye=updated.at("eye_calibration");
        if (eye.at("before")!=report.at("eye_calibration").at("before")) return false;
        report["eye_calibration"]=eye;
        report["lid_calibration"]=updated.at("lid_calibration");
        auto &warnings=report.at("warnings");
        warnings=gazeWarnings?*gazeWarnings:Ordered::array();
        if (!eye.at("fields").at("Eye.IrisSolidAngle").at("evidence").empty())
            warnings.push_back("Iris edges were used for review only. Include Eye.IrisSolidAngle in adjust to calibrate them");
        if (!limits.empty()) {
            string msg;
            for (auto &key:limits) {if (!msg.empty()) msg+=", ";msg+=key.get<string>();}
            warnings.push_back("Change limit reached. Check registration and evidence for "+msg);
        }
        auto &stats=report.at("errors_px");
        for (auto &st:stats) st={{"total",0},{"comparable",0},{"max_before_px",nullptr},{"max_after_px",nullptr}};
        auto &changed=result.at("visibility_changed");
        int active=0;
        auto &rows=report.at("views");
        for (size_t i=0;i<rows.size();++i) {
            auto &row=rows.at(i);
            const auto &next=updated.at("views").at(i);
            int n=int(i+1);
            for (auto k:{"face","irises","canthi"}) row.at(k)=next.at(k);
            for (auto &[name,p]:row.at("points").items()) {
                auto &q=next.at("points").at(name);
                string group=p.at("group"),prefix="View "+std::to_string(n);
                bool moved=p.at("in_frame")!=q.at("in_frame") || p.at("blocked_by")!=q.at("blocked_by");
                for (auto k:{"excluded_after","after","after_px","delta_px","in_frame","blocked_by"})
                    p.at(k)=q.at(k);
                p["visibility_changed"]=moved;
                bool use=contains(used.at(i),name);
                p["used"]=use;
                const auto &a=p.at("excluded_before"),&b=p.at("excluded_after");
                if (use) {
                    if (!gazeWarnings && (!a.is_null() || !b.is_null())) return false;
                    ++active;
                    p["role"]="Fitted";
                    count(stats.at("used"),p,n,name);
                    if (gazeWarnings && !p.at("after_px").is_null() && p.at("after_px")>p.at("sigma"))
                        warnings.push_back(prefix+" residual for "+name+" exceeds uncertainty. Check socket, gaze and center");
                } else if (!gazeWarnings && group=="observed" && a.is_null())
                    p["role"]=contains(hair.at(i),name)?"Outer hair is excluded from head and neck fitting":"Excluded from this independent calibration pass";
                count(stats.at(group),p,n,name);
                if (moved) {
                    warnings.push_back(prefix+" visibility or frame status changed for "+name);
                    changed.push_back({{"view",n},{"point",name},{"in_frame",p.at("in_frame")},
                                       {"blocked_by",p.at("blocked_by")}});
                }
                if (group!="observed" && (!a.is_null() || !b.is_null())) {
                    auto &why=b.is_null()?a:b;
                    warnings.push_back(prefix+" cannot use "+name+" for "+p.at("role").get<string>()+". "+why.get<string>());
                } else if (group=="check" && p.at("after_px").get<double>()>p.at("before_px").get<double>()+1.e-5)
                    warnings.push_back("View "+std::to_string(n)+" holdout error increased for "+name+". Check measurement precision");
            }
        }
        report["active_points"]=before.active=active;
        for (auto key:{"active_points","adjust","changes","errors_px","eye_calibration","lid_calibration","warnings","limits_reached"})
            result.at(key)=report.at(key);
        auto &patches=result.at("suggested_patches");
        for (const auto &[key,item]:changes.items())
            patches.push_back({{"key",key},{"expected_before",item.at("before")},{"after",item.at("after")}});
        return true;
    }
};
} // namespace lc::calibration
