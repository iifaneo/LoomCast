#pragma once
#include "jaw.hpp"
#include <set>

namespace lc {
struct DetailSet {
    // Scene metadata still accepts detail groups. Nothing is painted for them.
    wstring path;
    std::set<string> groups;
    bool load() {
        if (!groups.empty()) return true;
        if (path.empty()) return false;
        return decode(readJson(path));
    }
    bool decode(const Json &data) {
        const auto &items=data.at("groups");
        require(items.is_array() && items.size()<=8,"Invalid detail group");
        groups=items.get<std::set<string>>();
        return true;
    }
};
} // namespace lc
