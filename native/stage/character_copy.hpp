#pragma once
#include "workspace_rig.hpp"

namespace lc::workspace {
// Only the non-overwriting, built-in -> new workspace character path is
// handled here. Editing an existing character still uses dna_patch.
inline void holdDirectory(Handle &parent,const wstring &dir) {
    ensureDirectory(dir);
    parent.reset(CreateFileW(dir.c_str(),FILE_READ_ATTRIBUTES,FILE_SHARE_READ|FILE_SHARE_WRITE,
        nullptr,OPEN_EXISTING,FILE_FLAG_OPEN_REPARSE_POINT|FILE_FLAG_BACKUP_SEMANTICS,nullptr));
    BY_HANDLE_FILE_INFORMATION info{};
    require(parent.valid() && GetFileInformationByHandle(parent.h,&info) &&
            (info.dwFileAttributes&FILE_ATTRIBUTE_DIRECTORY) && !(info.dwFileAttributes&FILE_ATTRIBUTE_REPARSE_POINT),
            "The character folder is unavailable or linked");
}
struct CharacterLock {
    Handle parent,file;
    OVERLAPPED at{};
    CharacterLock(const Options &opt,const string &name) {
        const auto dir=opt.workspace+L"\\.locks";
        holdDirectory(parent,dir);
        const auto key=calibration::fingerprint(name).substr(0,16);
        const auto path=dir+L"\\dna_"+wide(key)+L".lock";
        file.reset(CreateFileW(path.c_str(),GENERIC_READ|GENERIC_WRITE,FILE_SHARE_READ|FILE_SHARE_WRITE,
                   nullptr,OPEN_ALWAYS,FILE_FLAG_OPEN_REPARSE_POINT,nullptr));
        BY_HANDLE_FILE_INFORMATION info{};
        require(file.valid() && GetFileInformationByHandle(file.h,&info) && info.nNumberOfLinks==1 &&
                !(info.dwFileAttributes&(FILE_ATTRIBUTE_DIRECTORY|FILE_ATTRIBUTE_REPARSE_POINT)),
                "Cannot lock the character");
        // Same byte as msvcrt.locking(LK_NBLCK, 1) in validation.file_lock.
        require(LockFileEx(file.h,LOCKFILE_EXCLUSIVE_LOCK|LOCKFILE_FAIL_IMMEDIATELY,0,1,0,&at)!=FALSE,
                "Another writer is saving that character. Try again");
        if (!info.nFileSizeLow && !info.nFileSizeHigh) file.write("0",1);
    }
    ~CharacterLock() { UnlockFileEx(file.h,0,1,0,&at); }
};

inline bool saveCopy(Stage &stage,const Options &opt,calibration::Calibration &cal,const string &name) {
    auto &draft=cal.draft;
    const auto builtin=readJson(opt.root+L"geometry\\controls.json").at("templates").get<vector<string>>();
    const auto source=stage.state.at("dna").get<string>();
    if (std::find(builtin.begin(),builtin.end(),source)==builtin.end()) return false;
    require(presets::validName(wide(name)),"Enter a valid name for the new copy");
    require(std::find(builtin.begin(),builtin.end(),identifiers::character(name))==builtin.end(),"Choose a new name to protect the built-in template");
    require(draft.at("candidate").is_object() && draft.at("signature").is_array(),"Run a trial fit that changes at least one value");

    // Re-solve from the unchanged template and current inputs. Never trust a
    // draft's candidate or suggested_patches as instructions to write files.
    cal.sync(stage);
    auto adjust=calibration::readAdjust(draft);
    calibration::Trial trial;
    if (!trial.solve(opt.root,stage.state,cal.views(),adjust)) return false;
    if (trial.stamp!=draft.at("signature") || trial.candidate!=draft.at("candidate")) {
        cal.invalidate();
        draft["summary"]="Character, views or points changed. Fit again";
        throw std::runtime_error("Trial results expired. Run a new fit");
    }
    trial.preview.reset();
    Json data=std::move(trial.candidate);
    data.at("character")=name;
    data.at("calibration")="uncalibrated";
    data.at("description")="Created from "+source+" in Calibration";
    Json state=stage.state;
    state["dna"]=name;
    const auto &scene=state.at("scene");
    Stage next;
    if (!bindTemplate(next,opt,builtin,data,name,scene.at("model"),scene.at("camera").at("lens")) ||
            !next.matches(state) || !presets::validRig(scene,next.model)) return false;
    next.state=std::move(state);
    next.changed();
    next.anchor=next.state;
    next.project();

    CharacterLock lock(opt,name);
    Handle parent;
    const auto dir=opt.workspace+L"\\dna";
    holdDirectory(parent,dir);
    auto path=dir+L"\\"+wide(name)+L".json";
    require(!presets::Paths::exists(path),"Character already exists. Rename it or update it in the editor");
    // Atomic create, no overwrite even if another application wins the race.
    presets::Paths::persist(path,data,false);
    next.model.stamp=Model::version(opt.workspace,name);
    require(next.model.workspaceDna(),"Copy saved but could not be loaded. Check the file");
    stage=std::move(next);
    cal.invalidate();
    draft["summary"]="Saved and switched to “"+name+"”";
    draft["suggestion"]=name+"_calibrated";
    draft["dest"]=draft.at("suggestion");
    return true;
}
} // namespace lc::workspace
