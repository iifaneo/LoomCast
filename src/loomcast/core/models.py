"""Build connected solids, construction axes, cross sections and calibration anchors."""
from pathlib import Path

from .validation import keys, label, read_json
from .dna import Nodes
from .space import scalar

ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets"
HEAD_GUIDES_PATH = ASSETS_DIR / "guides" / "head_neck.json"

KINDS = ("portrait", "hand", "full_body", "half_body")
DIGITS = ("Thumb", "IndexFinger", "MiddleFinger", "RingFinger", "LittleFinger")
SIDES = ("Left", "Right")  # sides in the neutral front view on the sheet
SEGMENTS = ("Proximal", "Middle", "Distal")


def guide_fields(data, required, optional=()):
    """Reject incomplete design objects before projection starts."""
    keys(data, required.union(optional))
    missing = required - data.keys()
    if missing:
        raise ValueError("Missing head and neck guide fields " + ", ".join(sorted(missing)))


def head_guides():
    design = read_json(HEAD_GUIDES_PATH)
    guide_fields(design, {"version", "cheek_split", "eyelid_marks", "portrait_neck"})
    if design["version"] != 1:
        raise ValueError("Unsupported head and neck guide version")
    if not 0 < scalar(design["cheek_split"]) < 1:
        raise ValueError("CheekSplit must lie between JawAngle and ChinCorner")
    marks = design["eyelid_marks"]
    guide_fields(marks, {"open", "closed"})
    for names in marks.values():
        if (not isinstance(names, list)
                or not all(label(n) in ("UpperLidPeak", "LowerLidLow", "ClosedPoint", "LidCrease") for n in names)
                or len(set(names)) != len(names)):
            raise ValueError("Use distinct eyelid marks from the current detail model")
    return design


