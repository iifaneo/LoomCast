#pragma once
#include "raster.hpp"
#include <exception>
#include <functional>
#include <memory>

namespace lc {
// The UI thread alone talks to GDI. Background jobs own one strip each.
// They read an immutable drawing and the same prepared panel labels. Every
// job is joined before returning to the message loop, including on errors.
class BandWorkers {
    using Paint=std::function<void(Raster &,int)>;
    struct Slot {
        Raster strip;
        PTP_WORK work=CreateThreadpoolWork(run,this,nullptr);
        const Paint *paint=nullptr;
        int y=0;
        std::exception_ptr error;
        ~Slot() {if (work) {wait();CloseThreadpoolWork(work);}}
        static void CALLBACK run(PTP_CALLBACK_INSTANCE,void *ctx,PTP_WORK) noexcept {
            auto &self=*static_cast<Slot*>(ctx);
            try {(*self.paint)(self.strip,self.y);}
            catch (...) {self.error=std::current_exception();}
        }
        void submit(const Paint &paintBand,int row) {
            paint=&paintBand;
            error=nullptr;
            y=row;
            SubmitThreadpoolWork(work);
        }
        void wait() {
            if (!paint) return;
            WaitForThreadpoolWorkCallbacks(work,FALSE);
            paint=nullptr;
        }
    };
    static constexpr int lanes=8;
    std::array<std::unique_ptr<Slot>,lanes> slots;
    const int workers=std::min(lanes,int(GetActiveProcessorCount(ALL_PROCESSOR_GROUPS))-1);
public:
    void draw(Raster &source,const Surface &surface,HDC dc,const Paint &paint) {
        int count=0;
        // On a very wide window cap the aggregate scratch size. Small
        // windows and single-core systems need no parallel dispatch.
        const int height=source.h,step=Raster::bandHeight;
        constexpr int maxScratchPixels=393216;
        const int limit=std::min(workers,maxScratchPixels/(source.w*step));
        if (limit>=2 && height>=step*lanes && int64_t(source.w)*height>=350000) {
            try {
                for (;count<limit;++count) {
                    auto &ptr=slots[count];
                    if (!ptr) ptr=std::make_unique<Slot>();
                    if (!ptr->work) break;
                    ptr->strip.prepareStrip(source);
                }
            } catch (const std::bad_alloc &) {
                // The serial path only needs the original strip.
                count=0;
            }
        }
        if (count<2) count=0;
        for (int i=count;i<lanes;++i) slots[i].reset();
        int next=0;
        try {
            if (!count) {
                for (;next<height;next+=step) {
                    paint(source,next);
                    surface.upload(source,dc);
                }
                return;
            }
            for (int i=0;i<count;++i,next+=step) slots[i]->submit(paint,next);
            // Start the next strip immediately after GDI consumes its
            // predecessor. Never queue more than the allocated slots.
            int cursor=0;
            for (int y=0;y<height;y+=step) {
                auto &slot=*slots[cursor];
                slot.wait();
                if (slot.error) std::rethrow_exception(slot.error);
                surface.upload(slot.strip,dc);
                if (next<height) {
                    slot.submit(paint,next);
                    next+=step;
                }
                if (++cursor==count) cursor=0;
            }
        } catch (...) {
            for (int i=0;i<count;++i) slots[i]->wait();
            throw;
        }
    }
};
} // namespace lc
