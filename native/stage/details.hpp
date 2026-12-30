#pragma once
#include "jaw.hpp"
#include <map>

namespace lc {
struct DetailSet {
    struct Pin {
        V point{};
        bool attached=false, lower=false, showOpen=false, showClosed=false;
        int eye=-1, lid=-1;
    };
    wstring path;
    size_t before=0;
    V pivot;
    int pen=-1;
    std::map<string,vector<Pin>> groups;
    bool load(const vector<Guide> &guides,const vector<Eye> &motion,const vector<Pen> &pens) {
        if (!groups.empty()) return true;
        if (path.empty()) return false;
        return decode(readJson(path),guides,motion,pens);
    }
    bool decode(const Json &data,const vector<Guide> &guides,const vector<Eye> &motion,const vector<Pen> &pens) {
        pivot=triple(data.at("hinge"));
        before=data.at("before").get<size_t>();
        require(before<=guides.size(),"无效的定位插入位置");
        for (int i=0;i<int(pens.size());i++) if (pens[i].name=="细节定位") pen=i;
        require(pen>=0,"缺少细节画笔");
        auto &items=data.at("groups");
        require(items.is_object() && items.size()<=8, "无效的细节组");
        std::map<string,vector<Pin>> result;
        for (auto &[name,group]:items.items()) {
            require(group.is_array() && group.size()<=512,"无效的细节定位组");
            auto &pins=result[name];
            for (auto &info:group) {
                auto &pin=pins.emplace_back();
                if (name=="眼睑") {
                    require(motion.size()==2 && (info.at(0)=="左" || info.at(0)=="右"),"无效的眼睑定位组");
                    pin.attached=true;
                    pin.eye=info.at(0)==motion[0].side ? 0:1;
                    pin.lid=Jaw::index(info.at(1),0,3);
                    pin.showOpen=info.at(2);
                    pin.showClosed=info.at(3);
                } else {
                    pin.point=triple(info.at(0));
                    pin.attached=info.at(1);
                    pin.lower=info.at(2);
                }
            }
        }
        groups=std::move(result);
        return true;
    }
    template<typename Emit>
    void draw(const Json &selected, const vector<Eye> &eyes, const HeadMotion &head,
              const Jaw &jaw, double angle, Emit emit) const {
        double c=std::cos(angle*rad),s=std::sin(angle*rad);
        for (auto &name:selected) {
            for (auto &pin:groups.at(name.get_ref<const string&>())) {
                V point=pin.point;
                if (pin.eye>=0) {
                    const auto &eye=eyes.at(pin.eye);
                    if (!(eye.open?pin.showOpen:pin.showClosed)) continue;
                    point=eye.details.at(pin.lid);
                }
                if (angle!=0. && pin.lower) {
                    V d=point-pivot;
                    point=pivot+d*c+jaw.axis.cross(d)*s+jaw.axis*(jaw.axis.dot(d)*(1.-c));
                }
                emit(pin.attached?head.world(point):point,pen);
            }
        }
    }
};
} // namespace lc
