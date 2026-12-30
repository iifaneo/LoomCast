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
            "角色目录不可用或经过链接");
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
                "无法打开角色锁");
        // Same byte as msvcrt.locking(LK_NBLCK, 1) in validation.file_lock.
        require(LockFileEx(file.h,LOCKFILE_EXCLUSIVE_LOCK|LOCKFILE_FAIL_IMMEDIATELY,0,1,0,&at)!=FALSE,
                "正在写入同名角色，请稍后重试");
        if (!info.nFileSizeLow && !info.nFileSizeHigh) file.write("0",1);
    }
    ~CharacterLock() { UnlockFileEx(file.h,0,1,0,&at); }
};

inline bool saveCopy(Stage &stage,const Options &opt,calibration::Calibration &cal,const string &name) {
    auto &draft=cal.draft;
    const auto builtin=readJson(opt.root+L"geometry\\controls.json").at("templates").get<vector<string>>();
    const auto source=stage.state.at("dna").get<string>();
    if (std::find(builtin.begin(),builtin.end(),source)==builtin.end()) return false;
    require(presets::validName(wide(name)),"请指定有效的新副本名称");
    require(std::find(builtin.begin(),builtin.end(),name)==builtin.end(),"不能覆盖内置模板，请换一个名称");
    require(draft.at("candidate").is_object() && draft.at("signature").is_array(),"请先完成有参数变化的试算");

    // Re-solve from the unchanged template and current inputs. Never trust a
    // draft's candidate or suggested_patches as instructions to write files.
    cal.sync(stage);
    auto adjust=calibration::readAdjust(draft);
    calibration::Trial trial;
    if (!trial.solve(opt.root,stage.state,cal.views(),adjust)) return false;
    if (trial.stamp!=draft.at("signature") || trial.candidate!=draft.at("candidate")) {
        cal.invalidate();
        draft["summary"]="角色、镜头或标点已变化，请重新试算";
        throw std::runtime_error("试算结果已过期，请重新试算");
    }
    trial.preview.reset();
    Json data=std::move(trial.candidate);
    data.at("character")=name;
    data.at("calibration")="未校准";
    data.at("description")="由 "+source+" 经窗口校准创建";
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
    require(!presets::Paths::exists(path),"同名角色已存在，请更名或用完整编辑器更新");
    // Atomic create, no overwrite even if another application wins the race.
    presets::Paths::persist(path,data,false);
    next.model.stamp=Model::version(opt.workspace,name);
    require(next.model.workspaceDna(),"副本已写入，但无法载入，请检查角色文件");
    stage=std::move(next);
    cal.invalidate();
    draft["summary"]="已写入并切换到「"+name+"」";
    draft["suggestion"]=name+"_校准";
    draft["dest"]=draft.at("suggestion");
    return true;
}
} // namespace lc::workspace
