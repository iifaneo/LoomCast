#pragma once
#include "language.hpp"

// Accept pre-English v1 records at schema boundaries. Do not translate paths,
// preset titles, view names, artist notes or arbitrary workspace character names.
namespace lc::identifiers {
inline string identifier(const string &value) {
    if (std::all_of(value.begin(),value.end(),[](unsigned char c){return c<128;})) return value;
    const auto &aliases=language::catalog().at("aliases");
    auto exact=aliases.find(value);
    if (exact!=aliases.end()) return exact->get<string>();
    auto bracket=value.find('[');
    if (bracket==string::npos) return value;
    string base=value.substr(0,bracket);
    auto i=bracket;
    while (i<value.size() && value[i]=='[') {
        size_t start=++i;
        i=value.find_first_not_of("0123456789",start);
        if (i==string::npos || i==start || value[i]!=']') return value;
        ++i;
    }
    auto key=aliases.find(base);
    if (i==value.size()) return key!=aliases.end()?key->get<string>()+value.substr(bracket):value;
    auto &zh=language::catalog().at("zh");
    for (string form:{"Head","Neck"}) {
        if (base!=zh.at(form).get<string>()+zh.at("Section").get<string>()) continue;
        for (string end:{"LeftEnd","RightEnd","FrontEnd","BackEnd"})
            if (value.substr(i)==zh.at(end)) return form+"Section"+value.substr(bracket,i-bracket)+end;
    }
    return value;
}
inline string character(const string &value) {
    auto key=identifier(value);
    return key=="base_female" || key=="base_male"?key:value;
}
template<class Record>
inline void keyed(Record &record) {
    if (!record.is_object()) return;
    bool changed=false;
    for (auto &[key,item]:record.items()) if (identifier(key)!=key) {changed=true;break;}
    if (!changed) return;
    Record renamed=Record::object();
    for (auto &[key,item]:record.items()) {
        auto name=identifier(key);
        if (renamed.contains(name)) throw std::runtime_error("Duplicate identifier after conversion: "+name);
        renamed[name]=item;
    }
    record=std::move(renamed);
}
template<class Record>
inline void settings(Record &data) {
    if (!data.is_object()) return;
    for (auto key:{"dna","model","lens","lens_override"}) {
        if (!data.contains(key) || !data.at(key).is_string()) continue;
        auto &v=data.at(key).template get_ref<string&>();
        v=string(key)=="dna"?character(v):identifier(v);
    }
    for (auto key:{"pose","expression","layer_visibility","layer_opacity","pen_visibility",
                   "observed","register","check","adjust"})
        if (data.contains(key)) keyed(data.at(key));
    for (auto key:{"camera","scene","display_filters","delta"})
        if (data.contains(key)) settings(data.at(key));
    if (data.contains("views") && data.at("views").is_array())
        for (auto &v:data.at("views")) settings(v);
    for (auto key:{"detail_marks","show_layers","hide_layers"})
        if (data.contains(key) && data.at(key).is_array())
            for (auto &v:data.at(key)) if (v.is_string()) v=identifier(v.template get<string>());
}
} // namespace lc::identifiers
