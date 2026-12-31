"""Sparse, pose-aware landmarks. A detail can only become a short locating mark."""
from .validation import keys, number
from .models import DIGITS, SIDES
from .space import add, mix, rotate

GROUPS = ("Eyelids", "Lips", "NoseAndEar", "HairVolume", "Nails", "FingerPad", "Toes", "GarmentEdges")


def available(model):
    result = []
    if model != "hand":
        result.extend(("Eyelids", "Lips", "NoseAndEar", "HairVolume"))
    if model != "portrait":
        result.extend(("Nails", "FingerPad"))
    if model == "full_body":
        result.append("Toes")
    if model in ("half_body", "full_body"):
        result.append("GarmentEdges")
    return result


def validate_details(model, selected, expression):
    if not isinstance(selected, list) or any(g not in available(model) for g in selected):
        raise ValueError(f"Available detail_marks for {model} include {available(model)}")
    if len(selected) != len(set(selected)):
        raise ValueError("Select each detail group only once")
    keys(expression, {"LeftEyeOpenness", "RightEyeOpenness"} if model != "hand" else set())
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
            raise ValueError(f"Duplicate detail anchor {name}")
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
        head = self.forms["Head"]
        delta = rotate(head.frame.rows, head.local((0, dy, dz)))
        self.put(group, "Head", name, key, add(mix(self.at(a), self.at(b), t), delta), lower)

    def head(self):
        for side in SIDES:
            left = side == "Left"
            opening = self.eyes.openings[side]
            for name, key in opening.keys.items():
                self.put("Eyelids", "Head", side+name, key, opening.point(name))
            for name in ("CupidPeak", "LowerLipSide"):
                self.between("Lips", side+name, "Lip."+name, "LipCenter", side+"MouthCorner", name == "LowerLipSide")
            self.between("NoseAndEar", side+"Nostril", "Nose.Nostril", "Subnasale", side+"NoseWing")
            for name in ("HelixFold", "Concha", "Antihelix"):
                self.surface("NoseAndEar", side+"Ear", side+name, "Ear."+name, left)
            for name in ("Sideburn", "SideVolume", "BehindEar"):
                self.surface("HairVolume", "Head", side+name, "Hair."+name, left)
        self.offset("Lips", "Head", "LipTubercle", "Lip.LipTubercle", "LipCenter")
        self.offset("Lips", "Head", "LowerLipEdge", "Lip.LowerLipEdge", "LipCenter", lower=True)
        self.offset("NoseAndEar", "Head", "Columella", "Nose.Columella", "Subnasale")
        self.offset("HairVolume", "Head", "HairTop", "Hair.CrownVolume", "Crown")
        for name in ("Parting", "HairWhorl", "Fringe", "BackVolume"):
            self.surface("HairVolume", "Head", name, "Hair."+name)

    def hand(self, side):
        flip = side == "Right"
        self.surface("FingerPad", side+"Palm", side+"HandBackPeak", "Palm.HandBackPeak", flip)
        for digit in DIGITS:
            root = side+digit
            for part, name in (("Proximal", "KnucklePad"), ("Middle", "MiddlePad"), ("Distal", "FingerPad")):
                form = root+part
                if form not in self.forms:
                    continue
                self.surface("FingerPad", form, root+name, "Finger."+name, flip)
                self.surface("FingerPad", form, form+"DorsalKnuckle", "Finger.DorsalKnuckle", flip)
            for name in ("NailRoot", "NailTip"):
                self.surface("Nails", root+"Distal", root+name, "Finger."+name, flip)

    def foot(self, side):
        for name in ("BigToeTip", "SecondToeTip", "MiddleToeTip", "FourthToeTip", "LittleToeTip", "BigToeRoot", "LittleToeRoot"):
            base = {"BigToeRoot": "InnerMetatarsal", "LittleToeRoot": "OuterMetatarsal"}.get(name, "FootTip")
            # These are internal toe axes inside the coarse shoe/foot wedge.
            self.offset("Toes", side+"Foot", side+name, "Foot."+name, side+base,
                        flip=side == "Right", surface=False)

    def clothing(self):
        for form, names in (("Neck", ("CollarFront", "CollarBack")), ("Pelvis", ("WaistFront",))):
            for name in names:
                self.surface("GarmentEdges", form, name, "Clothing."+name)
        for side in SIDES:
            for form, names in (("Neck", ("CollarSide",)), ("Pelvis", ("WaistSide", "Hem")),
                                (side+"UpperArm", ("ShoulderSeam",)), (side+"Forearm", ("InnerSleeve", "OuterSleeve")),
                                (side+"Calf", ("InnerCuff", "OuterCuff"))):
                if form in self.forms:
                    for name in names:
                        self.surface("GarmentEdges", form, side+name, "Clothing."+name, side == "Left")

    def build(self):
        if "Head" in self.forms:
            self.head()
        for side in ("", *SIDES):
            if side+"Palm" in self.forms:
                self.hand(side)
            if side+"Foot" in self.forms:
                self.foot(side)
        if "Ribcage" in self.forms:
            self.clothing()
        return self.groups
