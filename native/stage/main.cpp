// LoomCast resident desktop canvas. The full editor takes over the same session on demand.
#include "state.hpp"
#include "panel.hpp"
#include "bridge.hpp"
#include "diagnostics.hpp"
#include "drag.hpp"
#include "character_copy.hpp"
#include "dialogs.hpp"
#include "print_worker.hpp"
#include "band_workers.hpp"

namespace lc {
constexpr UINT toastTimer=21, hintTimer=22, dragTimer=23,referenceTimer=24;
constexpr int hotOverlay=61,hotPin=62;
constexpr UINT switchEditor=WM_APP+21;
constexpr UINT runChecks=WM_APP+22;
constexpr UINT frameTimer=25,characterTimer=26,collectPrint=31;
constexpr UINT testFrame=WM_APP+27;
constexpr UINT testImage=WM_APP+25,testCalibration=WM_APP+26;

int runEditor(const Options &opt) {
    auto path=opt.root+editorName;
    wstring command=GetCommandLineW();
    STARTUPINFOW startup{sizeof startup};
    PROCESS_INFORMATION info{};
    require(CreateProcessW(path.c_str(),command.data(),nullptr,nullptr,FALSE,0,nullptr,nullptr,
                &startup,&info)!=FALSE,"Cannot launch the LoomCast editor");
    CloseHandle(info.hThread);
    WaitForSingleObject(info.hProcess,INFINITE);
    DWORD status;
    GetExitCodeProcess(info.hProcess,&status);
    CloseHandle(info.hProcess);
    return int(status);
}

struct Window {
    Options opt;
    Settings settings;
    Stage stage;
    Controls controls;
    Raster raster;
    Surface surface;
    BandWorkers bands;
    Toolbar toolbar;
    Panel panel;
    presets::Gallery gallery;
    calibration::Calibration cal;
    QuickExport quick;
    output::Clipboard clipboard;
    Ipc ipc;
    Bridge bridge;
    output::PrintWorker writer;
    bool closeWhenIdle=false;
    HWND hwnd=nullptr;
    bool ready=false, overlay=false, overlayHot=false, pinHot=false, painting=false;
    bool queued=false,modelDirty=false,dragging=false;
    bool monitoring=false;
    double retryDna=0;
    std::array<uint64_t,2> retryStamp{};
    double frameDue=0;
    int64_t shownRevision=0,frameCount=0;
    int action=0, pressed=-1;
    POINT origin{};
    RECT startRect{};
    Json initial;
    string drafts="{}";
    wstring dropped;
    RECT canvasBounds{};
    int regionMode=-1;
    bool fileCurrent() const {
        return !stage.model.workspaceDna() ||
               stage.model.current(opt.workspace,stage.state.at("dna").get_ref<const string&>());
    }
    void invalidateFit() {
        if (!cal.draft.is_object()) return;
        cal.invalidate();
        cal.draft["summary"]="Character changed. Fit again";
        cal.save(drafts);
    }
    bool reloadCharacter() {
        Stage next;
        if (!workspace::loadFor(next,opt,stage.state)) return false;
        stage.model=std::move(next.model);
        retryDna=0;
        invalidateFit();
        queueFrame();
        return true;
    }
    bool applyPreset(const Json &record) {
        auto out=stage.state;
        if (!presets::prepare(out,opt.root,controls,record)) return false;
        Stage next;
        if (next.catalogFor(opt.root,out)) {
            if (!presets::validRig(out.at("scene"),next.model)) return false;
        } else if (!workspace::loadFor(next,opt,out)) return false;
        next.state=std::move(out);
        next.changed("preset");
        next.anchor=next.state;
        next.project();
        stage=std::move(next);
        return true;
    }
    Json applyUpdate(bool adjust,Json data) {
        identifiers::settings(data);
        const auto &delta=adjust && data.contains("delta")?data.at("delta"):data;
        if (delta.contains("dna") && delta.at("dna").is_string() && delta.at("dna")!=stage.state.at("dna") &&
            (!delta.contains("model") || delta.at("model")==stage.state.at("scene").at("model")) &&
            (!Controls::provided(data,"expected_revision") || data.at("expected_revision")==stage.state.at("revision"))) {
            Stage next;
            Json proposed=stage.state;
            proposed["dna"]=delta.at("dna");
            if (workspace::loadFor(next,opt,proposed)) {
                next.state=std::move(proposed);next.anchor=stage.anchor;
                auto result=controls.apply(next,opt.root,adjust,data);
                if (!result.is_null() && result.at("ok")==true) stage=std::move(next);
                return result;
            }
        }
        return controls.apply(stage,opt.root,adjust,data);
    }
    void monitorCharacter() {
        if (monitoring==stage.model.workspaceDna()) return;
        monitoring=stage.model.workspaceDna();
        if (monitoring) SetTimer(hwnd,characterTimer,750,nullptr);
        else KillTimer(hwnd,characterTimer);
    }
    void bootstrap() {
        bridge.launch(opt.root,opt.workspace,ipc,{{"command","bootstrap"},{"settings",settings.json()},
             {"dna",opt.dna},{"model",opt.model},{"lens",opt.lens}});
        WaitForSingleObject(bridge.process.h,INFINITE);
        auto code=bridge.finish();
        if (code==43) {
            Packet header{};
            bridge.packet.read(&header,sizeof header);
            throw std::runtime_error(bridge.packet.json(header.length).at("error").get<string>());
        }
        require(code==42,"Cannot load workspace character");
        auto meta=stage.model.load(bridge.packet,true);
        stage.state=std::move(meta.at("state"));
        stage.anchor=std::move(meta.at("anchor"));
        bridge.packet.reset();
        bridge.ready.reset();
    }
    void clipMargins(int bg) {
        int x=integer(raster.ox),y=integer(raster.oy);
        RECT next{x,y,raster.rightEdge,surface.h-y};
        int mode=!bg ? 0 : overlay ? 1 : 2+(toolbar.toast>=0?1:0)+(toolbar.hint>=0?2:0);
        if (panel.visible && mode>=2) mode+=4;
        if (quick.visible && mode>=2) mode+=8;
        if (cal.ui.visible && mode>=2) mode+=16;
        if (EqualRect(&next,&canvasBounds) && regionMode==mode) return;
        canvasBounds=next;
        regionMode=mode;
        if (!mode || (!x && !y)) {SetWindowRgn(hwnd,nullptr,FALSE);return;}
        HRGN area=CreateRectRgnIndirect(&next);
        auto include=[&](RECT rect,int radius) {
            auto extra=CreateRoundRectRgn(rect.left,rect.top,rect.right+1,rect.bottom+1,radius,radius);
            CombineRgn(area,area,extra,RGN_OR);
            DeleteObject(extra);
        };
        if (overlay) {
            int d=toolbar.px(12);
            include({d,d,d+toolbar.labels[10].w+toolbar.px(24),d+toolbar.px(30)},d);
        } else {
            include(toolbar.outer,toolbar.px(20));
            if (panel.visible) include(panel.outer,toolbar.px(22));
            if (cal.ui.visible) include(cal.ui.outer,toolbar.px(22));
            if (quick.visible) include(quick.outer,toolbar.px(20));
            if (toolbar.hint>=0) include(toolbar.messageRect(raster,Toolbar::tooltip(toolbar.hint),
                toolbar.outer.bottom+toolbar.px(6),toolbar.buttons[toolbar.hint].left),toolbar.px(14));
            if (toolbar.toast>=0) include(toolbar.messageRect(raster,toolbar.toast,
                surface.h-toolbar.toastHeight),toolbar.px(14));
        }
        if (!SetWindowRgn(hwnd,area,FALSE)) DeleteObject(area);
    }
    bool diagnostics() const {return opt.inspect || opt.bench || opt.smoke || opt.offscreen;}
    void draw(HDC target) {
        int bg=stage.background();
        unsigned opacity=cal.ui.visible && cal.draft.at("visible").get<bool>()?cal.draft.at("opacity").get<unsigned>():0;
        bands.draw(raster,surface,target,[&](Raster &strip,int y) {
            strip.render(raster,y,bg,overlay,toolbar.dpi,[&](auto *row,int at,int w,int h) {
                if (opacity) cal.image.row(row,at,w,h,opacity);
            });
            cal.marks(strip);
            cal.ui.draw(strip,toolbar);
            panel.draw(strip,toolbar);
            gallery.draw(strip,panel);
            quick.draw(strip,toolbar);
            toolbar.draw(strip,settings.pinned,overlay,overlayHot,settings.format,panel.visible,cal.ui.visible);
        });
    }
    void paint() {
        PAINTSTRUCT ps{};
        HDC dest=BeginPaint(hwnd,&ps);
        try {
            if (ready && !bridge.visible && !surface.buffered && surface.w && raster.sourceWidth) draw(dest);
        } catch (...) {
            EndPaint(hwnd,&ps);
            throw;
        }
        EndPaint(hwnd,&ps);
    }
    void hotkeys(bool on) {
        if (!on) {
            if (overlayHot) UnregisterHotKey(hwnd,hotOverlay);
            if (pinHot) UnregisterHotKey(hwnd,hotPin);
            overlayHot=pinHot=false;
        } else if (!diagnostics()) {
            overlayHot=RegisterHotKey(hwnd,hotOverlay,MOD_CONTROL|MOD_SHIFT|MOD_NOREPEAT,'O')!=FALSE;
            pinHot=RegisterHotKey(hwnd,hotPin,MOD_CONTROL|MOD_SHIFT|MOD_NOREPEAT,'T')!=FALSE;
        }
    }
    // Acknowledge every IPC revision immediately. Paint the newest committed
    // state once per frame, without restarting the timer on each new request.
    // Frequent socket messages can starve WM_TIMER, so also enforce a deadline.
    void queueFrame() {
        modelDirty=true;
        if (queued) return;
        frameDue=now()+12;
        queued=SetTimer(hwnd,frameTimer,10,nullptr)!=0;
        if (!queued) render();
    }
    void render(bool rebuild=true) {
        if (!ready || painting || bridge.visible) return;
        monitorCharacter();
        if (queued) {KillTimer(hwnd,frameTimer);queued=false;}
        rebuild=rebuild || modelDirty;
        painting=true;
        try {
            RECT client;
            GetClientRect(hwnd,&client);
            int w=client.right,h=client.bottom;
            if (w>0 && h>0 && !IsIconic(hwnd)) {
                if (rebuild || stage.drawing.lines.empty()) stage.project();
                modelDirty=false;
                int bg=stage.background();
                surface.prepare(hwnd,w,h,!bg);
                toolbar.layout(w);
                quick.plan(toolbar,w,h);
                toolbar.toastHeight=quick.visible?h-quick.outer.top+toolbar.px(38):toolbar.px(64);
                if (panel.invalid) {
                    toolbar.toast=24;
                    panel.invalid=false;
                    SetTimer(hwnd,toastTimer,1800,nullptr);
                }
                if (cal.ui.visible) {
                    if (w<toolbar.px(786) && settings.hud) {settings.hud=false;settings.save(opt);}
                    calibration::updateLandmark(stage,cal);
                    cal.plan(toolbar,w,h);
                    orderReference(w,h);
                }
                if (settings.hud && !overlay && stage.nativePanel(panel.tab)) {
                    if (controls.spec.is_null()) controls.spec=readJson(opt.root+L"geometry\\controls.json");
                    panel.visible=true;
                    if (panel.tab==3 && !gallery.ready) gallery.list(opt.workspace,hwnd);
                    panel.plan(toolbar,stage,controls.spec,w,h,gallery.length());
                    if (panel.tab==3) gallery.plan(panel);
                } else if (panel.visible) panel.hide();
                if (gallery.ready && (!panel.visible || panel.tab!=3)) gallery.clear();
                const int left=cal.ui.visible ? cal.ui.outer.right+toolbar.px(10) : 0;
                const int right=cal.ui.visible && panel.visible ? w-panel.outer.left+toolbar.px(10) : 0;
                if (cal.project(stage,rebuild))
                    raster.plan(cal.preview->drawing,cal.preview->model,stage.state,w,h,toolbar.dpi,left,right);
                else {
                    raster.plan(stage.drawing,stage.model,stage.state,w,h,toolbar.dpi,left,right);
                    if (cal.showing() && !bridge.active()) PostMessageW(hwnd,switchEditor,1,0);
                }
                clipMargins(bg);
                if (surface.buffered) draw(surface.dc);
                surface.present(hwnd,bg,settings.opacity);
                shownRevision=stage.state.at("revision").get<int64_t>();
                ++frameCount;
            }
        } catch (...) {
            painting=false;
            throw;
        }
        painting=false;
    }
    void toast(int i) {
        toolbar.toast=i;
        regionMode=-1;
        SetTimer(hwnd,toastTimer,1700,nullptr);
        render(false);
    }
    void notice(const string &s) {
        TextMasks text;
        text.prepare(toolbar.px(12));
        auto label=text.get(language::message(s));
        if (!label) return;
        toolbar.notice=*label;
        toast(Toolbar::custom);
    }
    void adjustPosition(bool rescale) {
        int scale=GetDpiForWindow(hwnd);
        toolbar.load(opt.root+L"geometry\\",scale);
        RECT r=settings.geometry(scale/96.,diagnostics());
        SetWindowPos(hwnd,settings.pinned?HWND_TOPMOST:HWND_NOTOPMOST,
                     r.left,r.top,r.right-r.left,r.bottom-r.top,
                     SWP_NOACTIVATE|(rescale?0:SWP_NOMOVE|SWP_NOSIZE));
    }
    void setOverlay(bool enabled) {
        overlay=enabled && overlayHot;
        if (overlay) {settings.hud=false;quick.hide();closeCalibration();}
        const auto ex=GetWindowLongPtrW(hwnd,GWL_EXSTYLE);
        SetWindowLongPtrW(hwnd,GWL_EXSTYLE,overlay ? ex|WS_EX_TRANSPARENT : ex&~WS_EX_TRANSPARENT);
        toolbar.hover=toolbar.hint=-1;
    }
    void toggleOverlay() {
        if (!overlayHot && !overlay) {toast(11);return;}
        setOverlay(!overlay);
        if (!overlay && !diagnostics()) SetForegroundWindow(hwnd);
        render(false);
    }
    void togglePin() {
        settings.pinned=!settings.pinned;
        adjustPosition(false); settings.save(opt);
        render(false);
    }
    void savePosition() {
        if (!ready || diagnostics() || IsIconic(hwnd)) return;
        settings.capture(hwnd);
        settings.save(opt);
    }
    void beginEdit(const string &command,Json update=nullptr) {
        if (bridge.active() || dragging || dialogs::active) return;
        finishPrint();
        savePosition();
        ipc.paused=true;
        toolbar.hint=toolbar.hover=-1;
        hotkeys(false);
        if (GetCapture()==hwnd) ReleaseCapture();
        action=0; pressed=-1;
        try {
            panel.finishNumeric(stage,true);
            if (stage.model.workspaceDna())
                retryStamp=Model::version(opt.workspace,stage.state.at("dna").get_ref<const string&>());
            cal.save(drafts);
            ipc.watch(false);
            bridge.launch(opt.root,opt.workspace,ipc,{{"state",stage.snapshot()},{"anchor",stage.anchor},
                {"command",command},{"settings",settings.json()},{"overlay",overlay},
                {"panel",panel.snapshot()},{"quick",quick.snapshot()},{"action",std::move(update)},
                {"gallery",gallery.snapshot()},{"offscreen",opt.offscreen},{"calibrating",cal.ui.visible},
                {"resident",stage.model.sight.bodies.empty()?Json(nullptr):
                    Json{{"dna",stage.state.at("dna")},{"scene",stage.state.at("scene")}}},
                {"image",utf8(dropped)},{"drafts",drafts}});
            dropped.clear();
            SetTimer(hwnd,pollEditor,25,nullptr);
            toast(command=="ipc" || command=="controls" || command=="quick" || command=="preset" ||
                  command=="trial" || command=="reload"?22:12);
        } catch (...) {
            dropped.clear();
            if (panel.tab>=2 && settings.hud) panel.tab=0;
            bridge.packet.reset(); bridge.ready.reset();
            if (ipc.active()) {
                for (auto &peer:ipc.peers) closeSocket(peer.socket);
                ipc.peers.clear();
                ipc.watch(true);
            }
            ipc.paused=false;
            hotkeys(true);
            setOverlay(overlay);
            if (cal.showing() && !cal.preview->valid(stage)) cal.draft["preview"]=false;
            toast(14);
        }
    }
    void pollEdit() {
        if (!bridge.active()) return;
        if (!bridge.visible && bridge.hasShown()) {
            // An interactive editor now owns its own window and unsaved
            // changes. Do not close a later session when it returns.
            closeWhenIdle=false;
            bridge.visible=true;
            closeCalibration();
            ShowWindow(hwnd,SW_HIDE);
            surface.release();
        }
        if (!bridge.exited()) return;
        KillTimer(hwnd,pollEditor);
        DWORD code=bridge.finish();
        if (code==0) {ready=false;DestroyWindow(hwnd);return;}
        string feedback;
        if (code==43) {
            retryDna=now()+15000;
            try {
                Packet header{};
                bridge.packet.read(&header,sizeof header);
                feedback=bridge.packet.json(header.length).at("error").get<string>();
            } catch (const std::exception &) {}
        }
        if (code==42) {
            try {
                Stage next;
                auto meta=next.model.load(bridge.packet,true);
                std::unique_ptr<calibration::Calibration::TrialPreview> trial;
                if (meta.value("trial_preview",false)) {
                    trial=std::make_unique<calibration::Calibration::TrialPreview>();
                    trial->model.load(bridge.packet);
                    trial->scene=meta.at("state").at("scene");
                    trial->dna=meta.at("state").at("dna");
                }
                next.state=std::move(meta.at("state"));
                next.anchor=std::move(meta.at("anchor"));
                // An export or preset can return a fully compatible built-in
                // scene. Restore its editable controls, never a stale pose.
                try {
                    Stage full;
                    if (full.catalogFor(opt.root,next.state)) next.model=std::move(full.model);
                } catch (const std::exception &) {} // the received geometry is still valid
                next.project();
                Settings updated=settings;
                updated.read(meta.at("settings"));
                string saved=meta.value("drafts",string("{}"));
                overlay=meta.value("overlay",false);
                if (meta.contains("panel")) panel.restore(meta.at("panel"));
                if (meta.contains("gallery")) gallery.restore(meta.at("gallery"));
                if (meta.contains("quick")) quick.restore(meta.at("quick"));
                feedback=meta.value("feedback",string());
                bool refreshed=stage.model.workspaceDna() && stage.state.at("dna")==next.state.at("dna") &&
                               stage.model.stamp!=next.model.stamp;
                stage=std::move(next);
                retryDna=0;
                settings=updated;
                language::chinese=settings.chinese;
                drafts=std::move(saved);
                if (!cal.ui.visible) {cal.draft=nullptr;cal.preview.reset();}
                else if (meta.value("trial",false)) cal.received(drafts,std::move(trial));
                else if (refreshed) invalidateFit();
                toolbar.toast=-1;
            } catch (const std::exception &) {
                // Keep the last valid stage alive if the editor failed while writing.
                code=1;
            }
        }
        bridge.packet.reset();
        if (closeWhenIdle) {
            // A headless operation can acknowledge its last IPC request
            // before its state packet is complete. Honor the user's close
            // once the child has exited and its changes have been read.
            SendMessageW(hwnd,WM_CLOSE,0,0);
            return;
        }
        if (code!=42 && panel.tab>=2 && settings.hud) panel.tab=0;
        if (code!=42 && cal.showing() && !cal.preview->valid(stage)) cal.draft["preview"]=false;
        ipc.paused=false;
        ipc.watch(true);
        hotkeys(true);
        bool lostOverlay=overlay && !overlayHot;
        setOverlay(overlay);
        ready=false;
        adjustPosition(true);
        ready=true;
        render();
        ShowWindow(hwnd,SW_SHOWNOACTIVATE);
        if (!overlay && !diagnostics()) SetForegroundWindow(hwnd);
        if (code==43 && !feedback.empty()) notice(feedback);
        else if (code!=42) toast(14);
        else if (lostOverlay) toast(11);
        else if (!feedback.empty()) notice(feedback);
    }
    void copyResult(Json &answer,output::ClipboardImage &image) {
        // A committed output must never be repeated because a different app
        // temporarily owns the clipboard.
        auto size=image.png.size();
        bool ok=false;
        try {ok=!diagnostics() && clipboard.put(hwnd,std::move(image));}
        catch (const std::exception &) {}
        image=output::ClipboardImage{};
        auto &result=answer["result"]["clipboard"];
        result={{"copied",ok},{"backend","win32"}};
        if (ok) result["bytes"]=size;
        else result["error"]="Clipboard unavailable";
    }
    void quickFeedback(const Json &answer,bool save) {
        auto &result=answer.at("result");
        if (save) {
            quick.hide();
            notice("Exported to projections/"+result.at("name").get<string>());
        } else notice(result.at("clipboard").at("copied").get<bool>()?
                      "Copied to clipboard":"Clipboard unavailable (PNG saved)");
    }
    void finishPrint() {
        if (!writer.active()) return;
        KillTimer(hwnd,output::exportTimer);
        writer.thread.join();
        auto answer=std::move(writer.answer);
        if (!writer.error.empty() || answer.is_null()) {
            writer.image=output::ClipboardImage{};
            if (writer.error.empty()) writer.error="Cannot complete export";
            if (writer.sender==output::PrintWorker::Peer)
                ipc.finishExport({{"ok",false},{"error",{{"code","VALIDATION_ERROR"},{"message",writer.error}}}});
            else notice("Export failed · "+writer.error);
        } else {
            if (writer.copy) copyResult(answer,writer.image);
            if (writer.sender==output::PrintWorker::Peer) ipc.finishExport(answer);
            else quickFeedback(answer,writer.sender==output::PrintWorker::QuickSave);
        }
        if (closeWhenIdle) PostMessageW(hwnd,WM_CLOSE,0,0);
        else SetTimer(hwnd,collectPrint,100,nullptr);
    }
    Json publish(const Json &data,output::PrintWorker::Sender id=output::PrintWorker::Peer) {
        output::Options options;
        if (!fileCurrent() || !options.parse(data)) return nullptr;
        finishPrint();
        output::PrintJob job(options);
        if (!job.prepare(stage,opt.workspace)) return nullptr;
        if (writer.start(hwnd,job,id)) return Json(Json::value_t::discarded);
        output::ClipboardImage image;
        auto answer=job.finish(options.copy?&image:nullptr);
        SetTimer(hwnd,collectPrint,100,nullptr);
        if (options.copy) copyResult(answer,image);
        return answer;
    }
    void quickButton(int id) {
        if (id==QuickExport::Close) quick.hide();
        else if (id>=0 && id<4) quick.checked[id]=!quick.checked[id];
        else if (id==QuickExport::Alpha) quick.transparent=!quick.transparent;
        else if (id==QuickExport::Scale) {
            HMENU popup=CreatePopupMenu();
            int selected=0;
            if (diagnostics()) selected=3-quick.scale;
            else {
                for (int i=1;i<=2;++i) AppendMenuW(popup,MF_STRING|(quick.scale==i?MF_CHECKED:0),i,i==1?L"1×":L"2×");
                auto &rect=quick.buttons[id];
                POINT p{rect.left,rect.top};ClientToScreen(hwnd,&p);
                selected=TrackPopupMenu(popup,TPM_RETURNCMD|TPM_BOTTOMALIGN,p.x,p.y,0,hwnd,nullptr);
            }
            DestroyMenu(popup);
            if (selected==1 || selected==2) quick.scale=selected;
        } else if (id<0 || id==QuickExport::Save || id==QuickExport::Copy) {
            auto data=quick.request(id);
            Json response;
            auto sender=id==QuickExport::Save?output::PrintWorker::QuickSave:output::PrintWorker::QuickCopy;
            try {response=publish(data,sender);}
            catch (const std::exception &) {} // Reuse the editor's validation and errors.
            if (response.is_null()) {beginEdit("quick",std::move(data));return;}
            if (response.is_discarded()) notice("Exporting…");
            else quickFeedback(response,id==QuickExport::Save);
            return;
        }
        render(false);
    }
    void pollPeers() {
        if (ipc.paused || !ipc.active()) return;
        ipc.poll([&](string op,const Json &data)->Json {
            if (op=="health") return {{"ok",true},{"pid",GetCurrentProcessId()},
                {"workspace",utf8(opt.workspace)},{"revision",stage.state.at("revision")}};
            if (op=="stage") return {{"ok",true},{"result",stage.snapshot()}};
            if (op!="editor" && !fileCurrent() && !reloadCharacter()) return nullptr;
            if (op=="landmarks" || op=="export") {
                try {
                    if (op=="landmarks") return output::landmarks(stage);
                    return publish(data);
                } catch (const std::exception &) {
                    // No committed side effects. The reference worker also
                    // returns the original structured validation messages.
                }
                return nullptr;
            }
            if (op=="preset_save") {
                if (Controls::provided(data,"data") || !data.contains("name") || !data.at("name").is_string() ||
                    !data.contains("scope") || presets::scope(data.at("scope"))<0) return nullptr;
                try {
                    auto desc=data.value("description",Json(nullptr)),pin=data.value("pinned",Json(nullptr));
                    if ((!desc.is_null() && !desc.is_string()) || (!pin.is_null() && !pin.is_boolean())) return nullptr;
                    auto saved=presets::Paths(opt.workspace,true).save(stage,data.at("name"),presets::scope(data.at("scope")),
                        desc,data.value("overwrite",false),pin,true);
                    if (gallery.ready) {
                        gallery.clear();
                        queueFrame();
                    }
                    return {{"ok",true},{"result",std::move(saved)}};
                } catch (const std::exception &) {return nullptr;}
            }
            if (op=="preset") {
                try {
                    auto record=presets::Paths(opt.workspace).get(data.at("name"));
                    if (Controls::provided(data,"expected_revision") && data.at("expected_revision")!=stage.state.at("revision"))
                        return controls.apply(stage,opt.root,false,{{"expected_revision",data.at("expected_revision")}});
                    if (!applyPreset(record)) return nullptr;
                    queueFrame();
                    return {{"ok",true},{"result",stage.snapshot()}};
                } catch (const std::exception &) {return nullptr;}
            }
            if (op=="adjust" || op=="set") {
                Json result;
                try {
                    result=applyUpdate(op=="adjust",data);
                } catch (const std::exception &) {return nullptr;}
                if (!result.is_null() && result.at("ok")==true) queueFrame();
                return result;
            }
            beginEdit("ipc");
            return nullptr;
        });
        if (queued && now()>=frameDue) render();
    }
    void closeCalibration() {
        KillTimer(hwnd,referenceTimer);
        cal.hide();
        regionMode=-1;
    }
    void showCalibration(bool selectingImage=false) {
        if (cal.ui.visible) return;
        try {
            if (cal.open(stage,opt.root,drafts,surface.w,surface.h)) {
                if (surface.w<toolbar.px(500))
                    SetWindowPos(hwnd,nullptr,0,0,toolbar.px(500),surface.h,SWP_NOZORDER|SWP_NOACTIVATE|SWP_NOMOVE);
                if (surface.w<toolbar.px(786) && settings.hud) {
                    settings.hud=false;
                    settings.save(opt);
                }
                regionMode=-1;
                return;
            }
        } catch (const std::exception &) {}
        if (!selectingImage) beginEdit("calibration");
    }
    void loadImage(wstring path) {
        if (path.empty()) return;
        showCalibration(true);
        try {
            if (cal.ui.visible && cal.attach(stage,path,surface.w,surface.h)) {
                auto &ref=cal.image;
                render();
                notice("Loaded reference "+std::to_string(ref.originalW)+" × "+std::to_string(ref.originalH));
                return;
            }
        } catch (const std::exception &e) {
            render(false);notice(e.what());return;
        }
        dropped=path;
        beginEdit("drop");
    }
    void orderReference(int w,int h) {
        if (cal.ui.visible && !cal.image.pixels.empty() && (w!=cal.image.boundW || h!=cal.image.boundH))
            SetTimer(hwnd,referenceTimer,140,nullptr);
    }
    void referenceChanged() {
        KillTimer(hwnd,referenceTimer);
        if (!cal.ui.visible || bridge.active()) return;
        try {cal.reload(surface.w,surface.h);}
        catch (const std::exception &e) {notice(e.what());}
        render(false);
    }
    int calChoice(const vector<string> &options,int current) {
        if (options.empty()) return -1;
        if (diagnostics()) return (current+1)%int(options.size());
        HMENU menu=CreatePopupMenu();
        if (!menu) return -1;
        for (size_t i=0;i<options.size();++i) {
            auto label=wide(language::name(options.at(i)));
            for (size_t p=0;(p=label.find(L'&',p))!=wstring::npos;p+=2) label.insert(p,1,L'&');
            AppendMenuW(menu,MF_STRING|(int(i)==current?MF_CHECKED:0),i+1,label.c_str());
        }
        POINT p{};GetCursorPos(&p);
        int result=TrackPopupMenu(menu,TPM_RETURNCMD|TPM_RIGHTBUTTON,p.x,p.y,0,hwnd,nullptr);
        DestroyMenu(menu);
        return result-1;
    }
    void calButton(int id) {
        using C=calibration::Calibration;
        auto &draft=cal.draft;
        if (!cal.ui.visible || id<=0) return;
        try {
            if (id==C::Close) closeCalibration();
            else if (id==C::Browse) {
                if (!diagnostics()) loadImage(dialogs::choose(hwnd,dialogs::Kind::Image));
                return;
            } else if (id==C::ClearImage) {
                cal.current()["image_path"]=nullptr;
                cal.image=calibration::Reference{};
                cal.invalidate();
            } else if (id==C::Visible) draft["visible"]=!draft.at("visible").get<bool>();
            else if (id==C::Add) {
                if (stage.state.at("scene").at("model")!="portrait") {beginEdit("calibration",{{"tool","add"}});return;}
                cal.add(stage);
            } else if (id==C::Views || id==C::Remove) {
                int pick=cal.index();
                if (id==C::Views) {
                    vector<string> options;
                    for (auto &v:cal.views()) options.push_back(C::title(v));
                    pick=calChoice(options,pick);
                    if (pick<0) return;
                }
                if (!cal.select(stage,opt.root,pick,id==C::Remove)) {
                    beginEdit("calibration",{{"tool",id==C::Remove?"remove":"select"},{"index",pick}});
                    return;
                }
                cal.reload(surface.w,surface.h);
            } else if (id==C::Pick || id==C::Camera) cal.picking=id==C::Pick;
            else if (id==C::Name) {
                auto choices=cal.catalog.at("landmarks").get<vector<string>>();
                int current=-1;
                for (int i=0;i<int(choices.size());++i) if (draft.at("landmark")==choices[i]) current=i;
                int chosen=calChoice(choices,current);
                if (chosen>=0) draft["landmark"]=choices.at(chosen);
            } else if (id==C::Custom) {
                string key=draft.at("landmark");
                if (dialogs::Entry(L"Anchor name",256,diagnostics()).run(hwnd,key)) draft["landmark"]=identifiers::identifier(key);
            } else if (id==C::Group) {
                int chosen=calChoice({"observed","register","check"},draft.at("group"));
                if (chosen>=0) draft["group"]=chosen;
            } else if (id==C::Sigma) {
                string sigma=Panel::format(draft.at("sigma"),2);
                if (dialogs::Entry(L"Measurement uncertainty σ (0.05–20 px)",20,diagnostics()).run(hwnd,sigma)) {
                    double value=0;
                    auto parsed=std::from_chars(sigma.data(),sigma.data()+sigma.size(),value);
                    require(parsed.ec==std::errc{} && parsed.ptr==sigma.data()+sigma.size() &&
                            value>=.05 && value<=20.,"σ must be between 0.05 and 20");
                    draft["sigma"]=Controls::decimal(value,2);
                }
            } else if (id==C::PinList) {
                vector<string> choices;
                for (auto g:calibration::groups) for (auto &[name,xy]:cal.current().at(g).items()) {
                    string label="["+language::name(g)+"] "+language::tr(name)+" ("+Panel::format(xy.at(0),1)+", "+
                            Panel::format(xy.at(1),1)+")";
                    if (xy.size()>=3) label+=" σ="+Panel::format(xy.at(2),2);
                    choices.push_back(label);
                }
                int chosen=calChoice(choices,draft.at("row"));
                if (chosen>=0) draft["row"]=chosen;
            } else if (id==C::RemovePin) {
                int row=draft.at("row");
                if (!cal.pins.empty()) cal.removePin(cal.pins.at(row<0?cal.pins.size()-1:row).name);
            } else if (id==C::ClearPins) {
                for (auto g:calibration::groups) cal.current().at(g).clear();
                cal.invalidate();
            } else if (id==C::Gaze) {
                auto &v=cal.current();
                if (v.at("fit_gaze")==false) {
                    if (v.contains("_saved_fit_gaze")) {
                        v["fit_gaze"]=v.at("_saved_fit_gaze");
                        v.erase("_saved_fit_gaze");
                    } else v["fit_gaze"]=true;
                } else {
                    if (v.at("fit_gaze").is_object()) {
                        auto setting=v.at("fit_gaze");v["_saved_fit_gaze"]=std::move(setting);
                    }
                    v["fit_gaze"]=false;
                }
                cal.invalidate();
            } else if (id==C::Adjust || id==C::EditAdjust) {
                auto &options=cal.catalog.at("adjust");
                vector<string> choices;
                for (auto &option:options) choices.push_back(option.at(0));
                choices.push_back("Custom adjust JSON");
                int index=id==C::EditAdjust?int(options.size()):calChoice(choices,draft.at("preset"));
                if (index<0) return;
                string text;
                if (index==int(options.size())) {
                    text=draft.at("adjust");
                    if (!dialogs::Entry(L"Custom adjust JSON · Fields and maximum changes",262144,diagnostics(),true)
                            .run(hwnd,text)) return;
                } else text=options.at(index).at(1);
                draft["preset"]=index;
                if (draft.at("adjust")!=text) {
                    draft["adjust"]=std::move(text);
                    cal.invalidate();
                    draft["summary"]="";
                }
            } else if (id==C::Preview) draft["preview"]=!draft.at("preview").get<bool>();
            else if (id==C::SaveCopy) {
                if (!fileCurrent() && !reloadCharacter()) {beginEdit("reload");return;}
                if (!draft.at("candidate").is_object()) {notice("Run a trial fit that changes at least one value");return;}
                string name=draft.at("dest");
                if (!dialogs::Entry(L"Save a new copy · Enter an unused name",120,diagnostics()).run(hwnd,name)) return;
                draft["dest"]=name;
                if (!workspace::saveCopy(stage,opt,cal,name)) {
                    beginEdit("calibration",{{"tool","advanced"}});
                    return;
                }
                render();
                notice("Saved to dna/"+name+".json");
                return;
            } else if (id==C::Import || id==C::Export) {
                bool save=id==C::Export;
                auto path=diagnostics()?opt.workspace+L"\\measurements.json":dialogs::choose(hwnd,save?dialogs::Kind::Export:dialogs::Kind::Import);
                if (path.empty()) return;
                if (save) {
                    calibration::exportMeasurements(stage,cal,path,!diagnostics());
                    notice("Exported measurements");
                } else {
                    auto ask=[&](const vector<string> &choices){return calChoice(choices,-1);};
                    if (!calibration::importMeasurements(stage,cal,opt,path,ask)) {
                        if (diagnostics()) {notice("Import this file in the full editor");return;}
                        beginEdit("calibration",{{"tool","import"},{"file",utf8(path)}});
                        return;
                    }
                    render();
                    notice(draft.at("summary"));
                }
                return;
            } else if (id>=C::Check && id<=C::Advanced) {
                const char *names[]={"check","solve","gaze","advanced"};
                if (!fileCurrent() && !reloadCharacter()) {beginEdit("reload");return;}
                if (id!=C::Advanced) cal.sync(stage);
                if (id==C::SolveGaze) {
                    try {
                        if (calibration::GazeTrial{}.apply(opt.root,stage,cal)) {
                            render();
                            return;
                        }
                    } catch (const std::exception &) {} // Full diagnostics for non-template or degenerate requests.
                }
                if (id==C::Solve) {
                    try {
                        if (calibration::Trial{}.apply(opt.root,stage,cal)) {
                            render(false);
                            return;
                        }
                    } catch (const std::exception &) {} // Preserve all editor validation messages.
                }
                if (id==C::Check) {
                    for (auto &v:cal.views()) if (v.at("observed").empty() && v.at("register").empty() && v.at("check").empty()) {
                        cal.invalidate();
                        string error="Check failed. Supply observed, register, check or crown";
                        draft["summary"]=error;
                        notice(error);
                        return;
                    }
                    try {
                        calibration::Review check;
                        if (check.build(opt.root,stage.state,cal.views())) {
                            auto summary=check.summary();
                            cal.invalidate();
                            draft["summary"]=summary;
                            draft["last_result"]=std::move(check.result);
                            render(false);
                            return;
                        }
                    } catch (const std::exception &) {} // Full validator handles non-template samples.
                }
                beginEdit(id==C::Advanced?"calibration":"trial",{{"tool",names[id-C::Check]}});
                return;
            }
        } catch (const std::exception &e) {notice(e.what());}
        render(false);
    }
    void calMove(int x,int y) {
        using C=calibration::Calibration;
        auto &p=cal.ui;
        if (p.press==C::Scroll) p.move(stage,x,y,false);
        else if (p.press==C::Opacity) cal.slide(x);
        else return;
        render(false);
    }
    void button(int i) {
        switch (i) {
        case 1:
            if (!settings.hud && cal.ui.visible && surface.w<toolbar.px(786)) closeCalibration();
            if (!settings.hud && !stage.nativePanel(panel.tab)) {beginEdit("hud");break;}
            settings.hud=!settings.hud;
            settings.save(opt);render(false);break;
        case 2:
            if (cal.ui.visible) closeCalibration(); else showCalibration();
            render(false);
            break;
        case 3: togglePin();break;
        case 4: toggleOverlay();break;
        case 5:
            settings.background=(stage.background()+1)%4;
            stage.state["background_mode"]=backgrounds[settings.background];
            settings.save(opt); stage.changed(); render(false);break;
        case 6: SendMessageW(hwnd,WM_CLOSE,0,0);break;
        case Toolbar::languageButton:
            settings.chinese=!settings.chinese;
            language::chinese=settings.chinese;
            toolbar.load(opt.root+L"geometry\\",GetDpiForWindow(hwnd));
            toolbar.hint=toolbar.toast=-1;
            regionMode=-1;
            settings.save(opt);
            render(false);
            break;
        }
    }
    void menu() {
        HMENU popup=CreatePopupMenu();
        const wchar_t *captions[]={L"Layered SVG  ·  AI / Affinity / Inkscape",
            L"3 separate SVGs  ·  CSP",L"Layered PSD  ·  PS / Procreate",L"Transparent PNG"};
        for (int i=0;i<4;++i) AppendMenuW(popup,MF_STRING|(settings.format==i ? MF_CHECKED : 0),i+1,language::translated(captions[i]).c_str());
        POINT p; GetCursorPos(&p);
        int selected=TrackPopupMenu(popup,TPM_RETURNCMD|TPM_RIGHTBUTTON,p.x,p.y,0,hwnd,nullptr);
        DestroyMenu(popup);
        if (selected>=1 && selected<=4) {
            settings.format=selected-1;
            settings.save(opt);
            render(false);
        }
    }
    void choose(int id) {
        vector<string> options;
        string selected;
        if (id==Panel::Lens) {
            selected=stage.camera().at("lens");
            options=controls.spec.at("lens_names").get<vector<string>>();
        } else if (id==Panel::ModelChoice) {
            selected=stage.state.at("scene").at("model");
            options={"portrait","hand","half_body","full_body"};
        } else {
            selected=stage.state.at("dna");
            options=controls.spec.at("templates").get<vector<string>>();
            wstring path=opt.workspace+L"\\dna";
            DWORD flags=GetFileAttributesW(path.c_str());
            if (flags!=INVALID_FILE_ATTRIBUTES && !(flags&FILE_ATTRIBUTE_REPARSE_POINT)) {
                WIN32_FIND_DATAW file{};
                auto search=FindFirstFileW((path+L"\\*.json").c_str(),&file);
                if (search!=INVALID_HANDLE_VALUE) {
                    do {
                        if (file.dwFileAttributes&(FILE_ATTRIBUTE_DIRECTORY|FILE_ATTRIBUTE_REPARSE_POINT)) continue;
                        wstring name=file.cFileName;
                        if (name.size()<=5 || name.size()>125) continue;
                        try {
                            auto label=utf8(name.substr(0,name.size()-5));
                            if (std::find(options.begin(),options.end(),identifiers::character(label))==options.end()) options.push_back(label);
                        } catch (const std::exception &) {}
                    } while (FindNextFileW(search,&file));
                    FindClose(search);
                }
            }
        }
        HMENU popup=CreatePopupMenu();
        if (!popup) return;
        for (size_t i=0;i<options.size();++i) {
            auto label=wide(id==Panel::Dna?language::character(options[i]):language::name(options[i]));
            for (size_t p=0;(p=label.find(L'&',p))!=wstring::npos;p+=2) label.insert(p,1,L'&');
            AppendMenuW(popup,MF_STRING|(options[i]==selected?MF_CHECKED:0),i+1,label.c_str());
        }
        POINT point;GetCursorPos(&point);
        int number=TrackPopupMenu(popup,TPM_RETURNCMD|TPM_RIGHTBUTTON,point.x,point.y,0,hwnd,nullptr);
        DestroyMenu(popup);
        if (number<=0 || number>int(options.size()) || bridge.active()) return;
        auto &value=options[number-1];
        if (id!=Panel::Lens && value==selected) return;
        if (id==Panel::Lens) {
            Json next=stage.state;
            if (!controls.orbit({{"lens",value}},next)) return;
            if (next.at("scene").at("camera")==stage.camera()) return;
            stage.state=std::move(next);
            stage.changed();
            render();
        } else {
            Json update={{id==Panel::Dna?"dna":"model",value}};
            auto result=applyUpdate(true,{{"source","ui"},{"delta",update}});
            if (result.is_null()) beginEdit("controls",update);
            else render();
        }
    }
    int presetChoice(bool filter,int current) {
        int count=filter?4:3;
        if (diagnostics()) return (current+1)%count;
        HMENU menu=CreatePopupMenu();
        if (!menu) return current;
        for (int i=0;i<count;++i) {
            auto label=filter && !i?wstring(L"All types"):wide(presets::captions[i-int(filter)]);
            AppendMenuW(menu,MF_STRING|(i==current?MF_CHECKED:0),i+1,language::translated(label).c_str());
        }
        POINT p{};GetCursorPos(&p);
        int choice=TrackPopupMenu(menu,TPM_RETURNCMD|TPM_RIGHTBUTTON,p.x,p.y,0,hwnd,nullptr);
        DestroyMenu(menu);
        return choice?choice-1:current;
    }
    void presetButton(int id) {
        using G=presets::Gallery;
        if (panel.tab!=3 || !gallery.ready) return;
        string feedback;
        try {
            if (id==G::Name) dialogs::Entry(L"Preset name",120,diagnostics()).run(hwnd,gallery.name);
            else if (id==G::Description) dialogs::Entry(L"Notes (optional)",32767,diagnostics()).run(hwnd,gallery.description);
            else if (id==G::Scope) gallery.selection=presetChoice(false,gallery.selection);
            else if (id==G::Filter || id==G::Pinned || id==G::Refresh) {
                if (id==G::Filter) gallery.filter=presetChoice(true,gallery.filter);
                if (id==G::Pinned) gallery.pinned=!gallery.pinned;
                panel.scroll=0;
                if (id==G::Refresh || (!gallery.loading() && !gallery.watch.current())) gallery.clear();
                else gallery.selectRows();
            } else if (id==G::Save) {
                require(!gallery.name.empty(),"Enter a preset name");
                if (!fileCurrent() && !reloadCharacter()) {beginEdit("reload");return;}
                presets::Paths(opt.workspace,true).save(stage,gallery.name,gallery.selection,gallery.description,false);
                feedback="Saved preset “"+gallery.name+"”";
                gallery.name.clear();gallery.description.clear();
                panel.scroll=0;gallery.clear();
            } else if (id>=G::First) {
                int index=(id-G::First)/G::Actions,key=(id-G::First)%G::Actions;
                auto card=gallery.at(index);
                auto &name=card.name;
                if (key==G::Apply) {
                    bool applied=false;
                    try {applied=applyPreset(presets::Paths(opt.workspace).get(name));}
                    catch (const std::exception &) {}
                    if (!applied) {beginEdit("preset",{{"name",name}});return;}
                    feedback="Applied preset “"+name+"”";
                } else if (key==G::Pin) presets::Paths(opt.workspace).pin(name,!card.pinned);
                else if (key==G::Update) {
                    if (!fileCurrent() && !reloadCharacter()) {beginEdit("reload");return;}
                    presets::Paths(opt.workspace).save(stage,name,card.scopeId,nullptr,true);
                    feedback="Updated preset “"+name+"”";
                } else if (key==G::Rename) {
                    string next=name;
                    if (!dialogs::Entry(L"Rename preset",120,diagnostics()).run(hwnd,next) || next==name) return;
                    presets::Paths(opt.workspace).rename(name,next);
                    feedback="Renamed to “"+next+"”";
                } else if (key==G::Delete) {
                    if (diagnostics() || MessageBoxW(hwnd,(language::translated(L"Delete preset “")+wide(name)+language::translated(L"” and its thumbnail?")).c_str(),
                                language::translated(L"Delete preset").c_str(),MB_ICONWARNING|MB_YESNO|MB_DEFBUTTON2)!=IDYES) return;
                    presets::Paths(opt.workspace).erase(name);
                    feedback="Deleted preset “"+name+"”";
                }
                if (key!=G::Apply) gallery.clear();
            }
        } catch (const std::exception &e) {feedback=e.what();}
        if (feedback.empty()) render(false);
        else notice(feedback);
    }
    void panelButton(int id,bool alt) {
        if (id>=presets::Gallery::Name) {presetButton(id);return;}
        Json delta=Json::object();
        if (id==Panel::Close) {button(1);return;}
        if (id>=Panel::Tabs && id<Panel::Dna) {
            panel.tab=id-Panel::Tabs;
            panel.scroll=0;
            if (!stage.nativePanel(panel.tab)) {beginEdit("hud");return;}
        } else if (id>=Panel::Dna && id<=Panel::Lens) {choose(id);return;}
        else if (id==Panel::Lock) {
            Json next=stage.state;
            bool lock=stage.state.at("lock_subject_size");
            if (Controls::toggleLock({{"lock_subject_size",!lock}},next) &&
                    next.at("scene").at("camera").at("extent").get<double>()>0.) {
                stage.state=std::move(next);
                stage.changed();render();return;
            }
        } else if (id>=Panel::Background && id<Panel::Pens) {
            settings.background=id-Panel::Background;
            delta["background_mode"]=backgrounds[settings.background];
            settings.save(opt);
        } else if (id==Panel::Pens) panel.pens=!panel.pens;
        else if (id>=Panel::Profile && id<Panel::Layer)
            delta["view_profile"]=controls.spec.at("profile_labels").at(id-Panel::Profile).at(0);
        else if (id>=Panel::Layer && id<Panel::Layer+layerCount) panel.layer(stage,id-Panel::Layer,alt);
        else if (id>=Panel::PenChoice && id<Panel::Occlusion && id-Panel::PenChoice<int(stage.model.pens.size())) {
            auto name=stage.model.pens.at(id-Panel::PenChoice).name;
            delta["pen_visibility"]={{name,!stage.state.at("pen_visibility").at(name).get<bool>()}};
        } else if (id>=Panel::Occlusion && id<Panel::Linked) {
            delta["occlusion_mode"]=modes[id-Panel::Occlusion];
            if (id>Panel::Occlusion && !stage.model.bindSight()) {beginEdit("controls",delta);return;}
        } else if (id==Panel::Linked) panel.linked=!panel.linked;
        else if (id>=Panel::Gaze && id<Panel::Pad) {
            const char *modes[]={"straight","camera","target"};
            panel.adjustment(stage,{{"gaze_mode",modes[id-Panel::Gaze]}});
            render();
            return;
        } else if (id>=Panel::Numeric && id<Panel::Caption) panel.beginNumeric(id-Panel::Numeric);
        if (!delta.empty()) {
            Json next=stage.state;
            if (controls.display(delta,next)) {
                stage.state=std::move(next);
                stage.changed();
            }
        }
        render(delta.contains("occlusion_mode"));
    }
    void panelDown(int id,int x,int y,bool fine,bool reset) {
        panel.startX=x;panel.startY=y;
        if (reset) {
            if (id>=Panel::Track && id<Panel::Count) {
                int key=(id-Panel::Track)%Panel::Sliders;
                panel.commit(stage,key,panel.sliders[key].initial);
                render();
            }
            return;
        }
        panel.dragging=-1;
        panel.press=id;
        action=6;
        SetCapture(hwnd);
        if (id>=Panel::Track && id<Panel::Numeric) {
            panel.dragging=id-Panel::Track;
            panel.startValue=panel.sliders[panel.dragging].value;
            panel.move(stage,x,y,fine);
            render();
        } else if (id==Panel::Scroll) {
            panel.dragging=Panel::Sliders;
            panel.startValue=panel.scroll;
        } else if (id==Panel::Pad) {
            panel.dragging=Panel::Sliders+1;
            panel.move(stage,x,y,false);
            render();
        }
    }
    void panelKey(WPARAM k) {
        int index=panel.editing;
        if (k==VK_RETURN || k==VK_TAB || k==VK_ESCAPE) panel.finishNumeric(stage,k!=VK_ESCAPE);
        else if (k==VK_DELETE) {panel.typed.clear();panel.overwrite=false;}
        else if (k=='A' && (GetKeyState(VK_CONTROL)&0x8000)) panel.overwrite=true;
        else if (k==VK_UP || k==VK_DOWN) {
            auto &s=panel.sliders[index];
            panel.commit(stage,index,s.value+(k==VK_UP?s.step:-s.step));
            render();
            panel.beginNumeric(index);
        } else return;
        render();
    }
    bool panelWheel(WPARAM w,LPARAM l) {
        POINT p{GET_X_LPARAM(l),GET_Y_LPARAM(l)};
        ScreenToClient(hwnd,&p);
        if (quick.inside(p.x,p.y)) return true;
        if (cal.ui.inside(p.x,p.y)) {
            auto &view=cal.ui;
            int dir=GET_WHEEL_DELTA_WPARAM(w)>0?1:-1;
            if (view.hit(p.x,p.y)==calibration::Calibration::Opacity)
                cal.draft["opacity"]=clamp(cal.draft.at("opacity").get<int>()+dir*5,0,100);
            else view.scroll=clamp(view.scroll-dir*view.px(48),0,view.overflow);
            render(false);
            return true;
        }
        if (!panel.inside(p.x,p.y)) return false;
        int id=panel.hit(p.x,p.y);
        int dir=GET_WHEEL_DELTA_WPARAM(w)>0?1:-1;
        panel.finishNumeric(stage,true);
        if (id>=Panel::Track && id<Panel::Caption) {
            int index=(id-Panel::Track)%Panel::Sliders;
            auto &s=panel.sliders[index];
            panel.commit(stage,index,s.value+dir*s.step);
        } else panel.scroll=clamp(panel.scroll-dir*panel.px(48),0,panel.overflow);
        render();
        return true;
    }
    void keys(WPARAM k) {
        bool ctrl=(GetKeyState(VK_CONTROL)&0x8000)!=0,shift=(GetKeyState(VK_SHIFT)&0x8000)!=0;
        if (ctrl && shift && k=='L') {button(Toolbar::languageButton);return;}
        if (panel.editing>=0) {panelKey(k);return;}
        if (ctrl && shift) {
            if (k=='C') button(2);
            if (k=='T' && !pinHot) togglePin();
            if (k=='O' && !overlayHot) toast(11);
        } else if (ctrl) {
            if (k=='E' && !overlay) {
                if (quick.visible) quick.hide();
                else quick.visible=true;
                render(false);
            }
            if (k=='C') quickButton(-1);
        } else if (!shift) {
            if (k>='1' && k<'1'+layerCount) {stage.layer(int(k)-'1');render(false);}
            if (k==VK_TAB) button(1);
            if (k=='R') {
                if (stage.restore(opt.root)) {render();toast(13);}
                else beginEdit("reset");
            }
        }
    }
    int edges(int x,int y) const {
        const int gap=toolbar.px(6);
        if (toolbar.hit(x,y)>=0 || panel.inside(x,y) || cal.ui.inside(x,y) || quick.inside(x,y)) return HTCLIENT;
        // The letterbox margins are outside the shaped window. Make the
        // visible image boundary draggable even for tall or wide canvases.
        RECT bounds=regionMode>0 ? canvasBounds : RECT{0,0,surface.w,surface.h};
        if (x<bounds.left || x>=bounds.right || y<bounds.top || y>=bounds.bottom) return HTCLIENT;
        bool l=x<bounds.left+gap,r=x>=bounds.right-gap,t=y<bounds.top+gap,b=y>=bounds.bottom-gap;
        if (t) return l?HTTOPLEFT:r?HTTOPRIGHT:HTTOP;
        if (b) return l?HTBOTTOMLEFT:r?HTBOTTOMRIGHT:HTBOTTOM;
        return l?HTLEFT:r?HTRIGHT:HTCLIENT;
    }
    void down(UINT msg,WPARAM mods,LPARAM p) {
        int x=GET_X_LPARAM(p), y=GET_Y_LPARAM(p);
        if (panel.editing>=0) {
            panel.finishNumeric(stage,true);
            render();
        }
        if (quick.inside(x,y)) {
            if (msg==WM_LBUTTONDOWN || msg==WM_LBUTTONDBLCLK) {
                action=7;pressed=quick.hit(x,y);SetCapture(hwnd);
            }
            return;
        }
        if (cal.ui.inside(x,y)) {
            if (msg==WM_LBUTTONDOWN || msg==WM_LBUTTONDBLCLK) {
                auto &p=cal.ui;
                p.press=p.hit(x,y);
                p.startX=x;p.startY=y;
                p.startValue=p.scroll;
                p.dragging=p.press==calibration::Calibration::Scroll?Panel::Sliders:-1;
                action=8;SetCapture(hwnd);
                calMove(x,y);
            }
            return;
        }
        if (panel.inside(x,y)) {
            panelDown(panel.hit(x,y),x,y,(mods&MK_SHIFT)!=0,msg!=WM_LBUTTONDOWN);
            return;
        }
        if (msg==WM_LBUTTONDBLCLK) msg=WM_LBUTTONDOWN;
        int target=toolbar.hit(x,y);
        if (msg==WM_LBUTTONDOWN && target<0 && cal.picking) {
            string feedback;
            if (cal.pick(raster,x,y,feedback)) {notice(feedback);return;}
        }
        if (msg==WM_RBUTTONDOWN && target==0) {menu();return;}
        if (msg==WM_LBUTTONDOWN && target!=-1) {
            pressed=target;
            action=5;
        } else if (msg==WM_RBUTTONDOWN) {
            action=4; GetWindowRect(hwnd,&startRect);
        } else {
            action=(msg==WM_MBUTTONDOWN || mods&MK_SHIFT)?3:(GetKeyState(VK_MENU)&0x8000)?2:1;
            initial=stage.camera();
        }
        origin={x,y};
        ClientToScreen(hwnd,&origin);
        SetCapture(hwnd);
    }
    void startDrag() {
        action=0;pressed=-1;
        if (GetCapture()==hwnd) ReleaseCapture();
        vector<wstring> paths;
        if (!fileCurrent() && !reloadCharacter()) {beginEdit("drag");return;}
        try {paths=drag::prepare(stage,opt.workspace,settings.format);}
        catch (const std::exception &e) {
            if (!stage.model.editable()) beginEdit("drag");
            else notice(string("Drag failed · ")+e.what());
            return;
        }
        if (paths.empty()) {beginEdit("drag");return;}
        notice("Dragged "+std::to_string(paths.size())+" file(s) ("+formats[settings.format]+")");
        dragging=true;
        bool ok=false;
        try {ok=drag::start(paths,diagnostics());} catch (const std::exception &) {}
        dragging=false;
        if (!ok) notice("Cannot start drag. Files saved to .drag_cache");
        if (diagnostics()) writeJson(opt.workspace+L"\\drag-check.json",
            {{"ok",ok},{"count",paths.size()},{"format",formats[settings.format]}});
    }
    void move(LPARAM p) {
        POINT mouse{GET_X_LPARAM(p),GET_Y_LPARAM(p)};
        if (action==8) {calMove(mouse.x,mouse.y);return;}
        if (action==7) return;
        if (action==6) {
            if (panel.dragging>=0) {
                panel.move(stage,mouse.x,mouse.y,(GetKeyState(VK_SHIFT)&0x8000)!=0);
                render(panel.dragging!=Panel::Sliders);
            }
            return;
        }
        if (!action) {
            int hover=toolbar.hit(mouse.x,mouse.y);
            int hovered=quick.inside(mouse.x,mouse.y)?0:panel.hit(mouse.x,mouse.y);
            int exportHover=quick.hit(mouse.x,mouse.y);
            int calHover=cal.ui.hit(mouse.x,mouse.y);
            if (hover!=toolbar.hover || hovered!=panel.hover || exportHover!=quick.hover || calHover!=cal.ui.hover) {
                cal.ui.hover=calHover;
                quick.hover=exportHover;
                panel.hover=hovered;
                toolbar.hover=hover;
                toolbar.hint=-1;
                KillTimer(hwnd,hintTimer);
                if (hover>=0) SetTimer(hwnd,hintTimer,540,nullptr);
                TRACKMOUSEEVENT tm{sizeof(tm),TME_LEAVE,hwnd,0};
                TrackMouseEvent(&tm);
                render(false);
            }
            return;
        }
        ClientToScreen(hwnd,&mouse);
        int dx=mouse.x-origin.x,dy=mouse.y-origin.y;
        if (action==4) {
            int x=startRect.left+dx,y=startRect.top+dy;
            int w=startRect.right-startRect.left,h=startRect.bottom-startRect.top;
            RECT rect{x,y,x+w,y+h};
            MONITORINFO info{sizeof info};
            GetMonitorInfoW(MonitorFromRect(&rect,MONITOR_DEFAULTTONEAREST),&info);
            auto &work=info.rcWork;
            int gap=toolbar.px(12);
            if (abs(x-work.left)<=gap) x=work.left;
            else if (abs(x+w-work.right)<=gap) x=work.right-w;
            if (abs(y-work.top)<=gap) y=work.top;
            else if (abs(y+h-work.bottom)<=gap) y=work.bottom-h;
            SetWindowPos(hwnd,nullptr,x,y,0,0,SWP_NOZORDER|SWP_NOSIZE|SWP_NOACTIVATE);
        } else if (action==5) {
            if (pressed==0 && abs(dx)+abs(dy)>=toolbar.px(6)) startDrag();
        } else {
            stage.moveCamera(action,initial,dx/toolbar.dpi,dy/toolbar.dpi,integer(surface.h/toolbar.dpi));
            render();
        }
    }
    void drop(HDROP h) {
        // WM_DROPFILES is an HGLOBAL owned by the receiver. Resolve the two
        // shell functions only on a real drop, then release the handle.
        HMODULE lib=LoadLibraryExW(L"shell32.dll",nullptr,LOAD_LIBRARY_SEARCH_SYSTEM32);
        if (!lib) {GlobalFree(h);return;}
        auto query=reinterpret_cast<UINT(WINAPI*)(HDROP,UINT,LPWSTR,UINT)>(GetProcAddress(lib,"DragQueryFileW"));
        auto finish=reinterpret_cast<void(WINAPI*)(HDROP)>(GetProcAddress(lib,"DragFinish"));
        if (query && finish) {
            auto count=query(h,0xffffffff,nullptr,0);
            for (UINT i=0;i<count && i<1024;++i) {
                auto size=query(h,i,nullptr,0);
                if (size==0 || size>32767) continue;
                wstring path(size+1,L'\0');
                path.resize(query(h,i,path.data(),size+1));
                auto dot=path.find_last_of(L'.');
                if (dot==wstring::npos) continue;
                auto ext=path.substr(dot);
                for (auto e:{L".jpg",L".jpeg",L".png",L".bmp",L".webp"}) {
                    if (!_wcsicmp(ext.c_str(),e)) {dropped=path;break;}
                }
                if (!dropped.empty()) break;
            }
            finish(h);
        } else GlobalFree(h);
        FreeLibrary(lib);
        if (!dropped.empty()) {
            wstring file;file.swap(dropped);
            loadImage(file);
        }
    }
    void check() {
        if (gallery.complete(true)) render(false);
        if (opt.inspectExport) {
            // Verify both delayed clipboard formats without modifying the
            // desktop clipboard, including when running on a developer PC.
            output::Options options;
            options.png=true;
            options.name=L"clipboard_sample";
            output::ClipboardImage image;
            auto result=output::publish(stage,opt.workspace,options,&image);
            require(!result.is_null(),"This sample requires the compatibility engine");
            for (bool alpha:{false,true}) {
                output::Bytes dib(output::dibLength(image,alpha));
                require(output::makeDib(image,alpha,dib.data()),"Cannot convert clipboard format");
                Handle file;
                output::create(file,opt.workspace+(alpha?L"\\rgba.dib":L"\\rgb.dib"));
                output::write(file,dib);
            }
        }
        if (opt.bench) {
            Json samples={{"idle",memory()}};
            vector<double> frameMs,projectMs;
            for (int i=0;i<300;i++) {
                stage.camera()["yaw"]=i*.25-36;
                double start=now();
                stage.project();
                projectMs.push_back(now()-start);
                render(false);
                GdiFlush();
                frameMs.push_back(now()-start);
                if (i<3 || i==49 || i==149 || i==299) samples["frame_"+std::to_string(i+1)]=memory();
            }
            samples["end"]=memory();
            writeJson(opt.workspace+L"\\canvas-benchmark.json",{{"mib",samples},{"project_ms",projectMs},
                {"frame_ms",frameMs},{"size",{surface.w,surface.h}},{"ipc",ipc.active()}});
        }
        if (opt.inspect) {
            Surface copy;
            copy.prepareBitmap(surface.w,surface.h);
            draw(copy.dc);
            inspect(opt,stage,copy);
        }
        SendMessageW(hwnd,WM_CLOSE,0,0);
    }

