"""Teaching constructions in local coordinates. No paths for the finished drawing."""
from itertools import product
import weakref
from math import asin, cos, sin, pi, sqrt, dist

from .._backend import native
from .space import EPS, IDENTITY, add, sub, dot, mix, scale, rotate, scalar, vector, unit, cross, linspace
from .solids import occluded


def triangle_hits(starts, ends, triangles):
    """One result per finite sight ray, against all the triangular faces at once."""
    import numpy as np
    if native is not None:
        return native.triangle_hits(np.asarray(starts, dtype=float), np.asarray(ends, dtype=float),
                                    np.asarray(triangles, dtype=float).reshape(-1, 3, 3))
    a, b, c = np.asarray(triangles).reshape(-1, 3, 3).transpose(1, 0, 2)
    ab, ac = b-a, c-a
    rays = (ends-starts)[:,None,:]
    offset = starts[:,None,:]-a
    p = np.cross(rays, ac)
    det = np.einsum("ijk,jk->ij", p, ab)
    good = np.abs(det) > 1.e-12
    inv = np.divide(1., det, out=np.zeros_like(det), where=good)
    u = np.einsum("ijk,ijk->ij", offset, p)*inv
    q = np.cross(offset, ab)
    v = np.einsum("ijk,ijk->ij", rays, q)*inv
    t = np.einsum("ijk,jk->ij", q, ac)*inv
    # Shared edges occlude. A hit at the target itself is not a nearer face.
    return (good & (u>=-EPS) & (v>=-EPS) & (u+v<=1+EPS) & (t>EPS) & (t<1-1.e-5)).any(axis=1)


EAR_BLOCK = ("Tragus", "EarTop", "EarBack", "Earlobe", "Tragus")
EAR_FRONT = ("Cheekbone", "ZygomaticArch", "Tragus", "JawAngle", "CheekSplit", "Cheekbone")


