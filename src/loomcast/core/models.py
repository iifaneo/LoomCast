"""Build connected solids, construction axes, cross sections and locating marks only."""
from pathlib import Path

from .validation import keys, label, read_json
from .dna import Nodes
from .space import scalar

ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets"
HEAD_GUIDES_PATH = ASSETS_DIR / "guides" / "头颈.json"

KINDS = ("头像", "手部", "全身", "半身")
DIGITS = ("拇指", "食指", "中指", "无名指", "小指")
SIDES = ("左", "右")  # sides in the neutral front view on the sheet
SEGMENTS = ("近节", "中节", "末节")


def guide_fields(data, required, optional=()):
    """Reject incomplete design objects before projection starts."""
    keys(data, required.union(optional))
    missing = required - data.keys()
    if missing:
        raise ValueError("头颈辅助缺少字段 " + "、".join(sorted(missing)))


def head_guides():
    design = read_json(HEAD_GUIDES_PATH)
    guide_fields(design, {"version", "cheek_split", "eyelid_marks", "portrait_neck"})
    if design["version"] != 1:
        raise ValueError("头颈辅助版本不支持")
    if not 0 < scalar(design["cheek_split"]) < 1:
        raise ValueError("颊面分界落点须在下颌角与颏角之间")
    marks = design["eyelid_marks"]
    guide_fields(marks, {"open", "closed"})
    for names in marks.values():
        if (not isinstance(names, list)
                or not all(label(n) in ("上睑峰", "下睑低点", "闭合点", "睑褶") for n in names)
                or len(set(names)) != len(names)):
            raise ValueError("眼睑定位仅可选不重复的同版细节短标")
    return design


