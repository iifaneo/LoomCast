"""Sparse, pose-aware landmarks. A detail can only become a short locating mark."""
from .validation import keys, number
from .models import DIGITS, SIDES
from .space import add, mix, rotate

GROUPS = ("眼睑", "口唇", "鼻耳", "发量", "指甲", "指垫", "趾群", "衣口")


def available(model):
    result = []
    if model != "手部":
        result.extend(("眼睑", "口唇", "鼻耳", "发量"))
    if model != "头像":
        result.extend(("指甲", "指垫"))
    if model == "全身":
        result.append("趾群")
    if model in ("半身", "全身"):
        result.append("衣口")
    return result


def validate_details(model, selected, expression):
    if not isinstance(selected, list) or any(g not in available(model) for g in selected):
        raise ValueError(f"{model} 的 detail_marks 可选 {available(model)}")
    if len(selected) != len(set(selected)):
        raise ValueError("detail_marks 不要重复选择同一个部位")
    keys(expression, {"左眼开度", "右眼开度"} if model != "手部" else set())
    for key, value in expression.items():
        number(value, 0, 1, key)


class DetailPoints:
    """Work in the local form after pose and joint rotations, before camera projection."""
    def __init__(self, tree, jaw, eyes):
        self.nodes = tree.nodes
        self.forms = tree.forms
        self.anchors = tree.anchors
        self.jaw = jaw
        self.eyes = eyes
        self.groups = {}

    def at(self, name):
        return self.anchors[name]["world"]

    def put(self, group, form, name, key, point, lower=False, surface=True):
        if name in self.anchors:
            raise ValueError(f"细节锚点重名 {name}")
        if lower and self.jaw:
            point = self.jaw.move(point)
        self.anchors[name] = dict(form=form, world=point, surface=surface, detail=group, param=key)
        self.groups.setdefault(group, []).append(name)

    def surface(self, group, form, name, key, flip=False):
        u, v, w = self.nodes.point(key)
        xyz = self.forms[form].world((-u if flip else u, v, w), "surface")
        self.put(group, form, name, key, xyz)

    def offset(self, group, form, name, key, start, flip=False, lower=False, surface=True):
        x, y, z = self.nodes.point(key)
        body = self.forms[form]
        delta = rotate(body.frame.rows, body.local((-x if flip else x, y, z)))
        self.put(group, form, name, key, add(self.at(start), delta), lower, surface)

    def between(self, group, name, key, a, b, lower=False):
        # t runs along the landmark chord. The offsets use normalized head axes.
        t, dy, dz = self.nodes.point(key)
        number(t, 0, 1, key)
        head = self.forms["头"]
        delta = rotate(head.frame.rows, head.local((0, dy, dz)))
        self.put(group, "头", name, key, add(mix(self.at(a), self.at(b), t), delta), lower)

    def head(self):
        for side in SIDES:
            left = side == "左"
            opening = self.eyes.openings[side]
            for name, key in opening.keys.items():
                self.put("眼睑", "头", side+name, key, opening.point(name))
            for name in ("唇峰", "下唇侧"):
                self.between("口唇", side+name, "唇."+name, "唇心", side+"嘴角", name == "下唇侧")
            self.between("鼻耳", side+"鼻孔", "鼻.鼻孔", "鼻下点", side+"鼻翼")
            for name in ("耳轮折", "耳甲", "对耳轮"):
                self.surface("鼻耳", side+"耳", side+name, "耳."+name, left)
            for name in ("鬓角", "侧量", "耳后"):
                self.surface("发量", "头", side+name, "发."+name, left)
        self.offset("口唇", "头", "唇珠", "唇.唇珠", "唇心")
        self.offset("口唇", "头", "下唇前缘", "唇.下唇前缘", "唇心", lower=True)
        self.offset("鼻耳", "头", "鼻小柱", "鼻.鼻小柱", "鼻下点")
        self.offset("发量", "头", "发顶", "发.顶量", "颅顶")
        for name in ("分缝", "发旋", "额前", "枕量"):
            self.surface("发量", "头", name, "发."+name)

    def hand(self, side):
        flip = side == "右"
        self.surface("指垫", side+"掌", side+"掌背峰", "掌.掌背峰", flip)
        for digit in DIGITS:
            root = side+digit
            for part, name in (("近节", "掌指垫"), ("中节", "中节垫"), ("末节", "指垫")):
                form = root+part
                if form not in self.forms:
                    continue
                self.surface("指垫", form, root+name, "指."+name, flip)
                self.surface("指垫", form, form+"背节", "指.背节", flip)
            for name in ("甲根", "甲尖"):
                self.surface("指甲", root+"末节", root+name, "指."+name, flip)

    def foot(self, side):
        for name in ("拇趾端", "二趾端", "中趾端", "四趾端", "小趾端", "拇趾根", "小趾根"):
            base = {"拇趾根": "内跖", "小趾根": "外跖"}.get(name, "足尖")
            # These are internal toe axes inside the coarse shoe/foot wedge.
            self.offset("趾群", side+"足", side+name, "足."+name, side+base,
                        flip=side == "右", surface=False)

    def clothing(self):
        for form, names in (("颈", ("领前", "领后")), ("骨盆", ("腰前",))):
            for name in names:
                self.surface("衣口", form, name, "衣."+name)
        for side in SIDES:
            for form, names in (("颈", ("领侧",)), ("骨盆", ("腰侧", "下摆")),
                                (side+"上臂", ("肩缝",)), (side+"前臂", ("袖内", "袖外")),
                                (side+"小腿", ("裤脚内", "裤脚外"))):
                if form in self.forms:
                    for name in names:
                        self.surface("衣口", form, side+name, "衣."+name, side == "左")

    def build(self):
        if "头" in self.forms:
            self.head()
        for side in ("", *SIDES):
            if side+"掌" in self.forms:
                self.hand(side)
            if side+"足" in self.forms:
                self.foot(side)
        if "胸廓" in self.forms:
            self.clothing()
        return self.groups
