#pragma once
#include "platform.hpp"

// UI strings are drawn only on the UI thread. Sessions and IPC keep English
// values. The idle canvas needs only its pre-rendered toolbar, not this catalog.
namespace lc::language {
inline bool chinese=PRIMARYLANGID(GetUserDefaultUILanguage())==LANG_CHINESE;
inline const Json &catalog() {
    static const Json data=readJson(appDirectory()+L"geometry\\language.json");
    return data;
}
inline string lookup(const char *table,const string &key) {
    if (key.empty()) return key;
    auto &dict=catalog().at(table);
    auto it=dict.find(key);
    return it==dict.end()?key:it->get<string>();
}
inline string tr(const string &text) {
    return chinese?lookup("zh",text):text;
}
inline wstring translated(const wstring &text) {return chinese?wide(tr(utf8(text))):text;}
inline string name(const string &key) {return lookup(chinese?"zh":"en",key);}
inline string character(const string &key) {
    return key=="base_female" || key=="base_male" ? tr(key):key;
}
inline string view(const string &key) {
    if (key.size()>5 && key.compare(0,5,"View ")==0 && key.find_first_not_of("0123456789",5)==string::npos)
        return tr("View ")+key.substr(5);
    return key;
}

// Match a complete service message, never search and replace words in a path,
// user-entered name or note. Catalog templates are sorted by literal length.
inline string message(const string &text,int depth=0) {
    if (!chinese || text.empty() || depth>3) return text;
    string exact=tr(text);
    if (exact!=text) return exact;
    for (auto &record:catalog().at("messages")) {
        auto &parts=record.at(0),&slots=record.at(1);
        const auto &first=parts.at(0).get_ref<const string&>();
        const auto &last=parts.back().get_ref<const string&>();
        if (first.size()+last.size()>text.size() || text.compare(0,first.size(),first) ||
            text.compare(text.size()-last.size(),last.size(),last)) continue;
        size_t offset=first.size();
        vector<string> values(slots.size());
        bool valid=true;
        for (size_t i=0;i<slots.size();++i) {
            auto &sep=parts.at(i+1).get_ref<const string&>();
            size_t end=i+1==slots.size()?text.size()-last.size():text.find(sep,offset);
            size_t slot=slots.at(i).get<size_t>();
            if (end==string::npos || end<offset || slot>=values.size()) {valid=false;break;}
            auto val=text.substr(offset,end-offset);
            if (!values[slot].empty() && val!=values[slot]) {valid=false;break;}
            values[slot]=std::move(val);
            offset=end+sep.size();
        }
        if (!valid) continue;
        const auto &target=record.at(2).get_ref<const string&>();
        string result;
        for (size_t i=0;i<target.size();++i) {
            if (target[i]=='{' && i+2<target.size() && target[i+2]=='}') {
                size_t k=target[i+1]-'0';
                if (k>=values.size()) {valid=false;break;}
                auto &value=values[k];
                bool nested=(first=="Registration " && k==2) ||
                    first=="Trial failed. " || first=="Drag failed · " || first=="Export failed · ";
                bool point=(first=="View " && k==1) || first=="Marked " ||
                    (first.empty() && k==0 && last.empty() && parts.size()==5);
                if (first=="Source DNA · " && k==0) result+=character(value);
                else result+=nested?message(value,depth+1):point?tr(value):value;
                i+=2;
            } else result+=target[i];
        }
        if (valid) return result;
    }
    return view(text);
}
inline string summary(const string &text) {
    if (!chinese) return text;
    string result;
    size_t start=0;
    while (start<text.size()) {
        size_t end=text.find('\n',start);
        auto line=text.substr(start,end-start);
        const string bullet="  • ";
        if (line.compare(0,bullet.size(),bullet)==0)
            line=bullet+message(line.substr(bullet.size()));
        else if (line.compare(0,2,"  ")!=0) {
            if (line.size()>2 && line.back()==')') {
                size_t at=line.rfind(" px (");
                if (at!=string::npos) line=line.substr(0,at+5)+tr(line.substr(at+5,line.size()-at-6))+")";
            }
            line=message(line);
        }
        result+=line;
        if (end==string::npos) break;
        result+='\n';
        start=end+1;
    }
    return result;
}
} // namespace lc::language
