#pragma once
#include "print.hpp"
#include "sight.hpp"
#include <charconv>

namespace lc::output {
inline void textFile(const wstring &path,const string &s,Checksums *sums=nullptr) {
    OutputFile file;
    create(file,path);
    file.track(sums,path);
    require(s.size()<=16*1024*1024,"Export data exceeds 16 MiB");
    file.write(s.data(),DWORD(s.size()));
}
inline string color(const Pen &pen) {
    char rgb[8];
    sprintf_s(rgb,"#%06X",pen.rgb);
    return rgb;
}
// The print IR consists exclusively of finite, four-decimal floats. CPython
// emits decimal notation from 0.0001 onward, including a mandatory .0 for
// integral floats and the sign bit of negative zero.
inline string number(double v,bool json=false) {
    char buf[48];
    auto result=std::to_chars(buf,buf+sizeof buf,v,std::chars_format::fixed,4);
    require(result.ec==std::errc() && std::isfinite(v),"Invalid output coordinates");
    auto end=result.ptr;
    while (end[-1]=='0') --end;
    if (end[-1]=='.') end+=json?1:-1;
    if (!json && end-buf==2 && buf[0]=='-' && buf[1]=='0') return "0";
    return string(buf,end);
}
inline string xml(const string &s) {
    string out;
    bool single=s.find('"')!=string::npos && s.find('\'')==string::npos;
    out+=single?'\'':'"';
    for (char c:s) switch (c) {
        case '&':out+="&amp;";break;
        case '<':out+="&lt;";break;
        case '>':out+="&gt;";break;
        case '\n':out+="&#10;";break;
        case '\r':out+="&#13;";break;
        case '\t':out+="&#9;";break;
        case '"':out+=single?"\"":"&quot;";break;
        default:out+=c;
    }
    out+=single?'\'':'"';
    return out;
}
inline string svgHeader(const Page &page,const string &title,bool transparent) {
    auto w=std::to_string(page.w),h=std::to_string(page.h);
    auto size="width=\""+w+"\" height=\""+h+"\"";
    string s="<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
             "<svg xmlns=\"http://www.w3.org/2000/svg\""
             " xmlns:inkscape=\"http://www.inkscape.org/namespaces/inkscape\""
             " version=\"1.1\" "+size+" viewBox=\"0 0 "+w+" "+h+"\">\n  <title>"+title+"</title>\n";
    if (!transparent) s+="  <rect id=\"paper-bg\" "+size+" fill=\"#FAF8F4\" />\n";
    return s;
}
inline string svgGroup(const Page &page,int index,const Json &filters) {
    string name=layerNames[index];
    bool visible=filters.at("layer_visibility").at(name);
    double opacity=filters.at("layer_opacity").at(name), weight=filters.at("stroke_scale");
    string s="  <g id=\""+name+"\" inkscape:groupmode=\"layer\" inkscape:label=\""+name+
             "\" opacity=\""+number(opacity)+"\""+(visible?"":" style=\"display:none\"")+">\n";
    if (visible) for (auto &line:page.lines) {
        auto &p=line.pen;
        if (line.layer!=index || !filters.at("pen_visibility").value(p.name,true)) continue;
        s+="    <polyline points=\"";
        bool first=true;
        for (auto pt:line.points) {
            if (!first) s+=' ';
            s+=number(pt.x);s+=',';s+=number(pt.y);
            first=false;
        }
        s+="\" fill=\"none\" stroke=\""+color(p)+"\" stroke-width=\""+number(std::max(.1,p.width*weight))+
           "\" stroke-opacity=\""+number(line.opacity())+"\" stroke-linecap=\"round\" stroke-linejoin=\"round\""
           " data-part="+xml(line.part)+" data-pen="+xml(p.name)+(line.occluded?" data-occluded=\"true\"":"")+" />\n";
    }
    return s+"  </g>\n";
}
inline string splitName(int layer) {return "0"+std::to_string(layer+1)+"-"+layerNames[layer]+".svg";}
inline void svg(const Page &page,const Json &filters,const wstring &folder,bool transparent,bool layered,bool split,Checksums *sums=nullptr) {
    OutputFile all;
    auto layers=folder+L"\\layers";
    auto emit=[&](const string &s){all.write(s.data(),DWORD(s.size()));};
    if (layered) {
        auto path=folder+L"\\guides.svg";
        create(all,path);all.track(sums,path);
        emit(svgHeader(page,"LoomCast Guides",transparent));
    }
    if (split) require(CreateDirectoryW(layers.c_str(),nullptr)!=FALSE,"Cannot create SVG layer directory");
    for (int i=0;i<layerCount;++i) {
        auto group=svgGroup(page,i,filters);
        if (layered) emit(group);
        if (split) textFile(layers+L"\\"+wide(splitName(i)),
            svgHeader(page,string("LoomCast - ")+layerNames[i],transparent||i!=0)+group+"</svg>\n",sums);
    }
    if (layered) emit("</svg>\n");
}
// Exactly json.dumps(..., sort_keys=True, separators=(",", ":"), ensure_ascii=False)
// for the public v1 schema. Hashing is independent of indentation and file paths.
inline string canonical(const Page &page) {
    string data="{\"height\":"+std::to_string(page.h)+",\"layers\":"+Json(layerNames).dump()+","
                "\"occlusion_mode\":\""+modes[page.mode]+"\",\"paper\":true,\"strokes\":[";
    bool first=true;
    for (auto &line:page.lines) {
        if (!first) data+=',';
        first=false;
        auto &p=line.pen;
        data+="{\"color\":\""+color(p)+"\",\"layer\":\""+layerNames[line.layer]+
              "\",\"occluded\":"+(line.occluded?"true":"false")+",\"opacity\":"+number(p.alpha,true)+",\"part\":"+Json(line.part).dump()+
              ",\"pen\":"+Json(p.name).dump()+",\"points\":[";
        bool begin=true;
        for (auto pt:line.points) {
            if (!begin) data+=',';
            begin=false;
            data+='['; data+=number(pt.x,true); data+=','; data+=number(pt.y,true); data+=']';
        }
        data+="],\"width\":"+number(p.width,true)+"}";
    }
    data+="],\"version\":1,\"width\":"+std::to_string(page.w)+"}";
    return data;
}
inline string printHash(const Page &page,const wstring &saveAs=L"") {
    auto data=canonical(page);
    Digest d;
    d.update(data.data(),data.size());
    if (!saveAs.empty()) textFile(saveAs,data);
    return d.finish();
}
} // namespace lc::output