class ConstructionGuides:
    def __init__(self, projector):
        self.p = weakref.proxy(projector)
        self.cam = projector.camera
        self.forms = projector.tree.forms
        self.raw = projector.tree.anchors
        self.report = projector.report
        self.report.update(boxes={}, planes=[], measurements={})
        self.edges = set()

    def point(self, key):
        return self.raw[key]["world"]

    def line(self, name, layer, points, role=None):
        if self.cam.fisheye:
            points = [mix(a,b,i/16) for a,b in zip(points,points[1:]) for i in range(16)]+[points[-1]]
        self.p.emit(name,layer,points,role)

    def box(self, name, form, center, radii):
        refs = {}
        for signs in product((-1,1), repeat=3):
            local = add(center,tuple(s*r for s,r in zip(signs,radii)))
            refs[signs] = form.frame.world(local)
        self.report["boxes"][name] = {"corners":[dict(world=p,**self.p.locate(p)) for p in refs.values()]}
        for index in range(3):
            for signs, a in refs.items():
                if signs[index] == 1:
                    continue
                other = list(signs)
                other[index] = 1
                b = refs[tuple(other)]
                self.line(name+"·"+"XYZ"[index], "Perspective", [a,b], "Perspective")

    def posterior(self, head, *, measurements_only=False):
        """Section the same loft that supports facial landmarks and the scalp."""
        profile = head.profile
        # Find the rear extent in local coordinates, independent of camera and hairstyle.
        if native is not None:
            ys = linspace(1., profile.base, 161)
            back = [profile._kernel.posterior(y) for y in ys]
            i = back.index(min(back))
        else:
            import numpy as np
            ys = np.linspace(1., profile.base, 161)
            _, z0, _, rz = profile.at(ys).T
            back = z0-profile.rear_depth(ys,rz)
            i = int(np.argmin(back))
        frame = head.frame
        ear = mix(frame.local(self.point("LeftEarRoot")), frame.local(self.point("RightEarRoot")), .5)
        ear_y = ear[1]/head.radii[1]
        upper = (1.+profile.center)*.5
        def at(angle,y):
            return head.world((angle,float(y),0.), "surface")
        def pin(name,angle,y):
            self.raw[name] = dict(form="Head",world=at(angle,y),surface=True)
        pin("RearCrown",180,upper)
        pin("Occiput",180,ys[i])
        pin("OcciputBase",180,profile.base)
        for side,sign in (("Left",-1),("Right",1)):
            pin(side+"CrownSide",sign*135,upper)
            pin(side+"SkullBehindEar",sign*135,ear_y)
        # Rear halves only. These are depth guides, never silhouette paths.
        if not measurements_only:
            for name,y in (("RearCrownArc",upper),("PostauricularArc",ear_y)):
                self.p.emit(name,"Structure",[at(a,y) for a in range(90,271,3)],"Section" if self.p.colored_guides else "Guides")
            self.p.emit("RearMidlineArc","Structure",[at(180,y) for y in ys],"Guides")
        rear_z = float(back[i])*head.radii[2]
        self.report["cranium"]["posterior"] = dict(
            rear_ratio=profile.rear_ratio, ear_to_occiput=ear[2]-rear_z,
            crown_to_occiput=frame.local(self.point("Crown"))[1]-float(ys[i])*head.radii[1],
            anchors=["RearCrown","Occiput","OcciputBase","LeftCrownSide","RightCrownSide","LeftSkullBehindEar","RightSkullBehindEar"],
            guides=["RearMidlineArc","RearCrownArc","PostauricularArc"])
        # Pair each hair landmark with its unraised attachment on this same head.
        pairs = {}
        for name in self.report.get("detail_groups",{}).get("HairVolume",[]):
            hair = self.raw[name]
            if name == "HairTop":
                root = "Crown"
            else:
                lon,y,_ = self.p.nodes.point(hair["param"])
                root = name+"ScalpRoot"
                self.raw[root] = dict(form="Head",world=at(-lon if name.startswith("Left") else lon,y),
                                      surface=True)
            pairs[name] = dict(root=root,distance=dist(self.point(root),self.point(name)))
        self.report["cranium"]["hair"] = pairs

    def cranium(self, *, measurements_only=False):
        head = self.forms["Head"]
        frame = head.frame
        center = frame.local(self.point("CranialCenter"))
        top = frame.local(self.point("Crown"))
        radius = top[1]-center[1]
        nodes = self.p.nodes
        width,depth = vector(nodes.value("Head.CranialWidthDepth"),2)
        cut = nodes.value("Head.SideCut")
        if type(cut) not in (int,float) or not 0 < cut < 1 or min(width,depth,radius)<=EPS:
            raise ValueError("SideCut must be in (0, 1) and all cranial axes must be positive")
        rx,ry,rz = width*radius,radius,depth*radius
        circle_radius = sqrt(1-cut*cut)
        if not measurements_only:
            self.box("HeadBox",head,center,(rx*cut,ry,rz))
        self.report["cranium"] = dict(center=self.point("CranialCenter"),radii=[rx,ry,rz],
                                      cut=cut,side_radii=[ry*circle_radius,rz*circle_radius])
        if "Head.RearDepthRatio" in nodes.values:
            self.posterior(head, measurements_only=measurements_only)
        if measurements_only:
            return
        def place(x,y,z):
            return frame.world(add(center,(rx*x,ry*y,rz*z)))
        turns = [2*pi*i/96 for i in range(97)]
        def arc(label,local,role="Guides"):
            self.p.emit(label,"Structure",[place(*p) for p in local],role)
        angle = asin(cut)
        portrait = self.p.neck is not None
        # The measured midline takes precedence over the ideal sphere.
        arc("MedianCircle",[(0,sin(t),cos(t)) for t in turns],"BackLines" if portrait else "Guides")
        if portrait:
            # The side diameters below close the cut section. Do not draw the
            # removed lobes, or bridge the upper and lower arcs with a chord.
            for sign in (1,-1):
                arc("CoronalRing",[(sin(t),sign*cos(t),0)
                                   for t in linspace(-angle,angle,49)],"BackLines")
        else:
            arc("CoronalRing",[(sin(t),cos(t),0) for t in turns],"BackLines")
        # Show the front and back portions of the brow equator, clipped to the cuts.
        section = "Section" if self.p.colored_guides else "Guides"
        for side,sign in (("Left",-1),("Right",1)):
            c = place(sign*cut,0,0)
            ring = [place(sign*cut,circle_radius*sin(t),circle_radius*cos(t)) for t in turns]
            self.p.emit(side+"SideCutCircle","Structure",ring,section)
            self.line(side+"SideDepth","Structure",[ring[0],ring[48]],"Guides")
            self.line(side+"SideHeight","Structure",[ring[24],ring[72]],"Guides")
            self.report["cranium"][side+"SideCutCenter"] = dict(world=c,**self.p.locate(c))
        for sign in (1,-1):
            label = "BrowEquator" if sign==1 else "BrowRearArc"
            angles = linspace(-angle,angle,65 if portrait else 64)
            arc(label,[(sin(t),0,sign*cos(t)) for t in angles],section)
        for key,data in self.raw.items():
            if "reference" in data:
                self.report["measurements"][key] = dict(
                    from_world=data["reference"],to_world=data["world"], unit=data["unit"],
                    offset=data["relief"],distance=data["unit"]*data["relief"],
                    start=self.p.locate(data["reference"]),end=self.p.locate(data["world"]))

    def check_wedge(self, names=None):
        import numpy as np
        from .aperture import skin_proxy
        head = self.forms["Head"]
        wedges = []
        for side in ("Left","Right"):
            for keys in (("NoseRoot",side+"NoseRootSide",side+"NoseBridgeSide"),("NoseRoot",side+"NoseBridgeSide","NasalBreak"),
                         ("NasalBreak",side+"NoseBridgeSide","NoseTip"),("NoseTip",side+"NoseBridgeSide",side+"NoseWingRoot"),
                         ("NoseTip",side+"NoseWingRoot",side+"NoseWing"),("NoseTip",side+"NoseWing","Subnasale"),
                         ("Subnasale",side+"NoseWing","NoseBase")):
                wedges.append([self.point(k) for k in keys])
            # Return the lateral edges to the underlying loft. With only the
            # front triangles, a grazing ray could slip behind the nose bridge
            # and make a hidden far canthus reappear in profile.
            edge = [self.point(k) for k in ("NoseRoot",side+"NoseRootSide",side+"NoseBridgeSide",
                                             side+"NoseWingRoot",side+"NoseWing","NoseBase")]
            base = skin_proxy(head,np.asarray(edge),keep_relief=False)
            for a,b,c,d in zip(edge,edge[1:],base,base[1:]):
                wedges.extend(((a,b,c),(b,d,c)))
        self.wedges = np.asarray(wedges)
        candidates = [a for k,a in self.report["anchors"].items()
                      if (a["surface"] or (a.get("eye") and not k.endswith("EyeballCenter")))
                      and a["in_frame"] and a["form"]=="Head" and (names is None or k in names)]
        if not candidates:
            return
        for hit, item in zip(self.nose_hits([a["world"] for a in candidates]),candidates):
            if hit:
                item["blocked_by"].append("NoseWedge")

    def structure(self, *, measurements_only=False):
        if "Head" in self.forms:
            self.cranium(measurements_only=measurements_only)
            # Divide the posed mandibular edge in 3D, before camera projection.
            for side in ("Left", "Right"):
                a, c = side+"JawAngle", side+"ChinCorner"
                point = mix(self.point(a), self.point(c), self.p.model["cheek_split"])
                self.raw[side+"CheekSplit"] = dict(
                    form="Head", world=point, surface=True, chord=[a,c], estimated=True, detail="PlaneSample")
        for name in ("Ribcage","Pelvis","Palm"):
            if name in self.forms:
                form = self.forms[name]
                self.box(name+"Box",form,(0.,0.,0.),form.radii)

    def brow_cross(self):
        """Distinguish the measured brow from the ideal ellipsoid's equator."""
        skull = self.report["cranium"]
        frame = self.forms["Head"].frame
        brow = self.point("Glabella")
        forward = rotate(frame.rows,(0,0,skull["radii"][2]))
        ideal = add(skull["center"],forward)
        offset = sub(frame.local(brow),frame.local(ideal))
        skull["brow_cross"] = dict(anchor="Glabella",ideal=dict(world=ideal,**self.p.locate(ideal)),
                                   offset_local=offset)
        # Keep the cross between the inner brows and above the nasal root.
        span = min(dist(self.point("LeftBrowStart"),self.point("RightBrowStart"))/2,
                   abs(frame.local(brow)[1]-frame.local(self.point("NoseRoot"))[1]))
        for name,axis in (("GlabellaHorizontal",IDENTITY[0]),("GlabellaVertical",IDENTITY[1])):
            half = rotate(frame.rows,scale(axis,span))
            tips = [sub(brow,half),brow,add(brow,half)]
            self.p.emit(name,"Structure",self.sample(tips),"BonePoints",through=[brow])

    def nose_hits(self,points):
        import numpy as np
        ends = np.asarray(points)
        return triangle_hits(self.cam.rays(ends), ends, self.wedges)

    def ears(self):
        """Keep the actual attachment and the ideal section center distinct."""
        head = self.forms["Head"]
        pins = self.report["anchors"]
        skull = self.report["cranium"]
        result = self.report["face"]["ears"] = {}
        ry,rz = skull["side_radii"]
        for side in ("Left", "Right"):
            name = side+"EarRoot"
            root = pins[name]
            center = skull[side+"SideCutCenter"]["world"]
            local = head.frame.local(root["world"])
            delta = sub(local,head.frame.local(center))
            offsets = {side+k:sub(head.frame.local(self.point(side+k)),local)
                       for k in ("EarTop","Tragus","Earlobe","EarBack","JawPivot","Mastoid") if side+k in pins}
            result[side] = dict(root=name, cut_center=side+"SideCutCenter", offset_local=delta,
                                cut_yz=(delta[1]/ry,delta[2]/rz), from_root=offsets,
                                axis=unit(sub(self.point(side+"EarTop"),self.point(side+"Earlobe"))),
                                block=[side+k for k in EAR_BLOCK],
                                preauricular=[side+k for k in EAR_FRONT])

    def measure_ear_roots(self):
        import numpy as np
        head = self.forms["Head"]
        for side,sign in (("Left",-1),("Right",1)):
            root = self.report["anchors"][side+"EarRoot"]
            local = head.frame.local(root["world"])
            # Test the lateral attachment from the skin. Internal joint exemptions
            # otherwise let the far root remain visible through the entire skull.
            x,y,z = (x/r for x,r in zip(local,head.radii))
            cx,cz,rx,rz0 = head.profile.at(np.clip(y,-1.,1.))
            depth = head.profile.rear_depth(y,rz0) if z<cz else rz0
            limit = rx*sqrt(max(0., 1.-((z-cz)/max(EPS,depth))**2))
            edge = cx+sign*max(sign*(x-cx),limit)
            contact = np.asarray([head.world((edge,y,z))])
            test = self.p.jaw.occluded if self.p.jaw else occluded
            if test(head,self.cam.rays(contact),contact)[0] and "Head" not in root["blocked_by"]:
                root["blocked_by"].append("Head")

    def nostrils(self):
        """Approximate each opening from the alar and columellar directions."""
        import numpy as np
        if "Columella" not in self.raw:
            return
        result = self.report["face"]["nostrils"] = {}
        pins = self.report["anchors"]
        up = rotate(self.forms["Head"].frame.rows,(0,1,0))
        base, column, foot = map(self.point, ("NoseBase","Columella","Subnasale"))
        for side in ("Left", "Right"):
            pin = pins[side+"Nostril"]
            center = pin["world"]
            ala,root = self.point(side+"NoseWing"),self.point(side+"NoseWingRoot")
            # A normal from tip to wing alone describes the outer wedge, not
            # the opening below it. Average the two sides of the basal plane.
            across = unit(sub(ala,foot))
            along = add(unit(sub(ala,root)),unit(sub(column,base)))
            normal = unit(cross(across,along))
            if dot(normal,up)>0:
                normal = scale(normal,-1.)
            toward = unit(sub(self.cam.eye,center)) if self.cam.perspective else scale(self.cam.axes[2],-1.)
            cosine = dot(normal,toward)
            # Dimensionless exposure estimate, not a claim about a measured nostril radius.
            u = min(dist(foot,center),dist(ala,center))*.5
            v = min(dist(base,column),dist(root,ala))*.25
            r = np.sqrt((np.arange(6)+.5)/6.)[:,None]
            angle = np.arange(20)*pi/10.
            patch = (center+(r*np.cos(angle)).reshape(-1,1)*u*across
                     +(r*np.sin(angle)).reshape(-1,1)*v*cross(normal,across))
            xy, valid = self.cam.project_many(patch)
            valid &= ((xy[:,0]>=0)&(xy[:,0]<self.p.w)&(xy[:,1]>=0)&(xy[:,1]<self.p.h))
            valid &= ~self.nose_hits(patch)
            starts = self.cam.rays(patch)
            for name,form in self.forms.items():
                test = self.p.jaw.occluded if name=="Head" and self.p.jaw else occluded
                valid &= ~test(form,starts,patch)
            clear = float(valid.mean())
            result[side] = dict(anchor=side+"Nostril", normal=normal, facing=cosine,
                                pin_clear=pin["in_frame"] and not pin["blocked_by"],
                                clear_fraction=clear, exposure=max(0.,cosine)*clear,
                                estimated=True)
            if cosine<=EPS:
                pin["blocked_by"].append("NoseBaseBack")
            elif not clear and not pin["blocked_by"]:
                pin["blocked_by"].append("NoseBaseOcclusion")

    @staticmethod
    def sample(points, steps=24):
        """Include every vertex once and sample the interior of each straight 3D edge."""
        if native is not None:
            return native.sample(points, steps)
        import numpy as np
        a = np.asarray(points)
        inner = np.linspace(a[:-1],a[1:],steps,axis=1,endpoint=False)
        return np.vstack((inner.reshape(-1,3),a[-1]))

    def links(self,name,ids,role,layer="Structure"):
        vertices = [self.point(k) for k in ids]
        self.p.emit(name,layer,self.sample(vertices),role,through=vertices)

    def join(self,name,ids,role="Planes"):
        """Share actual edges once, including edges behind the subject."""
        self.report["planes"].append(dict(name=name,vertices=ids))
        group = []
        for u,v in zip(ids,ids[1:]):
            edge = tuple(sorted((u,v)))
            if edge in self.edges:
                if group:
                    self.links(name,group,role,"Planes")
                group = []
                continue
            self.edges.add(edge)
            if not group:
                group = [u]
            group.append(v)
        if group:
            self.links(name,group,role,"Planes")

    def face(self):
        self.join("CentralForehead",["Hairline","Glabella","NoseRoot"])
        for side in ("Left","Right"):
            def part(label,ids,pen="Planes"):
                self.join(side+label,[side+t[1:] if t.startswith("*") else t for t in ids.split()],pen)
            part("ForeheadPlane","Hairline *ForeheadCorner *BrowPeak *BrowStart Glabella")
            part("TemplePlane","*ForeheadCorner *Temple *BrowTail *BrowPeak")
            part("Orbit","*UpperMedialRim *OrbitTop *UpperLateralRim *LowerLateralRim *OrbitBottom *LowerMedialRim *UpperMedialRim","BonePoints")
            if self.p.eyes:
                self.p.eyes.apertures[side].frame_guides()
            part("BrowArch","*BrowStart *UpperMedialRim NoseRoot *NoseRootSide *LowerMedialRim")
            part("LateralOrbit","*BrowTail *UpperLateralRim *Cheekbone *ZygomaticArch *Temple")
            part("InfraorbitalPlane","*OrbitBottom *Cheekbone *CheekFold *NoseWingRoot *LowerMedialRim")
        self.join("NasalBridgePlane",["NoseRoot","NasalBreak","NoseTip","Subnasale","NoseBase"],"BonePoints")
        for side in ("Left","Right"):
            def part(label,ids,pen="Planes"):
                self.join(side+label,[side+t[1:] if t.startswith("*") else t for t in ids.split()],pen)
            part("NoseWedgeSide","*NoseRootSide *NoseBridgeSide *NoseWingRoot *NoseWing NoseTip","BonePoints")
            part("NasalBasePlane","*NoseWing NoseBase *NoseWingRoot")
            part("Muzzle","NoseBase *UpperMuzzle *MouthCorner *LowerMuzzle LabiomentalFold","BonePoints")
            if "LowerLipCenter" in self.raw and self.point("LipCenter") != self.point("LowerLipCenter"):
                part("DentalArch","*UpperMuzzle LipCenter LowerLipCenter *LowerMuzzle")
                part("MouthSeam","LipCenter *MouthCorner LowerLipCenter")
            else:
                part("DentalArch","*UpperMuzzle LipCenter *LowerMuzzle")
            part("LateralCheek","*Cheekbone *CheekFold *ChinCorner *CheekSplit *Cheekbone")
            part("CheekToMouth","*CheekFold *MouthCorner")
            part("ChinPlane","*ChinCorner Chin LabiomentalFold *ChinCorner")
            self.join(side+"PreauricularPlane",[side+k for k in EAR_FRONT],"Planes")
            # The ear block is a placement wedge, with no internal ear detail.
            self.join(side+"EarBlock",[side+k for k in EAR_BLOCK],"BonePoints")

    def hand(self,side):
        def face(name,ids):
            self.join(side+name,[side+t for t in ids.split()],"BonePoints")
        face("ThenarWedge","InnerWrist ThumbProximalRoot ThenarPeak HollowCenter InnerWrist")
        face("HypothenarPlane","OuterWrist HypothenarPeak LittleFingerProximalRoot HollowCenter OuterWrist")
        face("PalmArchEdge","ThenarPeak IndexFingerProximalRoot MiddleFingerProximalRoot RingFingerProximalRoot LittleFingerProximalRoot")
        face("PalmHollow","MiddleFingerProximalRoot HollowCenter HypothenarPeak")
        if side+"ThumbWeb" in self.raw:
            face("WebSpace","ThumbProximalRoot ThumbWeb IndexFingerProximalRoot")
        if side:
            return
        for name,form in self.forms.items():
            if not name.endswith(("Proximal","Middle","Distal")):
                continue
            # A section and a short depth return locate the joint, leaving the
            # digital pad, nail and all outer contours for the artist.
            nodes = self.p.nodes
            key = "Finger.DistalJointHeight" if name.endswith("Distal") else "Finger.JointHeight"
            if key in nodes.values:
                height = scalar(nodes.value(key))
                if not -1 < height < 1:
                    raise ValueError(f"{key} must lie between the end faces")
                # Each corner samples this phalanx's actual profile, including its
                # centre offset. The dorsal direction starts on the same section.
                section = [form.world((u, height, 0), "surface") for u in (-90, 0, 90, 180)]
                section.append(section[0])
            else:
                # Preserve the exact geometry of older saved guide plans.
                section = [form.world((u,0,t)) for u,t in [(-1,0),(0,1),(1,0),(0,-1),(-1,0)]]
            self.p.emit(name+"·JointPlane","Planes",self.sample(section),
                        "Section" if self.p.colored_guides else "Planes",through=section)
            dorsal = self.sample([section[3],form.world(nodes.point("Finger.DorsalDirection"))])
            self.p.emit(name+"·FingerDorsalDirection","Planes",dorsal,"BonePoints")

    def body(self):
        detailed = "SternalNotch" in self.raw
        if detailed:
            self.join("TrunkMidline",["FrontNeck","SternalNotch","Xiphoid","Navel","Pubis"],
                      "Guides" if self.p.colored_guides else "BonePoints")
        else:
            self.join("SternalLine",["NeckRoot","Xiphoid","RibcageRoot","Pubis"])
        for side in ("Left","Right"):
            def joint(label,ids,role="Planes"):
                self.join(side+label,[side+t[1:] if t.startswith("*") else t for t in ids.split()],role)
            if detailed:
                joint("NeckMuscle","*Mastoid SternalNotch *InnerClavicle *Mastoid")
                joint("ShoulderBack","Suboccipital *UpperArmRoot *Scapula Suboccipital","BackLines")
                joint("Clavicle","*InnerClavicle *UpperArmRoot *Acromion","BonePoints")
                joint("ChestPlane","*InnerClavicle *AnteriorAxillaryFold *PectoralEdge Xiphoid")
                joint("CostalArch","Xiphoid *CostalMargin *LateralRibs *AnteriorAxillaryFold")
                joint("WaistSide","*LateralRibs *IliacCrest *AnteriorIliacSpine Pubis")
                joint("PelvisSide","*AnteriorIliacSpine Navel *IliacCrest Sacrum","BackLines")
                joint("ShoulderCap","*Acromion *DeltoidInsertion *AnteriorAxillaryFold")
                joint("ElbowPlane","*MedialElbow *ElbowCrease *LateralElbow *Olecranon *MedialElbow","BonePoints")
                joint("ForearmPlane","*LateralElbow *RadialSide *ElbowCrease *UlnarSide *MedialElbow")
                joint("WristPlane","*RadialStyloid *PalmRoot *UlnarStyloid","BonePoints")
            else:
                joint("ShoulderGirdle","NeckRoot *InnerClavicle *UpperArmRoot *Scapula NeckRoot")
                joint("CostalArch","*UpperArmRoot Xiphoid *CostalMargin RibcageRoot")
                joint("PelvicPlane","RibcageRoot *IliacCrest Pubis Sacrum *IliacCrest")
            if side+"Foot" in self.forms:
                if detailed:
                    joint("Trochanter","*IliacCrest *LateralHip *AnteriorIliacSpine")
                    joint("KneePlane","*LateralKnee *UpperPatella *MedialKnee *Patella *LateralKnee","BonePoints")
                    joint("BelowKnee","*MedialKnee *TibialTuberosity *LateralKnee")
                    joint("TibialRidge","*Patella *TibialTuberosity *AnteriorTibia *MedialAnkle")
                    joint("CalfBack","*MedialCalf *AchillesTendon *LateralCalf","BackLines")
                    joint("AnkleMortise","*MedialAnkle *Instep *LateralAnkle *FootHeel *MedialAnkle","BonePoints")
                joint("FootWedge","*FootHeel *Instep *FootTip *InnerMetatarsal *FootArch *FootHeel *OuterMetatarsal *FootTip")
                joint("Sole","*InnerMetatarsal *OuterMetatarsal *Instep *InnerMetatarsal")
            for key in ("UpperArm","Forearm","Thigh","Calf"):
                if side+key in self.forms:
                    form = self.forms[side+key]
                    samples = self.sample(self.p.nodes.value("Limbs.FrontRidge"))
                    world = None
                    if native is not None and form.surface == "loft":
                        world = form.profile._kernel.front_ridge(samples, form.radii, form.frame)
                    if world is None:
                        import numpy as np
                        world = [form.world(p,"surface") for p in np.asarray(samples)]
                    self.p.emit(side+key+"·FrontEdge","Planes",world,"Planes")

    def planes(self):
        if "Pelvis" in self.forms:
            self.body()
        if "Head" in self.forms:
            self.face()
        for side in ("","Left","Right"):
            if side+"Palm" in self.forms:
                self.hand(side)