class Builder:
    def __init__(self, dna, *, colored_guides=True):
        self.nodes = Nodes(dna)
        self.colored_guides = colored_guides
        self.forms = {}
        self.guides = []

    def form(self, name, size, shape, parent=None, pivot=None):
        spec = dict(id=name, radii=size, anchors={})
        if shape:
            spec.update(surface="loft", profile=shape)
        else:
            spec["surface"] = "ellipsoid"
        if parent:
            spec.update(parent=parent, origin=name+"Root", pivot=pivot)
        self.forms[name] = spec

    def point(self, form, name, key, mirror=False, surface=False):
        ref = self.mirror(key) if mirror else key
        self.forms[form]["anchors"][name] = dict(param=ref, map="surface" if surface else "box")

    def mirror(self, key):
        dest = "Mirror."+key
        raw = self.nodes.value(key)
        def flip(p):
            return [-p[0], *p[1:]]
        self.nodes.values[dest] = [flip(p) for p in raw] if isinstance(raw[0], list) else flip(raw)
        return dest

    def link(self, name, anchors, pen="Guides"):
        self.guides.append(dict(id=name, anchors=anchors, kind="line",
                                pen=pen if self.colored_guides else "Guides"))

    def joint(self, form, name, at, moves, hinge=False):
        self.forms[form].setdefault("joints", []).append(
            dict(id=name, at=at, moves=moves, hinge=hinge))

    def ring(self, form, key):
        pen = "Section" if self.colored_guides and key != "Head.Midline" else "Guides"
        self.guides.append(dict(id=form+"·"+key, form=form, path=key, map="surface",
                                kind="line", pen=pen))

    def head(self, parent=None):
        self.form("Head", "Head.SemiAxes", "Head.Section", parent, "Head.Pivot")
        for name in ("Crown", "CranialCenter", "SkullBase"):
            self.point("Head", name, "Head."+name)
        for name in ("Hairline", "Glabella", "NoseRoot", "NasalBreak", "NoseTip", "Subnasale", "NoseBase", "LipCenter", "LabiomentalFold", "Chin"):
            self.forms["Head"]["anchors"][name] = dict(param="Head."+name, map="frontal")
        # A neutral closed mouth shares its two contact edges. Earlier static
        # model snapshots have no hinge and can be regenerated without one.
        movable = "Head.JawPivot" in self.nodes.values
        if movable:
            self.forms["Head"]["anchors"]["LowerLipCenter"] = dict(param="Head.LipCenter", map="frontal")
        jaw = ["LowerLipCenter", "LabiomentalFold", "Chin"]
        for side in SIDES:
            left = side == "Left"
            ear = side+"Ear"
            self.point("Head", ear+"Root", "Head.EarRoot", left)
            if movable:
                self.point("Head", side+"JawPivot", "Head.JawPivot", left)
            jaw.extend(side+k for k in ("JawAngle", "ChinCorner", "LowerMuzzle"))
            self.form(ear, "Ear.SemiAxes", None, "Head", "Center")
            for name in ("EarTop", "Tragus", "Earlobe", "EarBack"):
                self.point(ear, side+name, "Ear."+name, left)
            for name in ("ForeheadCorner", "BrowStart", "BrowPeak", "BrowTail", "InnerCanthus", "EyeSocket", "OuterCanthus", "UpperMedialRim", "OrbitTop",
                         "UpperLateralRim", "LowerLateralRim", "OrbitBottom", "LowerMedialRim", "NoseRootSide", "NoseBridgeSide", "NoseWing", "NoseWingRoot",
                         "UpperMuzzle", "LowerMuzzle", "MouthCorner", "Cheekbone", "ZygomaticArch", "CheekFold", "Temple", "JawAngle", "ChinCorner"):
                self.point("Head", side+name, "Head."+name, left, surface=True)
        if movable:
            self.joint("Head", "Jaw", ["LeftJawPivot", "RightJawPivot"], jaw, hinge=True)
        self.link("CranialAxis", ["Crown", "CranialCenter", "SkullBase"])
        self.link("EarAxis", ["LeftEarRoot", "RightEarRoot"])
        for key in ("Head.Midline", "Head.EyeRing", "Head.NoseBaseRing"):
            self.ring("Head", key)

    def hand(self, side="", parent=None):
        palm = side+"Palm"
        reverse = side == "Right"
        self.form(palm, "Palm.SemiAxes", "Palm.Section", parent, "Palm.WristAxis")
        self.point(palm, side+"Wrist", "Palm.WristAxis")
        self.point(palm, side+"PalmCenter", "Center")
        for name in ("HollowCenter", "ThenarPeak", "HypothenarPeak", "InnerWrist", "OuterWrist", "ThumbBaseAxis"):
            self.point(palm, side+name, "Palm."+name, reverse)
        if "Palm.ThumbWeb" in self.nodes.values:
            self.point(palm, side+"ThumbWeb", "Palm.ThumbWeb", reverse)
        self.ring(palm, "Palm.PalmArch")
        self.ring(palm, "Palm.WristRing")
        rows = [[] for _ in SEGMENTS]
        for digit in DIGITS:
            name = side+digit
            parts = (SEGMENTS[0], SEGMENTS[-1]) if digit == "Thumb" else SEGMENTS
            source = palm
            anchors = [side+"Wrist"]
            if digit == "Thumb":
                anchors.append(side+"ThumbBaseAxis")
            for index, part in enumerate(parts):
                key = name+part
                anchor = key+"Root"
                self.point(source, anchor, "Palm."+digit+"Root" if index == 0 else "Finger.Joint", reverse)
                self.form(key, digit+"."+part, "Finger.DistalSection" if part == "Distal" else "Finger.Section",
                          source, "Finger.Pivot")
                anchors.append(anchor)
                if digit != "Thumb":
                    rows[index].append(anchor)
                source = key
            self.point(source, name+"Tip", "Finger.Tip")
            self.link(name+"·FingerChain", anchors+[name+"Tip"])
        thenar = [side+"ThumbProximalRoot", side+"ThenarPeak"]
        if side+"ThumbWeb" in self.forms[palm]["anchors"]:
            thenar.append(side+"ThumbWeb")
        self.joint(palm, side+"ThumbMetacarpal", [side+"ThumbBaseAxis"], thenar)
        for index, row in enumerate(rows):
            self.link(side+"Hand·"+SEGMENTS[index]+"Arc", row, "Section")

    def torso(self, full):
        self.form("Pelvis", "Pelvis.SemiAxes", "Pelvis.Section")
        self.point("Pelvis", "RibcageRoot", "Pelvis.Waist")
        self.form("Ribcage", "Ribcage.SemiAxes", "Ribcage.Section", "Pelvis", "Ribcage.Waist")
        self.point("Ribcage", "NeckRoot", "Ribcage.NeckNotch")
        self.form("Neck", "Neck.SemiAxes", "Neck.Section", "Ribcage", "Neck.Root")
        self.point("Neck", "HeadRoot", "Neck.SkullBase")
        for name in ("Pelvis", "Ribcage", "Neck"):
            self.ring(name, "Torso.SectionRing")
        self.point("Ribcage", "Xiphoid", "Ribcage.Xiphoid")
        self.point("Pelvis", "Pubis", "Pelvis.Pubis")
        self.point("Pelvis", "Sacrum", "Pelvis.Sacrum")
        self.link("SpineAxis", ["RibcageRoot", "NeckRoot", "HeadRoot"])
        for side in SIDES:
            mirror = side == "Left"
            for name in ("InnerClavicle", "CostalMargin", "Scapula"):
                self.point("Ribcage", side+name, "Ribcage."+name, mirror)
            self.point("Pelvis", side+"IliacCrest", "Pelvis.IliacCrest", mirror)
            arm, forearm = side+"UpperArm", side+"Forearm"
            self.point("Ribcage", arm+"Root", "Ribcage.Shoulder", mirror)
            self.joint("Ribcage", side+"ShoulderGirdle", [side+"InnerClavicle"], [arm+"Root", side+"Scapula"])
            self.form(arm, "UpperArm.SemiAxes", "UpperArm.Section", "Ribcage", "UpperArm.ShoulderAxis")
            self.point(arm, forearm+"Root", "UpperArm.Elbow")
            self.form(forearm, "Forearm.SemiAxes", "Forearm.Section", arm, "Forearm.ElbowAxis")
            self.point(forearm, side+"PalmRoot", "Forearm.Wrist")
            self.link(side+"ArmAxis", [arm+"Root", forearm+"Root", side+"PalmRoot"])
            for name in (arm, forearm):
                self.ring(name, "Torso.SectionRing")
            if full:
                thigh, calf, foot = side+"Thigh", side+"Calf", side+"Foot"
                self.point("Pelvis", thigh+"Root", "Pelvis.Hip", mirror)
                self.form(thigh, "Thigh.SemiAxes", "Thigh.Section", "Pelvis", "Thigh.HipAxis")
                self.point(thigh, calf+"Root", "Thigh.Knee")
                self.form(calf, "Calf.SemiAxes", "Calf.Section", thigh, "Calf.KneeAxis")
                self.point(calf, foot+"Root", "Calf.Ankle")
                self.form(foot, "Foot.SemiAxes", "Foot.Section", calf, "Foot.AnkleAxis")
                self.point(foot, side+"FootTip", "Foot.Toe")
                self.point(foot, side+"FootHeel", "Foot.Heel")
                for name in ("InnerMetatarsal", "OuterMetatarsal", "Instep", "FootArch"):
                    self.point(foot, side+name, "Foot."+name, not mirror)
                self.link(side+"ArchAxis", [side+"FootHeel", side+"FootTip"])
                self.link(side+"LegAxis", [thigh+"Root", calf+"Root", foot+"Root", side+"FootTip"])
                for name in (thigh, calf, foot):
                    self.ring(name, "Torso.SectionRing")
        self.link("ShoulderAxis", ["LeftUpperArmRoot", "RightUpperArmRoot"])
        if full:
            self.link("HipAxis", ["LeftThighRoot", "RightThighRoot"])

    def landmarks(self, full):
        """Internal bone and muscle attachments, leaving all silhouettes to the brush."""
        if "Ribcage.SternalNotch" not in self.nodes.values:
            return
        self.point("Ribcage", "SternalNotch", "Ribcage.SternalNotch")
        self.point("Ribcage", "Navel", "Ribcage.Navel")
        self.point("Neck", "Suboccipital", "Neck.Suboccipital")
        self.point("Neck", "FrontNeck", "Neck.FrontNeck")
        for side in SIDES:
            flip = side == "Left"
            self.point("Head", side+"Mastoid", "Head.Mastoid", flip)
            for name in ("PectoralEdge", "AnteriorAxillaryFold", "LateralRibs"):
                self.point("Ribcage", side+name, "Ribcage."+name, flip, True)
            self.point("Pelvis", side+"AnteriorIliacSpine", "Pelvis.AnteriorIliacSpine", flip)
            def place(form, parts):
                for name in parts.split():
                    self.point(side+form, side+name, form+"."+name, flip, True)
            place("UpperArm", "Acromion DeltoidInsertion MedialElbow LateralElbow Olecranon")
            place("Forearm", "ElbowCrease RadialSide UlnarSide RadialStyloid UlnarStyloid")
            if full:
                place("Thigh", "LateralHip MedialKnee LateralKnee UpperPatella Patella")
                place("Calf", "TibialTuberosity AnteriorTibia MedialCalf LateralCalf MedialAnkle LateralAnkle AchillesTendon")

    def portrait_neck(self, design):
        """Attach a neck to the head only when no torso has already supplied it."""
        guide_fields(design, {"head_anchors", "form", "chest_offset", "guides"})
        pins = design["head_anchors"]
        form = design["form"]
        guide_fields(form, {"id", "parent", "origin", "pivot", "orientation", "surface",
                            "radii", "profile", "anchors"})
        if (not isinstance(pins, dict) or not isinstance(form["anchors"], dict)
                or (form["id"], form["parent"], form["orientation"]) != ("Neck", "Head", "world")
                or label(form["origin"]) not in pins):
            raise ValueError("Attach the portrait neck to the head pivot in world coordinates")
        existing = {k for part in self.forms.values() for k in part["anchors"]}
        for name, pin in pins.items():
            guide_fields(pin, {"param"}, {"mirror"})
            if name in existing or type(pin.get("mirror", False)) is not bool:
                raise ValueError(f"Duplicate head or neck anchor or invalid mirror flag for {name}")
            self.point("Head", label(name), label(pin["param"]), pin.get("mirror", False))
        for pin in form["anchors"].values():
            guide_fields(pin, {"param"}, {"map"})
        offset = design["chest_offset"]
        guide_fields(offset, {"origin", "target", "from", "to", "radii"})
        anchors = existing | pins.keys() | form["anchors"].keys()
        if label(offset["origin"]) not in form["anchors"] or label(offset["target"]) in anchors:
            raise ValueError("Estimate the off-canvas sternal notch from a neck anchor without replacing another anchor")
        anchors.add(offset["target"])
        self.forms[form["id"]] = form
        if not isinstance(design["guides"], list) or not design["guides"]:
            raise ValueError("Neck construction needs a list of guides")
        names = {s["id"] for s in self.guides}
        sections, muscles = {}, {}
        for spec in design["guides"]:
            link = isinstance(spec, dict) and "anchors" in spec
            guide_fields(spec, {"id", "layer", "pen"} | ({"anchors"} if link else {"form", "path", "map"}),
                         {"via"} if link else ())
            name = label(spec["id"])
            if name in names or spec["layer"] != "Structure" or spec["pen"] not in ("Guides", "Section", "BackLines", "BonePoints"):
                raise ValueError(f"Duplicate neck guide name or invalid layer or pen for {name}")
            names.add(name)
            if "anchors" in spec:
                refs = spec["anchors"]
                if not isinstance(refs, list) or len(refs) < 2 or any(label(k) not in anchors for k in refs):
                    raise ValueError(f"Missing valid anchors for neck guide {name}")
                if "via" in spec:
                    spec = spec.copy()
                    via = spec.pop("via")
                    if (len(refs) != 2 or refs[0] not in pins or refs[1] != offset["target"]
                            or not isinstance(via, list) or not via):
                        raise ValueError(f"Neck muscle {name} must run from a head anchor through a section ring to the sternal notch")
                    mids = {}
                    for ring in via:
                        key = label(name+"·"+label(ring))
                        if key in anchors:
                            raise ValueError(f"Duplicate neck ring intersection {key}")
                        anchors.add(key)
                        mids[key] = ring
                    muscles[name] = dict(start=refs[0], end=refs[1], via=mids)
                    spec["anchors"] = [refs[0], *mids, refs[1]]
            elif spec.get("form") != form["id"] or spec.get("map") != "surface" or not spec.get("path"):
                raise ValueError(f"Ring {name} must reference the neck surface and a DNA node path")
            else:
                sections[name] = label(spec["path"])
            self.guides.append(spec if self.colored_guides else dict(spec, pen="Guides"))
        if any(ring not in sections for m in muscles.values() for ring in m["via"].values()):
            raise ValueError("Neck muscle references a missing section ring")
        return dict(origin=form["origin"], chest_offset=offset, guides=[s["id"] for s in design["guides"]],
                    sections=sections, muscles=muscles)

    def build(self, model, *, portrait_neck=False, head_marks=False):
        if model == "portrait":
            self.head()
        elif model == "hand":
            self.hand()
        elif model in ("half_body", "full_body"):
            self.torso(model == "full_body")
            self.head("Neck")
            self.landmarks(model == "full_body")
            for side in SIDES:
                self.hand(side, side+"Forearm")
        else:
            raise ValueError(f"Unsupported model {model}")
        extra = {}
        if head_marks and model == "portrait":
            extra["outline_metrics"] = True
        if "Head" in self.forms:
            design = head_guides()
            extra["cheek_split"] = design["cheek_split"]
            extra["eyelid_marks"] = design["eyelid_marks"]
            if model == "portrait" and portrait_neck:
                extra["neck"] = self.portrait_neck(design["portrait_neck"])
        return dict(forms=list(self.forms.values()), guides=self.guides, **extra), self.nodes
