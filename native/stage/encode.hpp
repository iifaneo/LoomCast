#pragma once
#include "platform.hpp"
#include <zlib.h>
#include <map>
#include <thread>
#include <condition_variable>
#include <mutex>

namespace lc::output {
using Bytes = vector<uint8_t>;
constexpr uint8_t paper[4]={250,248,244,255};
inline void put16(Bytes &b, unsigned value) {
    b.push_back(uint8_t(value>>8));
    b.push_back(uint8_t(value));
}
inline void put32(Bytes &b, size_t value) {
    require(value<=UINT32_MAX,"Output file is too large");
    put16(b,unsigned(value>>16));
    put16(b,unsigned(value));
}
inline void put(Bytes &b,const string &s) { b.insert(b.end(),s.begin(),s.end()); }
inline void pad(Bytes &b,size_t n) {b.insert(b.end(),n,0);}
struct Digest {
    BCRYPT_ALG_HANDLE algorithm=nullptr;
    BCRYPT_HASH_HANDLE hash=nullptr;
    Digest(const Digest &)=delete;
    Digest() {
        require(BCryptOpenAlgorithmProvider(&algorithm,BCRYPT_SHA256_ALGORITHM,nullptr,0)>=0,
                "Cannot open the SHA-256 provider");
        if (BCryptCreateHash(algorithm,&hash,nullptr,0,nullptr,0,0)<0) {
            BCryptCloseAlgorithmProvider(algorithm,0);
            throw std::runtime_error("Cannot initialize file verification");
        }
    }
    ~Digest() {
        if (hash) BCryptDestroyHash(hash);
        BCryptCloseAlgorithmProvider(algorithm,0);
    }
    void update(const void *p,size_t n) {
        require(n<=ULONG_MAX && BCryptHashData(hash,(PUCHAR)p,ULONG(n),0)>=0,"SHA-256 update failed");
    }
    string finish() {
        uint8_t bytes[32];
        require(BCryptFinishHash(hash,bytes,sizeof bytes,0)>=0,"File verification failed");
        constexpr auto digits="0123456789abcdef";
        string s;
        for (uint8_t v:bytes) {s+=digits[v>>4];s+=digits[v&15];}
        return s;
    }
};
// Keep each digest in a stable map node until the transaction is committed.
// A writer contributes exactly the bytes accepted by WriteFile, once.
using Checksums=std::map<wstring,Digest>;
struct OutputFile : Handle {
    Digest *checksum=nullptr;
    void track(Checksums *sums,const wstring &path) {
        if (sums) checksum=&sums->try_emplace(path).first->second;
    }
    void write(const void *p,DWORD length) const {
        Handle::write(p,length);
        if (checksum) checksum->update(p,length);
    }
};
template<typename File> inline void write(File &f,const Bytes &b) {
    if (!b.empty()) f.write(b.data(),DWORD(b.size()));
}
inline void create(Handle &f,const wstring &filename) {
    f.reset(CreateFileW(filename.c_str(),GENERIC_WRITE,0,nullptr,CREATE_NEW,FILE_ATTRIBUTE_NORMAL,nullptr));
    require(f.valid(),"Cannot create the output file");
}

struct ClipboardImage {
    int w=0,h=0;
    Bytes png;
};
struct Png {
    z_stream encoder{};
    OutputFile file;
    Bytes compressed;
    ClipboardImage *image=nullptr;
    bool open=false;
    ~Png() {if (open) deflateEnd(&encoder);}
    void emit(const void *data,unsigned count) {
        if (file.valid()) file.write(data,count);
        if (image) {
            auto p=static_cast<const uint8_t*>(data);
            image->png.insert(image->png.end(),p,p+count);
        }
    }
    void chunk(const char *tag,const uint8_t *data,unsigned length) {
        Bytes header,tail;
        put32(header,length);
        put(header,tag);
        uLong crc=crc32(0,header.data()+4,4);
        emit(header.data(),unsigned(header.size()));
        if (length) {
            emit(data,length);
            crc=crc32(crc,data,length);
        }
        put32(tail,crc);
        emit(tail.data(),unsigned(tail.size()));
    }
    void init(const wstring &path,int width,int height,ClipboardImage *copy=nullptr,Checksums *sums=nullptr) {
        if (!path.empty()) {create(file,path);file.track(sums,path);}
        image=copy;
        if (image) {image->w=width;image->h=height;image->png.clear();}
        require(deflateInit(&encoder,1)==Z_OK,"Cannot initialize PNG compression");
        open=true;
        compressed.resize(32768);
        emit("\x89PNG\r\n\x1a\n",8);
        Bytes ihdr;
        put32(ihdr,width); put32(ihdr,height);
        ihdr.insert(ihdr.end(),{8,6,0,0,0});
        chunk("IHDR",ihdr.data(),13);
    }
    void pump(bool last) {
        size_t n=0;
        while (true) {
            encoder.next_out=compressed.data();
            encoder.avail_out=unsigned(compressed.size());
            int rc=deflate(&encoder,last?Z_FINISH:Z_NO_FLUSH);
            require(rc==Z_OK || rc==Z_STREAM_END,"PNG compression failed");
            n=compressed.size()-encoder.avail_out;
            if (n) chunk("IDAT",compressed.data(),unsigned(n));
            if (last?rc==Z_STREAM_END:encoder.avail_in==0) break;
        }
    }
    void append(const uint8_t *pixels,int width,int height) {
        // The compressor consumes each input span before pump returns.
        // Feed filter byte and RGBA row directly from the producer's band.
        // The previous design held another full copy of every active strip.
        Bytef filter=0;
        const auto stride=unsigned(4*width);
        for (int y=0;y<height;++y) {
            encoder.next_in=&filter;
            encoder.avail_in=1;
            pump(false);
            encoder.next_in=const_cast<Bytef *>(pixels+size_t(y)*stride);
            encoder.avail_in=stride;
            pump(false);
        }
        encoder.next_in=nullptr;
    }
    void finish() {
        pump(true);
        chunk("IEND",nullptr,0);
        deflateEnd(&encoder);
        file.reset();
        open=false;
    }
};

// One producer, one compressor and a single spare band. Backpressure limits the
// number of outstanding pixels to one band regardless of the height of the page.
// The PNG stream always sees rows in ascending order. No worker exists at rest.
struct PngWriter {
    Png stream;
    std::thread worker;
    std::mutex mutex;
    std::condition_variable changed;
    std::exception_ptr error;
    Bytes band;
    int width=0,count=0;
    bool stop=false;
    PngWriter()=default;
    PngWriter(const PngWriter &)=delete;
    ~PngWriter() {join();}
    void start(const wstring &path,int w,int h,ClipboardImage *image,Checksums *sums) {
        stream.init(path,w,h,image,sums);
        width=w;
        if (uint64_t(w)*h<262144) return;
        try {worker=std::thread([this]{run();});}
        catch (const std::system_error &) {} // Serial encoding is always available.
    }
    void run() noexcept {
        std::unique_lock<std::mutex> lock(mutex);
        while (true) {
            changed.wait(lock,[&]{return count || stop;});
            if (!count) break;
            lock.unlock();
            try {stream.append(band.data(),width,count);}
            catch (...) {
                lock.lock();
                error=std::current_exception();
                count=0;
                changed.notify_one();
                break;
            }
            lock.lock();
            count=0;
            changed.notify_one();
        }
    }
    void append(Bytes &pixels,int rows) {
        if (!worker.joinable()) {stream.append(pixels.data(),width,rows);return;}
        std::unique_lock<std::mutex> lock(mutex);
        changed.wait(lock,[&]{return !count;});
        if (error) std::rethrow_exception(error);
        if (band.empty()) band.resize(pixels.size());
        band.swap(pixels);
        count=rows;
        changed.notify_one();
    }
    void join() {
        if (worker.joinable()) {
            {std::lock_guard<std::mutex> lock(mutex);stop=true;}
            changed.notify_one();
            worker.join();
        }
    }
    void finish() {
        join();
        if (error) std::rethrow_exception(error);
        stream.finish();
    }
};

// A shared delete-on-close temporary file holds completed PackBits blocks.
// A row is never split, so a reader needs only one compressed block at a time.
struct Spool {
    Handle file;
    int64_t at=0;
    wstring directory;
    explicit Spool(wstring path):directory(std::move(path)) {}
    void append(Bytes &bytes,vector<std::pair<int64_t,unsigned>> &blocks) {
        if (!file.valid()) {
            auto path=directory+L"\\."+wide(randomHex())+L".tmp";
            file.reset(CreateFileW(path.c_str(),GENERIC_READ|GENERIC_WRITE,0,nullptr,CREATE_NEW,
                                   FILE_ATTRIBUTE_TEMPORARY|FILE_FLAG_DELETE_ON_CLOSE,nullptr));
            require(file.valid(),"Cannot create a temporary PSD");
        }
        blocks.emplace_back(at,unsigned(bytes.size()));
        write(file,bytes);
        at+=bytes.size();
        bytes.clear();
    }
    void get(std::pair<int64_t,unsigned> range,Bytes &block) {
        LARGE_INTEGER pos;
        pos.QuadPart=range.first;
        require(SetFilePointerEx(file.h,pos,nullptr,FILE_BEGIN)!=FALSE,"Cannot read the temporary PSD");
        block.resize(range.second);
        file.read(block.data(),range.second);
    }
};

inline unsigned constantSize(int count) {return 2*((count+127)/128)+(count%128==2);}
inline void constant(Bytes &b,int count,uint8_t value) {
    while (count>0) {
        int n=std::min(128,count);
        b.push_back(uint8_t(n>2 ? 257-n : n-1));
        b.push_back(value);
        if (n==2) b.push_back(value);
        count-=n;
    }
}
inline bool blank8(const uint8_t *p) {
    uint64_t v[4];
    memcpy(v,p,sizeof v);
    return !(v[0]|v[1]|v[2]|v[3]);
}
inline void pack(Bytes &b,const uint8_t *p,int width) {
    auto same=[&](int i){return i+2<width && p[4*i]==p[4*i+4] && p[4*i]==p[4*i+8];};
    for (int i=0,j;i<width;i=j) {
        int stop=std::min(i+128,width);
        if (same(i)) {
            uint8_t v=p[4*i];
            j=i+3;
            if (!v) while (j+8<stop && blank8(p+4*j)) j+=8;
            while (j<stop && p[j*4]==v) ++j;
            b.push_back(uint8_t(257-j+i));
            b.push_back(v);
        } else {
            j=i+1;
            while (j<stop && !same(j)) ++j;
            b.push_back(uint8_t(j-i-1));
            while (i<j) { b.push_back(p[4*i]); ++i; }
        }
    }
}
struct PsdLayer {
    struct Row {
        int left=0,right=0;
        unsigned bytes[4]{};
    };
    struct Channel {
        Bytes data;
        vector<std::pair<int64_t,unsigned>> blocks;
    };
    vector<Row> rows;
    Channel channels[4];
    int x0,y0,x1=0,y1=0;
    uint8_t bg[4]{};
    bool filled,single;
    PsdLayer(int w,int h,bool merged,bool background,int color=-1):
        rows(h),x0(w),y0(h),filled(background),single(color>=0) {
        if (background) memcpy(bg,paper,4);
        if (single) for (int k=0;k<3;k++) bg[k]=uint8_t(color>>(16-8*k));
        if (merged) {x0=y0=0;x1=w;y1=h;}
    }
    void append(Spool &spool,const uint8_t *pixels,int w,int h,int top) {
        for (int i=0;i<h;++i) {
            const uint8_t *line=pixels+i*w*4;
            int a=0,b=w;
            if (!filled) {
                while (a+8<=b && blank8(line+4*a)) a+=8;
                while (a<b && !line[a*4+3]) ++a;
                if (a==b) continue;
                while (b>=a+8 && blank8(line+4*b-32)) b-=8;
                while (b>a && !line[4*b-1]) --b;
            }
            int y=i+top;
            Row &row=rows[y];
            x0=std::min(x0,a); x1=std::max(x1,b);
            y0=std::min(y0,y); y1=std::max(y1,y+1);
            row.left=a; row.right=b;
            for (int k=0;k<4;++k) {
                if (k==3?filled:single) continue;
                auto &channel=channels[k];
                auto pos=channel.data.size();
                pack(channel.data,line+4*a+k,b-a);
                row.bytes[k]=unsigned(channel.data.size()-pos);
                if (channel.data.size()>=16384) spool.append(channel.data,channel.blocks);
            }
        }
    }
    size_t sizes(int k,Bytes *counts=nullptr) const {
        size_t total=0;
        for (int i=y0;i<y1;++i) {
            auto &row=rows[i];
            unsigned size=row.bytes[k]?constantSize(row.left-x0)+row.bytes[k]+constantSize(x1-row.right)
                                      :constantSize(x1-x0);
            require(size<=65535,"PSD row is too long");
            total+=size+2;
            if (counts) put16(*counts,size);
        }
        return total;
    }
    void encode(Spool &spool,int k,OutputFile &file,bool header) {
        auto &ch=channels[k];
        Bytes block,out;
        if (header) {
            put16(out,y1>y0);
            sizes(k,&out);
        }
        size_t index=0,offset=0;
        for (int i=y0;i<y1;++i) {
            auto &r=rows[i];
            if (!r.bytes[k]) constant(out,x1-x0,bg[k]);
            else {
                constant(out,r.left-x0,bg[k]);
                if (offset==block.size()) {
                    if (index<ch.blocks.size()) spool.get(ch.blocks[index++],block);
                    else block=std::move(ch.data);
                    offset=0;
                }
                require(offset+r.bytes[k]<=block.size(),"Incomplete PSD channel");
                out.insert(out.end(),block.data()+offset,block.data()+offset+r.bytes[k]);
                offset+=r.bytes[k];
                constant(out,x1-r.right,bg[k]);
            }
            if (out.size()>=32768) {write(file,out);out.clear();}
        }
        write(file,out);
    }
};

struct Psd {
    Spool spool;
    int w,h;
    vector<PsdLayer> layers;
    PsdLayer merged;
    Psd(const wstring &dir,int width,int height,bool background):
        spool(dir),w(width),h(height),merged(w,h,true,background) {
        layers.reserve(layerCount+1);
        if (background) layers.emplace_back(w,h,true,true);
    }
    void finish(const wstring &path,const Json &filters,Checksums *sums=nullptr) {
        static const char *alias[]={"Paper","Perspective","Structure","Planes"};
        static_assert(sizeof(alias)/sizeof(alias[0])==layerCount+1);
        OutputFile file;
        create(file,path);
        file.track(sums,path);
        Bytes header,records;
        size_t size=2;
        for (int i=0;i<int(layers.size());++i) {
            int idx=layerCount+1-int(layers.size())+i;
            const char *name=idx?layerNames[idx-1]:"Paper";
            auto &layer=layers[i];
            if (layer.y1<=layer.y0) pad(records,16);
            else for (int value:{layer.y0,layer.x0,layer.y1,layer.x1}) put32(records,value);
            put16(records,4);
            for (int k:{3,0,1,2}) {
                auto len=layer.sizes(k)+2;
                put16(records,k==3?65535:k); put32(records,len);
                size+=len;
            }
            put(records,"8BIMnorm");
            double op=idx?filters.at("layer_opacity").at(name).get<double>():1.;
            bool visible=!idx || filters.at("layer_visibility").at(name).get<bool>();
            records.insert(records.end(),{uint8_t(std::nearbyint(255*op)),0,uint8_t(visible?0:2),0});
            Bytes extra(8,0);
            extra.push_back(uint8_t(strlen(alias[idx])));
            put(extra,alias[idx]);
            pad(extra,(4-(extra.size()&3))&3);
            put(extra,"8BIMluni");
            auto wideName=wide(name);
            put32(extra,4+((wideName.size()*2+3)&~size_t(3)));
            put32(extra,wideName.size());
            for (auto c:wideName) put16(extra,c);
            pad(extra,(4-(extra.size()&3))&3);
            put32(records,extra.size());
            records.insert(records.end(),extra.begin(),extra.end());
        }
        size+=records.size();
        size_t padded=size+(size&1);
        put(header,"8BPS"); put16(header,1); pad(header,6); put16(header,4);
        put32(header,h); put32(header,w); put16(header,8); put16(header,3); put32(header,0);
        put32(header,28); put(header,"8BIM"); put16(header,0x03ED); put16(header,0); put32(header,16);
        for (int i=0;i<2;++i) {put32(header,144*65536);put16(header,1);put16(header,1);}
        put32(header,padded+8); put32(header,padded); put16(header,65536-unsigned(layers.size()));
        write(file,header); write(file,records);
        for (auto &layer:layers) for (int k:{3,0,1,2}) layer.encode(spool,k,file,true);
        Bytes counts(4+(size&1),0);
        put16(counts,1);
        for (int k=0;k<4;++k) merged.sizes(k,&counts);
        write(file,counts);
        for (int k=0;k<4;++k) merged.encode(spool,k,file,false);
    }
};
} // namespace lc::output