class Builder:
    def __init__(self, dna, *, colored_guides=True):
        self.nodes = Nodes(dna)
        self.colored_guides = colored_guides
        self.forms = {}
        self.guides = []
        self.marks = []

    def form(self, name, size, shape, parent=None, pivot=None):
        spec = dict(id=name, radii=size, anchors={})
        if shape:
            spec.update(surface="loft", profile=shape)
        else:
            spec["surface"] = "ellipsoid"
        if parent:
            spec.update(parent=parent, origin=name+"根", pivot=pivot)
        self.forms[name] = spec

    def point(self, form, name, key, mirror=False, surface=False):
        ref = self.mirror(key) if mirror else key
        self.forms[form]["anchors"][name] = dict(param=ref, map="surface" if surface else "box")

    def mirror(self, key):
        dest = "镜像."+key
        raw = self.nodes.value(key)
        def flip(p):
            return [-p[0], *p[1:]]
        self.nodes.values[dest] = [flip(p) for p in raw] if isinstance(raw[0], list) else flip(raw)
        return dest

    def link(self, name, anchors, pen="辅助"):
        self.guides.append(dict(id=name, anchors=anchors, kind="line",
                                pen=pen if self.colored_guides else "辅助"))

    def joint(self, form, name, at, moves, hinge=False):
        self.forms[form].setdefault("joints", []).append(
            dict(id=name, at=at, moves=moves, hinge=hinge))

    def ring(self, form, key):
        pen = "截面" if self.colored_guides and key != "头.中线" else "辅助"
        self.guides.append(dict(id=form+"·"+key, form=form, path=key, map="surface",
                                kind="line", pen=pen))

    def head(self, parent=None):
        self.form("头", "头.半轴", "头.截面", parent, "头.枢轴")
        for name in ("颅顶", "颅心", "颅底"):
            self.point("头", name, "头."+name)
        for name in ("发际", "眉心", "鼻根", "鼻梁折", "鼻尖", "鼻下点", "鼻底", "唇心", "唇下沟", "颏点"):
            self.forms["头"]["anchors"][name] = dict(param="头."+name, map="frontal")
        # A neutral closed mouth shares its two contact edges. Earlier static
        # model snapshots have no hinge and can be regenerated without one.
        movable = "头.颌枢" in self.nodes.values
        if movable:
            self.forms["头"]["anchors"]["下唇心"] = dict(param="头.唇心", map="frontal")
        jaw = ["下唇心", "唇下沟", "颏点"]
        for side in SIDES:
            left = side == "左"
            ear = side+"耳"
            self.point("头", ear+"根", "头.耳根", left)
            if movable:
                self.point("头", side+"颌枢", "头.颌枢", left)
            jaw.extend(side+k for k in ("下颌角", "颏角", "口轮下"))
            self.form(ear, "耳.半轴", None, "头", "中心")
            for name in ("耳上缘", "耳屏", "耳垂", "耳后缘"):
                self.point(ear, side+name, "耳."+name, left)
            for name in ("额角", "眉头", "眉峰", "眉尾", "内眦", "眼窝", "外眦", "眶内上", "眶顶",
                         "眶外上", "眶外下", "眶底", "眶内下", "鼻根侧", "鼻梁侧", "鼻翼", "鼻翼根",
                         "口轮上", "口轮下", "嘴角", "颧点", "颧弓", "颊折", "颞点", "下颌角", "颏角"):
                self.point("头", side+name, "头."+name, left, surface=True)
            self.marks.extend([side+"嘴角", side+"下颌角"])
        if movable:
            self.joint("头", "下颌", ["左颌枢", "右颌枢"], jaw, hinge=True)
        self.link("颅轴", ["颅顶", "颅心", "颅底"])
        self.link("两耳轴", ["左耳根", "右耳根"])
        self.marks.extend(["发际", "眉心", "鼻根", "鼻尖", "鼻底", "唇心", "颏点"])
        for key in ("头.中线", "头.眼环", "头.鼻底环"):
            self.ring("头", key)

    def hand(self, side="", parent=None):
        palm = side+"掌"
        reverse = side == "右"
        self.form(palm, "掌.半轴", "掌.截面", parent, "掌.腕轴")
        self.point(palm, side+"腕", "掌.腕轴")
        self.point(palm, side+"掌心", "中心")
        for name in ("凹心", "鱼际峰", "小鱼际峰", "腕内", "腕外", "拇掌轴"):
            self.point(palm, side+name, "掌."+name, reverse)
        if "掌.虎口" in self.nodes.values:
            self.point(palm, side+"虎口", "掌.虎口", reverse)
        self.ring(palm, "掌.掌弓")
        self.ring(palm, "掌.腕环")
        self.marks.extend([side+"腕", side+"掌心"])
        rows = [[] for _ in SEGMENTS]
        for digit in DIGITS:
            name = side+digit
            parts = (SEGMENTS[0], SEGMENTS[-1]) if digit == "拇指" else SEGMENTS
            source = palm
            anchors = [side+"腕"]
            if digit == "拇指":
                anchors.append(side+"拇掌轴")
            for index, part in enumerate(parts):
                key = name+part
                anchor = key+"根"
                self.point(source, anchor, "掌."+digit+"根" if index == 0 else "指.关节", reverse)
                self.form(key, digit+"."+part, "指.末节截面" if part == "末节" else "指.截面",
                          source, "指.枢轴")
                anchors.append(anchor)
                if digit != "拇指":
                    rows[index].append(anchor)
                source = key
            self.point(source, name+"尖", "指.尖")
            if not side:
                self.marks.extend([name+"近节根", name+"尖"])
            self.link(name+"·指链", anchors+[name+"尖"])
        thenar = [side+"拇指近节根", side+"鱼际峰"]
        if side+"虎口" in self.forms[palm]["anchors"]:
            thenar.append(side+"虎口")
        self.joint(palm, side+"拇掌骨", [side+"拇掌轴"], thenar)
        for index, row in enumerate(rows):
            self.link(side+"手·"+SEGMENTS[index]+"弧", row, "截面")

    def torso(self, full):
        self.form("骨盆", "骨盆.半轴", "骨盆.截面")
        self.point("骨盆", "胸廓根", "骨盆.腰")
        self.form("胸廓", "胸廓.半轴", "胸廓.截面", "骨盆", "胸廓.腰")
        self.point("胸廓", "颈根", "胸廓.颈窝")
        self.form("颈", "颈.半轴", "颈.截面", "胸廓", "颈.根")
        self.point("颈", "头根", "颈.颅底")
        for name in ("骨盆", "胸廓", "颈"):
            self.ring(name, "躯干.截面环")
        self.point("胸廓", "剑突", "胸廓.剑突")
        self.point("骨盆", "耻骨", "骨盆.耻骨")
        self.point("骨盆", "骶点", "骨盆.骶点")
        self.link("脊柱轴", ["胸廓根", "颈根", "头根"])
        for side in SIDES:
            mirror = side == "左"
            for name in ("锁骨内", "肋缘", "肩胛"):
                self.point("胸廓", side+name, "胸廓."+name, mirror)
            self.point("骨盆", side+"髂嵴", "骨盆.髂嵴", mirror)
            arm, forearm = side+"上臂", side+"前臂"
            self.point("胸廓", arm+"根", "胸廓.肩", mirror)
            self.joint("胸廓", side+"肩带", [side+"锁骨内"], [arm+"根", side+"肩胛"])
            self.marks.extend([arm+"根", forearm+"根", side+"掌根", side+"髂嵴"])
            self.form(arm, "上臂.半轴", "上臂.截面", "胸廓", "上臂.肩轴")
            self.point(arm, forearm+"根", "上臂.肘")
            self.form(forearm, "前臂.半轴", "前臂.截面", arm, "前臂.肘轴")
            self.point(forearm, side+"掌根", "前臂.腕")
            self.link(side+"臂轴", [arm+"根", forearm+"根", side+"掌根"])
            for name in (arm, forearm):
                self.ring(name, "躯干.截面环")
            if full:
                thigh, calf, foot = side+"大腿", side+"小腿", side+"足"
                self.point("骨盆", thigh+"根", "骨盆.髋", mirror)
                self.form(thigh, "大腿.半轴", "大腿.截面", "骨盆", "大腿.髋轴")
                self.point(thigh, calf+"根", "大腿.膝")
                self.form(calf, "小腿.半轴", "小腿.截面", thigh, "小腿.膝轴")
                self.point(calf, foot+"根", "小腿.踝")
                self.form(foot, "足.半轴", "足.截面", calf, "足.踝轴")
                self.point(foot, side+"足尖", "足.趾")
                self.point(foot, side+"足跟", "足.跟")
                self.marks.extend([thigh+"根", calf+"根", foot+"根", side+"足跟", side+"足尖"])
                for name in ("内跖", "外跖", "足背", "足弓"):
                    self.point(foot, side+name, "足."+name, not mirror)
                self.link(side+"足弓轴", [side+"足跟", side+"足尖"])
                self.link(side+"腿轴", [thigh+"根", calf+"根", foot+"根", side+"足尖"])
                for name in (thigh, calf, foot):
                    self.ring(name, "躯干.截面环")
        self.link("肩轴", ["左上臂根", "右上臂根"])
        if full:
            self.link("髋轴", ["左大腿根", "右大腿根"])

    def landmarks(self, full):
        """Internal bone and muscle attachments, leaving all silhouettes to the brush."""
        if "胸廓.胸骨窝" not in self.nodes.values:
            return
        self.point("胸廓", "胸骨窝", "胸廓.胸骨窝")
        self.point("胸廓", "脐位", "胸廓.脐位")
        self.point("颈", "枕下", "颈.枕下")
        self.point("颈", "颈前", "颈.颈前")
        for side in SIDES:
            flip = side == "左"
            self.point("头", side+"乳突", "头.乳突", flip)
            for name in ("胸外折", "腋前", "肋侧"):
                self.point("胸廓", side+name, "胸廓."+name, flip, True)
            self.point("骨盆", side+"髂前", "骨盆.髂前", flip)
            def place(form, parts):
                for name in parts.split():
                    self.point(side+form, side+name, form+"."+name, flip, True)
            place("上臂", "肩峰 三角肌止 肘内 肘外 肘尖")
            place("前臂", "肘窝 桡侧 尺侧 桡骨茎突 尺骨茎突")
            self.marks.extend([side+"肩峰", side+"肘窝"])
            if full:
                place("大腿", "髋外 膝内 膝外 髌上 髌面")
                place("小腿", "胫骨结节 胫前 腓内 腓外 内踝 外踝 跟腱")
                self.marks.extend([side+"髌面", side+"外踝"])

    def portrait_neck(self, design):
        """Attach a neck to the head only when no torso has already supplied it."""
        guide_fields(design, {"head_anchors", "form", "chest_offset", "guides"})
        pins = design["head_anchors"]
        form = design["form"]
        guide_fields(form, {"id", "parent", "origin", "pivot", "orientation", "surface",
                            "radii", "profile", "anchors"})
        if (not isinstance(pins, dict) or not isinstance(form["anchors"], dict)
                or (form["id"], form["parent"], form["orientation"]) != ("颈", "头", "world")
                or label(form["origin"]) not in pins):
            raise ValueError("独立头像的颈柱须接在头部支点，方向使用世界坐标")
        existing = {k for part in self.forms.values() for k in part["anchors"]}
        for name, pin in pins.items():
            guide_fields(pin, {"param"}, {"mirror"})
            if name in existing or type(pin.get("mirror", False)) is not bool:
                raise ValueError(f"头颈辅助锚点重名或镜像开关错误 {name}")
            self.point("头", label(name), label(pin["param"]), pin.get("mirror", False))
        for pin in form["anchors"].values():
            guide_fields(pin, {"param"}, {"map"})
        offset = design["chest_offset"]
        guide_fields(offset, {"origin", "target", "from", "to", "radii"})
        anchors = existing | pins.keys() | form["anchors"].keys()
        if label(offset["origin"]) not in form["anchors"] or label(offset["target"]) in anchors:
            raise ValueError("画外胸骨窝须从颈柱锚点估计，不能覆盖已有锚点")
        anchors.add(offset["target"])
        self.forms[form["id"]] = form
        if not isinstance(design["guides"], list) or not design["guides"]:
            raise ValueError("颈部构造需要辅助线列表")
        names = {s["id"] for s in self.guides}
        sections, muscles = {}, {}
        for spec in design["guides"]:
            link = isinstance(spec, dict) and "anchors" in spec
            guide_fields(spec, {"id", "layer", "pen"} | ({"anchors"} if link else {"form", "path", "map"}),
                         {"via"} if link else ())
            name = label(spec["id"])
            if name in names or spec["layer"] != "结构" or spec["pen"] not in ("辅助", "截面", "背线", "骨点"):
                raise ValueError(f"颈部辅助名称重复、图层或用笔不符 {name}")
            names.add(name)
            if "anchors" in spec:
                refs = spec["anchors"]
                if not isinstance(refs, list) or len(refs) < 2 or any(label(k) not in anchors for k in refs):
                    raise ValueError(f"颈部辅助缺少有效锚点 {name}")
                if "via" in spec:
                    spec = spec.copy()
                    via = spec.pop("via")
                    if (len(refs) != 2 or refs[0] not in pins or refs[1] != offset["target"]
                            or not isinstance(via, list) or not via):
                        raise ValueError(f"颈侧肌须从头部锚点经截环至胸骨窝 {name}")
                    mids = {}
                    for ring in via:
                        key = label(name+"·"+label(ring))
                        if key in anchors:
                            raise ValueError(f"颈部截环交点重名 {key}")
                        anchors.add(key)
                        mids[key] = ring
                    muscles[name] = dict(start=refs[0], end=refs[1], via=mids)
                    spec["anchors"] = [refs[0], *mids, refs[1]]
            elif spec.get("form") != form["id"] or spec.get("map") != "surface" or not spec.get("path"):
                raise ValueError(f"截环须引用颈柱表面和 DNA 节点路径 {name}")
            else:
                sections[name] = label(spec["path"])
            self.guides.append(spec if self.colored_guides else dict(spec, pen="辅助"))
        if any(ring not in sections for m in muscles.values() for ring in m["via"].values()):
            raise ValueError("颈侧肌引用的截环不存在")
        return dict(origin=form["origin"], chest_offset=offset, guides=[s["id"] for s in design["guides"]],
                    sections=sections, muscles=muscles)

    def build(self, model, *, portrait_neck=False, head_marks=False):
        if model == "头像":
            self.head()
        elif model == "手部":
            self.hand()
        elif model in ("半身", "全身"):
            self.torso(model == "全身")
            self.head("颈")
            self.landmarks(model == "全身")
            for side in SIDES:
                self.hand(side, side+"前臂")
        else:
            raise ValueError(f"不支持的模型 {model}")
        extra = {}
        if head_marks and model == "头像":
            extra["outline_metrics"] = True
        if "头" in self.forms:
            design = head_guides()
            extra["cheek_split"] = design["cheek_split"]
            extra["eyelid_marks"] = design["eyelid_marks"]
            if model == "头像" and portrait_neck:
                extra["neck"] = self.portrait_neck(design["portrait_neck"])
        return dict(forms=list(self.forms.values()), guides=self.guides, marks=self.marks, **extra), self.nodes
