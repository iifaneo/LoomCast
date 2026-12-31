#pragma once
#include "trial_rig.hpp"

namespace lc::calibration {
// Commit only to the transient preview. The active stage, user files and
// optimistic-lock baseline remain untouched until the editor commits a copy.
struct Trial {
    Review review;
    Ordered candidate=nullptr,stamp=nullptr;
    std::unique_ptr<Calibration::TrialPreview> preview;

    bool solve(const wstring &root,const Json &state,const Ordered &views,const Ordered &adjust) {
        if (!adjust.is_object() || views.empty() || views.size()>16 || visibilityMode(state)) return false;
        for (auto &v:views) if (v.at("fit_gaze")!=false ||
                               (v.contains("crown") && !v.at("crown").is_null())) return false;
        bool jaw=adjust.contains("Head.JawAngle[0]") || adjust.contains("Head.JawAngle[1]") || adjust.contains("Head.JawAngle[2]");
        Capture before(jaw);
        Triple span{};
        std::array<int,3> fields{};
        if (!adjust.empty()) {
            vector<string> keys=jaw?vector<string>{"Head.JawAngle[0]","Head.JawAngle[1]","Head.JawAngle[2]"}:
                                    vector<string>{"Head.NoseTip[2]","Head.Glabella[1]"};
            if (adjust.size()>keys.size()) return false;
            const Triple preset=jaw?Triple{8.,.04,.02}:Triple{.08,.04,0.};
            size_t i=0;
            for (const auto &[key,value]:adjust.items()) {
                auto entry=std::find(keys.begin(),keys.end(),key);
                if (entry==keys.end() || !value.is_number()) return false;
                int field=int(entry-keys.begin());
                double width=value.get<double>();
                // Only fit within the same tested deformation envelope as
                // the presets. The full fitter validates wider custom spans.
                if (!(width>0 && width<=preset[field])) return false;
                fields[i++]=field;
                span[field]=width;
            }
        }
        if (!review.build(root,state,views,&before)) return false;
        stamp=signature(state,before.original,views,adjust);
        if (adjust.empty()) return true;
        auto &nodes=before.dna.at("nodes");
        Feature base(nodes,jaw);
        BoundedFit solver(int(adjust.size()));
        // Match the parameter order in the document, including subsets.
        auto feature=[&](Triple x) {
            Triple delta{};
            for (size_t i=0;i<adjust.size();++i) delta[fields[i]]=x[i];
            return base.changed(delta,span);
        };
        Triple step{};
        if (!solver.run(step,[&](Triple x,BoundedFit::Residual &r) {
            auto f=feature(x);
            for (auto &sample:before.samples) if (!sample.trial(f,r)) return false;
            return true;
        })) return false;
        before.samples.clear();
        auto next=feature(step);
        auto changes=next.changes(nodes,adjust);
        Ordered limits=Ordered::array();
        int i=0;
        for (const auto &[key,value]:adjust.items())
            if (std::abs(step[i++])>.99999) limits.push_back(key);
        Deform fitted(next);
        {
            Review after;
            if (!after.build(root,state,views,&fitted)) return false;
            if (!before.records.finish(review,after,adjust,limits,changes)) return false;
        }
        if (!changes.empty()) {
            candidate=std::move(before.dna);
            for (auto &[key,value]:changes.items()) candidate.at("nodes").at(key)=value.at("after");
            preview=fitted.preview(root,state);
        }
        return true;
    }

    bool apply(const wstring &root,Stage &stage,Calibration &cal) {
        auto &draft=cal.draft;
        Ordered adjust;
        try {adjust=readAdjust(draft);}
        catch (const std::exception &e) {
            cal.invalidate();
            draft["summary"]=string("Trial failed. ")+e.what();
            return true;
        }
        if (!solve(root,stage.state,cal.views(),adjust)) return false;
        auto summary=review.summary();
        cal.invalidate();
        draft["summary"]=std::move(summary);
        draft["last_result"]=std::move(review.result);
        draft["candidate"]=std::move(candidate);
        draft["signature"]=std::move(stamp);
        cal.preview=std::move(preview);
        cal.ui.scroll=cal.ui.overflow;
        return true;
    }
};
} // namespace lc::calibration
