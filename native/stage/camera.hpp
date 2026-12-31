#pragma once
#include "platform.hpp"

namespace lc {
constexpr double pi = 3.14159265358979323846, rad = pi/180., eps = 1e-9;
struct V {
    double x = 0, y = 0, z = 0;
    V operator+(V b) const { return {x+b.x,y+b.y,z+b.z}; }
    V operator-(V b) const { return {x-b.x,y-b.y,z-b.z}; }
    V operator*(double k) const { return {x*k,y*k,z*k}; }
    double dot(V b) const { return x*b.x + y*b.y + z*b.z; }
    V cross(V b) const { return {y*b.z-z*b.y,z*b.x-x*b.z,x*b.y-y*b.x}; }
    V unit() const {
        const double n = std::sqrt(dot(*this));
        require(n > eps && std::isfinite(n), "Invalid camera direction");
        return *this*(1./n);
    }
};
struct Point { double x, y; };
struct Camera {
    V target, eye, side, up, forward,tilt;
    double w, h, nearZ, farZ, f, extent, distance;
    bool ortho, fisheye;

    Camera(const Json &cam, double width, double height) : w(width), h(height) {
        const auto &lens = cam.at("lens");
        const auto &t = cam.at("target");
        target = {t.at(0),t.at(1),t.at(2)};
        ortho = lens=="orthographic" || lens=="isometric";
        fisheye = lens=="fisheye";
        const double a = cam.at("yaw").get<double>()*rad, b = cam.at("pitch").get<double>()*rad;
        const double roll = cam.at("roll").get<double>()*rad;
        const double fov = cam.value("fov",34.)*rad;
        extent = cam.at("extent");
        require(extent > 0 && w > 0 && h > 0 && fov > 0 && fov <= pi, "Invalid framing parameters");
        const double base = extent/(2*std::tan(fov*.5));
        distance = cam.value("distance", fisheye ? std::max(.64*extent,base) : base);
        nearZ = distance*.001;
        farZ = 100*distance + extent;
        f = ortho ? h/extent : fisheye ? h/fov : h/(2*std::tan(fov*.5));
        const double sh = std::sin(a), ch = std::cos(a), sv = std::sin(b), cv = std::cos(b);
        eye = target + V{sh*cv,sv,ch*cv}*distance;
        forward = (target-eye).unit();
        tilt = V{-sh*sv,cv,-ch*sv}*std::cos(roll) + V{ch,0,-sh}*std::sin(roll);
        side = forward.cross(tilt).unit();
        up = side.cross(forward).unit();
    }
    V local(V p) const {
        V d = p-eye;
        return {side.dot(d), up.dot(d), forward.dot(d)};
    }
    Point screen(V p) const {
        double k = ortho ? f : f/p.z;
        if (fisheye) {
            double r = std::hypot(p.x,p.y);
            if (r > eps) k = f*std::atan2(r,p.z)/r;
        }
        return {w*.5+p.x*k, h*.5-p.y*k};
    }
};

struct Pen { uint32_t rgb; double width, alpha; string name; };
struct Record {
    uint32_t count;
    uint8_t layer, pen, kind, reserved;
};
struct Packet { char magic[4]; uint32_t length, count; };
static_assert(sizeof(Record)==8 && sizeof(V)==24 && sizeof(Packet)==12);
struct Guide { Record record; vector<V> points; bool hidden=false; };

} // namespace lc
