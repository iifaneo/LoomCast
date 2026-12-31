#pragma once
#include "export.hpp"
#include <atomic>

namespace lc::output {
constexpr UINT exportComplete=WM_APP+29,exportTimer=27;

// At most one large raster in flight. No document-sized queue and no idle
// thread. The clipboard, socket and window remain owned by the event loop.
struct PrintWorker {
    std::thread thread;
    std::atomic<bool> done{false};
    Json answer;
    ClipboardImage image;
    string error;
    int sender=0;
    bool copy=false;
    enum Sender { Peer, QuickSave, QuickCopy };
    bool active() const {return thread.joinable();}
    ~PrintWorker() {if (active()) thread.join();}

    bool start(HWND hwnd,PrintJob &job,Sender id) {
        if (active() || !(job.options.png || job.options.psd || job.options.copy)) return false;
        int64_t area=int64_t(job.page.w)*job.page.h*job.options.scale*job.options.scale;
        if (area<4000000) return false;
        done=false;
        sender=id;
        copy=job.options.copy;
        answer=nullptr;error.clear();image=ClipboardImage{};
        // Keep the job recoverable if the OS refuses a new thread.
        auto work=std::make_shared<PrintJob>(std::move(job));
        try {
            thread=std::thread([this,hwnd,work] {
                try {answer=work->finish(copy?&image:nullptr);}
                catch (const std::exception &e) {error=e.what();}
                catch (...) {error="Image export failed";}
                done.store(true,std::memory_order_release);
                PostMessageW(hwnd,exportComplete,0,0);
            });
        } catch (const std::system_error &) {
            job=std::move(*work);
            return false;
        }
        SetTimer(hwnd,exportTimer,250,nullptr);
        return true;
    }
};
} // namespace lc::output