    LRESULT message(UINT msg,WPARAM w,LPARAM l) {
        switch (msg) {
        case WM_DWMCOMPOSITIONCHANGED: case WM_THEMECHANGED: case WM_SETTINGCHANGE:
            surface.compositionChanged=true;
            if (ready && !bridge.active()) render(false);
            break;
        case WM_ERASEBKGND:return 1;
        case WM_PAINT:paint();return 0;
        case WM_RENDERFORMAT:clipboard.render(UINT(w));return 0;
        case WM_RENDERALLFORMATS:clipboard.finish(hwnd);return 0;
        case WM_DESTROYCLIPBOARD:clipboard.clear();return 0;
        case presets::Gallery::scanned:
            if (gallery.complete()) render(false);
            return 0;
        case output::exportComplete:
            if (writer.active() && writer.done.load(std::memory_order_acquire)) finishPrint();
            return 0;
        case WM_CLOSE:
            if (bridge.visible || dragging || dialogs::active) return 0;
            if (writer.active() || bridge.active()) {closeWhenIdle=true;return 0;}
            savePosition();ready=false;DestroyWindow(hwnd);return 0;
        case WM_DESTROY:hotkeys(false);PostQuitMessage(0);return 0;
        case WM_GETMINMAXINFO:{
            auto &mm=*reinterpret_cast<MINMAXINFO*>(l);
            mm.ptMinTrackSize={toolbar.px(cal.ui.visible?500:300),toolbar.px(340)};return 0;
        }
        case WM_SIZE:if (ready && w!=SIZE_MINIMIZED) render(false);return 0;
        case WM_DPICHANGED: {
            if (!ready) break;
            toolbar.load(opt.root+L"geometry\\",HIWORD(w));
            const RECT &r=*reinterpret_cast<RECT*>(l);
            SetWindowPos(hwnd,nullptr,r.left,r.top,r.right-r.left,r.bottom-r.top,SWP_NOZORDER|SWP_NOACTIVATE);
            return 0;
        }
        case WM_EXITSIZEMOVE:savePosition();return 0;
        case WM_NCHITTEST:{
            if (overlay) return HTTRANSPARENT;
            if (!ready || bridge.active()) return HTCLIENT;
            POINT p{GET_X_LPARAM(l),GET_Y_LPARAM(l)};
            ScreenToClient(hwnd,&p);
            return edges(p.x,p.y);
        }
        case WM_SETCURSOR:
            if (LOWORD(l)==HTCLIENT && (toolbar.hover>=0 || panel.hover>0 || cal.ui.hover>0 || quick.hover>=0)) {
                SetCursor(LoadCursorW(nullptr,IDC_HAND));return TRUE;
            }
            if (LOWORD(l)==HTCLIENT && cal.picking) {SetCursor(LoadCursorW(nullptr,IDC_CROSS));return TRUE;}
            break;
        case WM_TIMER:
            if (w==presets::Gallery::scanTimer && gallery.complete()) render(false);
            if (w==output::exportTimer && writer.active() && writer.done.load(std::memory_order_acquire)) finishPrint();
            if (w==collectPrint && !writer.active()) {
                KillTimer(hwnd,collectPrint);
                // The JSON tree, masks and strips have been destroyed. Ask
                // Windows to return empty low-fragmentation heap subsegments.
                // Never evict live working-set pages or empty the file cache.
                HEAP_OPTIMIZE_RESOURCES_INFORMATION info{HEAP_OPTIMIZE_RESOURCES_CURRENT_VERSION,0};
                HeapSetInformation(GetProcessHeap(),HeapOptimizeResources,&info,sizeof info);
            }
            if (w==frameTimer && queued) render();
            if (w==characterTimer && monitoring && ready && !bridge.active() && !dragging && !action &&
                panel.editing<0 && IsWindowEnabled(hwnd) && !fileCurrent()) {
                if (now()<retryDna && retryStamp==Model::version(opt.workspace,stage.state.at("dna"))) return 0;
                if (!reloadCharacter()) {
                    retryDna=now()+2000;
                    beginEdit("reload");
                }
            }
            if (w==referenceTimer) referenceChanged();
            if (w==pollEditor) pollEdit();
            if (w==pollClients) pollPeers();
            if (w==toastTimer || w==hintTimer) {
                KillTimer(hwnd,w);
                if (w==toastTimer) toolbar.toast=-1;
                else toolbar.hint=toolbar.hover;
                render(false);
            }
            return 0;
        case acceptMessage:
            if (!ipc.paused && ipc.active() && WSAGETSELECTEVENT(l)==FD_ACCEPT) ipc.acceptOne();
            return 0;
        case firstByte:
            if (!ipc.paused && ipc.active() && ipc.readable(SOCKET(w))) pollPeers();
            return 0;
        case testFrame:
            if (opt.offscreen && (w==2 || w==3)) {
                if (!gallery.ready || gallery.loading()) return -1;
                return w==2?LRESULT(gallery.cards.size()):LRESULT(gallery.rows.size());
            }
            return opt.offscreen ? LRESULT(w?frameCount:shownRevision) : 0;
        case testImage:
            if (opt.offscreen && !bridge.active()) {
                try {
                    auto path=wide(readJson(opt.workspace+L"\\inspect-drop.json").at("path"));
                    auto file=absolutePath(path);
                    if (file.substr(0,file.find_last_of(L'\\'))==opt.workspace) loadImage(file);
                } catch (const std::exception &) {} // ignore incomplete test requests
            }
            return 0;
        case testCalibration:
            if (opt.offscreen && cal.ui.visible && !bridge.active()) {
                if (queued) render();
                string data="{}";cal.save(data);
                auto state=Json::parse(data).at("calibration");
                state["decoded"]={cal.image.w,cal.image.h,cal.image.orientation};
                state["origin"]={raster.ox,raster.oy,raster.scale};
                state["picking"]=cal.picking;
                state["landmark_hint"]=cal.focusHint;
                state["landmark_xy"]=cal.hasFocus ? Json::array({cal.focusPoint.x,cal.focusPoint.y}) : Json(nullptr);
                writeJson(opt.workspace+L"\\inspect-pins.json",state);
            }
            return 0;
        case runChecks:check();return 0;
        case switchEditor:
            if (!w) beginEdit("restore");
            else if (cal.showing() && !cal.preview->valid(stage)) beginEdit("calibration");
            return 0;
        }
        if (bridge.active() || dragging || dialogs::active || !ready) return DefWindowProcW(hwnd,msg,w,l);
        // Hit testing and coordinate conversion must use the latest viewport.
        if (queued && (msg==WM_LBUTTONDOWN || msg==WM_LBUTTONDBLCLK || msg==WM_MBUTTONDOWN ||
            msg==WM_RBUTTONDOWN || msg==WM_MOUSEWHEEL || msg==WM_KEYDOWN)) render();
        if (msg==WM_HOTKEY) {
            if (w==hotOverlay) toggleOverlay();
            if (w==hotPin) togglePin();
            return 0;
        }
        if (overlay && msg>=WM_MOUSEFIRST && msg<=WM_MOUSELAST) return 0;
        switch (msg) {
        case WM_KEYDOWN:if (panel.editing>=0 || !(l&(1LL<<30))) keys(w);return 0;
        case WM_CHAR:
            if (panel.editing>=0 && w<128) {panel.character(char(w));render(false);}
            return 0;
        case WM_DROPFILES:drop(reinterpret_cast<HDROP>(w));return 0;
        case WM_MOUSEWHEEL:{
            auto delta=GET_WHEEL_DELTA_WPARAM(w);
            if (!delta) return 0;
            if (panelWheel(w,l)) return 0;
            if (GET_KEYSTATE_WPARAM(w)&MK_CONTROL) {
                settings.opacity=clamp(rounded(settings.opacity+(delta>0?.05:-.05),100),.2,1.);
                settings.save(opt); render(false);
            } else {stage.wheel(delta>0);render();}
            return 0;
        }
        case WM_LBUTTONDOWN:case WM_LBUTTONDBLCLK:case WM_MBUTTONDOWN:case WM_RBUTTONDOWN:down(msg,w,l);return 0;
        case WM_MOUSEMOVE:move(l);return 0;
        case WM_MOUSELEAVE:toolbar.hover=toolbar.hint=quick.hover=-1;panel.hover=cal.ui.hover=0;render(false);return 0;
        case WM_LBUTTONUP:case WM_RBUTTONUP:case WM_MBUTTONUP:{
            int target=pressed,previous=action;
            int panelId=panel.press,dragged=panel.dragging,calId=cal.ui.press;
            action=0;pressed=-1;
            if (GetCapture()==hwnd) ReleaseCapture();
            if (previous==4) savePosition();
            if (previous==5 && target>=0 && toolbar.hit(GET_X_LPARAM(l),GET_Y_LPARAM(l))==target) button(target);
            if (previous==6 && dragged<0 && panelId>0 && panel.hit(GET_X_LPARAM(l),GET_Y_LPARAM(l))==panelId)
                panelButton(panelId,(GetKeyState(VK_MENU)&0x8000)!=0);
            if (previous==8 && calId>0 && cal.ui.hit(GET_X_LPARAM(l),GET_Y_LPARAM(l))==calId) calButton(calId);
            if (previous==7 && target>=0 && quick.hit(GET_X_LPARAM(l),GET_Y_LPARAM(l))==target) quickButton(target);
            return 0;
        }
        case WM_CAPTURECHANGED:action=0;pressed=-1;panel.dragging=cal.ui.dragging=-1;panel.press=cal.ui.press=0;return 0;
        }
        return DefWindowProcW(hwnd,msg,w,l);
    }
    static LRESULT CALLBACK dispatch(HWND h,UINT msg,WPARAM w,LPARAM l) noexcept {
        auto self=reinterpret_cast<Window*>(GetWindowLongPtrW(h,GWLP_USERDATA));
        if (msg==WM_NCCREATE) {
            self=static_cast<Window*>(reinterpret_cast<CREATESTRUCTW*>(l)->lpCreateParams);
            self->hwnd=h;
            SetWindowLongPtrW(h,GWLP_USERDATA,reinterpret_cast<LONG_PTR>(self));
        }
        if (!self) return DefWindowProcW(h,msg,w,l);
        try {return self->message(msg,w,l);}
        catch (const std::exception &e) {
            if (!self->diagnostics()) MessageBoxW(h,wide(e.what()).c_str(),L"LoomCast",MB_ICONERROR);
            PostQuitMessage(2);return 0;
        }
    }
    int run(HINSTANCE instance) {
        opt.parse(__argc,__wargv);
        if (opt.inspectTrial) {inspectTrial(opt);return 0;}
        settings.load(opt);
        language::chinese=settings.chinese;
        quick.visible=opt.inspectExport;
        if (opt.inspectPanel>=0) {settings.hud=true;panel.tab=opt.inspectPanel;panel.pens=true;}
        if (opt.editor) return runEditor(opt);
        if (!stage.load(opt,settings)) {
            if (workspace::tryLoad(stage,opt,opt.dna,opt.model,opt.lens)) {
                stage.anchor=stage.state;
                stage.state["background_mode"]=backgrounds[settings.background];
                stage.changed();
            } else bootstrap();
        }
        if (opt.inspectControls) {
            auto updates=readJson(opt.workspace+L"\\inspect-update.json");
            require(updates.is_array() && updates.size()<=256,"Invalid canvas action");
            for (auto &delta:updates) {
                identifiers::settings(delta);
                auto result=controls.apply(stage,opt.root,true,{{"delta",delta}});
                require(!result.is_null() && result.at("ok")==true,"Cannot perform canvas action");
                stage.project();
            }
        }
        WNDCLASSW wc{};
        wc.hInstance=instance; wc.lpfnWndProc=dispatch;wc.style=CS_DBLCLKS;
        wc.lpszClassName=L"LoomCastStage"; wc.hCursor=LoadCursorW(nullptr,IDC_ARROW);
        wc.hIcon=LoadIconW(instance,MAKEINTRESOURCEW(101));
        require(RegisterClassW(&wc)!=0,"Cannot register the window");
        RECT rect=settings.geometry(monitorScale({settings.x,settings.y}),diagnostics());
        require(CreateWindowExW(WS_EX_LAYERED|WS_EX_ACCEPTFILES|WS_EX_APPWINDOW,wc.lpszClassName,
                L"LoomCast",WS_POPUP,rect.left,rect.top,rect.right-rect.left,rect.bottom-rect.top,
                nullptr,nullptr,instance,this)!=nullptr,"Cannot create the window");
        adjustPosition(true);
        if (opt.enabled) ipc.start(hwnd,opt.workspace,opt.port);
        hotkeys(true);
        ready=true;
        render();
        if (opt.inspectCalibration) {showCalibration();render(false);}
        ShowWindow(hwnd,diagnostics()?SW_SHOWNOACTIVATE:SW_SHOW);
        if (diagnostics() && !opt.offscreen) PostMessageW(hwnd,runChecks,0,0);
        else if (opt.offscreen) return pump();
        else if (!overlayHot || !pinHot) toast(!overlayHot?11:23);
        return pump();
    }
    int pump() {
        MSG msg{};
        while (GetMessageW(&msg,nullptr,0,0)>0) {
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        return int(msg.wParam);
    }
};
} // namespace lc

int WINAPI wWinMain(HINSTANCE instance,HINSTANCE,LPWSTR,int) {
    if (__argc==3 && !wcscmp(__wargv[1],L"--input-handle")) return lc::dialogs::display(__wargv[2]);
    // Only the non-text stage thread opts out. Dialogs, filenames and the
    // full editor use the unmodified Windows input method and language.
    ImmDisableIME(GetCurrentThreadId());
    lc::Window window;
    try {return window.run(instance);}
    catch (const std::exception &e) {
        try {
            if (window.diagnostics()) lc::writeJson(window.opt.workspace+L"\\canvas-error.json",{{"error",e.what()}});
            else MessageBoxW(nullptr,lc::wide(e.what()).c_str(),L"LoomCast",MB_ICONERROR);
        } catch (...) {}
        return 1;
    }
}
