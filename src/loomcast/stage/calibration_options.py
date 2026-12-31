"""Shared calibration choices for the desktop canvas and editor."""

MOUTH_CORNERS = ("LeftMouthCorner", "RightMouthCorner")

COMMON_LANDMARKS = [
    "Glabella", "NoseTip", "NoseBase", "NoseRoot", "Chin", *MOUTH_CORNERS, "LipCenter", "LowerLipCenter",
    "LeftInnerCanthus", "RightInnerCanthus", "LeftOuterCanthus", "RightOuterCanthus",
    "LeftIrisCenter", "RightIrisCenter",
    "LeftIrisLeft", "LeftIrisRight", "LeftIrisTop", "LeftIrisBottom",
    "RightIrisLeft", "RightIrisRight", "RightIrisTop", "RightIrisBottom",
    "LeftUpperLidPeak", "RightUpperLidPeak", "LeftLowerLidLow", "RightLowerLidLow",
    "LeftClosedPoint", "RightClosedPoint",
    "LeftJawAngle", "RightJawAngle", "LeftEarRoot", "RightEarRoot",
    "HairTop", "FrontNeck", "Suboccipital", "NeckRoot",
]

POINT_GROUPS = ("observed", "register", "check")


def resolve_legacy_corners(views, ask) -> bool:
    """Only edit staged imports. Esc/Cancel discards the whole staged import."""
    for index, view in enumerate(views, 1):
        for group in POINT_GROUPS:
            pins = view[group]
            if "MouthCorner" not in pins:
                continue
            old = pins["MouthCorner"]
            title = f"View {index} · {group} · MouthCorner {old}"
            side = ask(title, "Left and right refer to the neutral front view on paper. They stay fixed as the head turns. Check mirrored images.", MOUTH_CORNERS)
            if side not in MOUTH_CORNERS:
                return False
            existing = next((g for g in POINT_GROUPS if side in view[g]), None)
            if existing:
                options = ("Keep imported corner", f"Keep existing {side}")
                choice = ask(title, f"{side} already has a point. Choose the record to keep.\n"
                             f"Imported corner · {group} {old}\nExisting {side} · {existing} {view[existing][side]}", options)
                if choice not in options:
                    return False
                if choice == options[1]:
                    del pins["MouthCorner"]
                    continue
                del view[existing][side]
            # Rename in place in the sequence. Do not pass through click rounding.
            view[group] = {side if k == "MouthCorner" else k: xy for k, xy in pins.items()}
    return True


ADJUST_PRESETS: dict[str, dict[str, float]] = {
    "Check only": {},
    "Jaw angle (Head.JawAngle)": {"Head.JawAngle[0]": 8.0, "Head.JawAngle[1]": 0.04, "Head.JawAngle[2]": 0.02},
    "Outer canthus (Head.OuterCanthus)": {"Head.OuterCanthus[0]": 4.0, "Head.OuterCanthus[1]": 0.025},
    "Inner canthus (Head.InnerCanthus)": {"Head.InnerCanthus[0]": 3.0, "Head.InnerCanthus[1]": 0.02},
    "Outer canthus depth (Eye.OuterCanthusDepthRatio)": {"Eye.OuterCanthusDepthRatio": 0.25},
    "Nose tip and glabella (Head.NoseTip / Head.Glabella)": {"Head.NoseTip[2]": 0.08, "Head.Glabella[1]": 0.04},
    "Eye size and depth": {"Eye.RadiusRatio": 0.1, "Eye.RecessionRatio": 0.08},
    "Iris solid angle": {"Eye.IrisSolidAngle": 0.12},
    "Upper and lower lid angles": {"Eye.UpperLidPlaneAngle": 6.0, "Eye.LowerLidPlaneAngle": 5.0},
    "Eye socket (Head.EyeSocket)": {"Head.EyeSocket[0]": 2.0, "Head.EyeSocket[1]": 0.02},
    "Closed lid angle (Eye.ClosedPlaneAngle)": {"Eye.ClosedPlaneAngle": 5.0},
    "Upper and lower lid follow ratios": {"Eye.UpperLidFollowRatio": 0.25, "Eye.LowerLidFollowRatio": 0.25},
    "Lid crease (Eye.LidCrease)": {"Eye.LidCrease[0]": 0.08, "Eye.LidCrease[1]": 0.04},
    "Head height (Head.SemiAxes[1] with crown)": {"Head.SemiAxes[1]": 0.06},
    "Neck width and depth (Neck.SemiAxes[0/2] with sections)": {"Neck.SemiAxes[0]": 0.035, "Neck.SemiAxes[2]": 0.035},
    "Hair height (Hair.CrownVolume[1], separate pass)": {"Hair.CrownVolume[1]": 0.05},
}
