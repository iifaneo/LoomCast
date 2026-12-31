#pragma once
#include "pose.hpp"

namespace lc {
// Precompiled hinge basis. Keep closed-mouth records intact. The open mouth
// has extra lines, and each replacement must keep its original drawing order.
struct Jaw {
    struct Vertex { V center, radius; };
    struct Curve { Guide guide; vector<Vertex> vertices; };
    struct Block { size_t index; vector<Curve> curves; };
    V axis{};
    Pose pose;
    vector<Block> blocks;
    double previous = -1;
    static int index(const Json &n, int lo, int hi) {
        require(n.is_number_integer() && n>=lo && n<=hi, "Jaw index out of bounds");
        return n.get<int>();
    }
    void load(const wstring &path, const vector<Guide> &guides, size_t pens) {
        Handle file;
        file.open(path);
        decode(file,guides,pens);
        file.expectEnd();
    }
    void decode(const Handle &file,const vector<Guide> &guides,size_t pens) {
        Packet head{};
        file.read(&head, sizeof head);
        size_t count=guides.size();
        require(!memcmp(head.magic,"LCJ2",4) && head.count==count, "Incompatible jaw record");
        auto meta=file.json(head.length);
        pose.init(meta.at("pose"),guides);
        axis=triple(meta.at("axis"));
        require(std::abs(axis.dot(axis)-1.)<1e-10,"Invalid jaw axis");
        auto &rows=meta.at("blocks");
        require(rows.is_array() && !rows.empty() && rows.size()<=count,"Incomplete jaw data");
        int prev=-1, total=0;
        for (auto &row:rows) {
            auto &block=blocks.emplace_back();
            prev=index(row.at(0),prev+1,int(count)-1);
            block.index=prev;
            auto &items=row.at(1);
            require(items.is_array() && !items.empty() && items.size()<=8,"Incomplete jaw stroke");
            for (auto &e:items) {
                auto &curve=block.curves.emplace_back();
                uint8_t layer=uint8_t(index(e.at(0),0,layerCount-1)), pen=uint8_t(index(e.at(1),0,int(pens)-1));
                uint8_t kind=uint8_t(index(e.at(2),0,0));
                int n=index(e.at(3),2,8192);
                total+=n;
                require(total<=32768,"Jaw stroke is too long");
                curve.guide.record={uint32_t(n),layer,pen,kind,0};
                curve.vertices.resize(n);
                curve.guide.points.resize(n);
                file.read(curve.vertices.data(),DWORD(n*sizeof(Vertex)));
                for (auto &v:curve.vertices)
                    require(v.center.dot(v.center)<1e20 && v.radius.dot(v.radius)<1e20,"Invalid jaw coordinates");
            }
        }
    }
    const Guide *neckLink() const {
        if (!pose.neck.heights.empty()) for (auto &block:blocks)
            if (block.index==pose.neck.ids[2]) return &block.curves[0].guide;
        return nullptr;
    }
    void move(double angle) {
        if (previous==angle) return;
        double c=std::cos(angle*rad), s=std::sin(angle*rad);
        for (auto &block:blocks) for (auto &curve:block.curves) {
            for (size_t i=0;i<curve.vertices.size();++i) {
                auto &v=curve.vertices[i];
                curve.guide.points[i]=v.center+v.radius*c+axis.cross(v.radius)*s;
            }
        }
        previous=angle;
    }
};
} // namespace lc
