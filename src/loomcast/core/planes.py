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


EAR_BLOCK = ("耳屏", "耳上缘", "耳后缘", "耳垂", "耳屏")
EAR_FRONT = ("颧点", "颧弓", "耳屏", "下颌角", "颊面分界落点", "颧点")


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
                self.line(name+"·"+"XYZ"[index], "透视", [a,b], "透视")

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
        ear = mix(frame.local(self.point("左耳根")), frame.local(self.point("右耳根")), .5)
        ear_y = ear[1]/head.radii[1]
        upper = (1.+profile.center)*.5
        def at(angle,y):
            return head.world((angle,float(y),0.), "surface")
        def pin(name,angle,y):
            self.raw[name] = dict(form="头",world=at(angle,y),surface=True)
            self.p.marks.append(name)
        pin("顶后点",180,upper)
        pin("枕后点",180,ys[i])
        pin("枕底点",180,profile.base)
        for side,sign in (("左",-1),("右",1)):
            pin(side+"顶侧点",sign*135,upper)
            pin(side+"耳后颅面",sign*135,ear_y)
        # Rear halves only. These are depth guides, never silhouette paths.
        if not measurements_only:
            for name,y in (("顶后横弧",upper),("耳后横弧",ear_y)):
                self.p.emit(name,"结构",[at(a,y) for a in range(90,271,3)],"截面" if self.p.colored_guides else "辅助")
            self.p.emit("后颅正中弧","结构",[at(180,y) for y in ys],"辅助")
        rear_z = float(back[i])*head.radii[2]
        self.report["cranium"]["posterior"] = dict(
            rear_ratio=profile.rear_ratio, ear_to_occiput=ear[2]-rear_z,
            crown_to_occiput=frame.local(self.point("颅顶"))[1]-float(ys[i])*head.radii[1],
            anchors=["顶后点","枕后点","枕底点","左顶侧点","右顶侧点","左耳后颅面","右耳后颅面"],
            guides=["后颅正中弧","顶后横弧","耳后横弧"])
        # Pair each hair landmark with its unraised attachment on this same head.
        pairs = {}
        for name in self.report.get("detail_groups",{}).get("发量",[]):
            hair = self.raw[name]
            if name == "发顶":
                root = "颅顶"
            else:
                lon,y,_ = self.p.nodes.point(hair["param"])
                root = name+"基点"
                self.raw[root] = dict(form="头",world=at(-lon if name.startswith("左") else lon,y),
                                      surface=True)
            pairs[name] = dict(root=root,distance=dist(self.point(root),self.point(name)))
        self.report["cranium"]["hair"] = pairs

    def cranium(self, *, measurements_only=False):
        head = self.forms["头"]
        frame = head.frame
        center = frame.local(self.point("颅心"))
        top = frame.local(self.point("颅顶"))
        radius = top[1]-center[1]
        nodes = self.p.nodes
        width,depth = vector(nodes.value("头.颅球宽深"),2)
        cut = nodes.value("头.侧削位置")
        if type(cut) not in (int,float) or not 0 < cut < 1 or min(width,depth,radius)<=EPS:
            raise ValueError("削面离心比例应在开区间 (0,1) 内，颅球各轴均为正")
        rx,ry,rz = width*radius,radius,depth*radius
        circle_radius = sqrt(1-cut*cut)
        if not measurements_only:
            self.box("头盒",head,center,(rx*cut,ry,rz))
        self.report["cranium"] = dict(center=self.point("颅心"),radii=[rx,ry,rz],
                                      cut=cut,side_radii=[ry*circle_radius,rz*circle_radius])
        if "头.后颅深度比" in nodes.values:
            self.posterior(head, measurements_only=measurements_only)
        if measurements_only:
            return
        def place(x,y,z):
            return frame.world(add(center,(rx*x,ry*y,rz*z)))
        turns = [2*pi*i/96 for i in range(97)]
        def arc(label,local,role="辅助"):
            self.p.emit(label,"结构",[place(*p) for p in local],role)
        angle = asin(cut)
        portrait = self.p.neck is not None
        # The measured midline takes precedence over the ideal sphere.
        arc("正中大圆",[(0,sin(t),cos(t)) for t in turns],"背线" if portrait else "辅助")
        if portrait:
            # The side diameters below close the cut section. Do not draw the
            # removed lobes, or bridge the upper and lower arcs with a chord.
            for sign in (1,-1):
                arc("额顶冠状截圈",[(sin(t),sign*cos(t),0)
                                   for t in linspace(-angle,angle,49)],"背线")
        else:
            arc("额顶冠状截圈",[(sin(t),cos(t),0) for t in turns],"背线")
        # Show the front and back portions of the brow equator, clipped to the cuts.
        section = "截面" if self.p.colored_guides else "辅助"
        for side,sign in (("左",-1),("右",1)):
            c = place(sign*cut,0,0)
            ring = [place(sign*cut,circle_radius*sin(t),circle_radius*cos(t)) for t in turns]
            self.p.emit(side+"侧削圆","结构",ring,section)
            self.line(side+"侧面前后径","结构",[ring[0],ring[48]],"辅助")
            self.line(side+"侧面垂直径","结构",[ring[24],ring[72]],"辅助")
            self.report["cranium"][side+"侧削心"] = dict(world=c,**self.p.locate(c))
        for sign in (1,-1):
            label = "眉线赤道" if sign==1 else "眉线背弧"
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
        head = self.forms["头"]
        wedges = []
        for side in ("左","右"):
            for keys in (("鼻根",side+"鼻根侧",side+"鼻梁侧"),("鼻根",side+"鼻梁侧","鼻梁折"),
                         ("鼻梁折",side+"鼻梁侧","鼻尖"),("鼻尖",side+"鼻梁侧",side+"鼻翼根"),
                         ("鼻尖",side+"鼻翼根",side+"鼻翼"),("鼻尖",side+"鼻翼","鼻下点"),
                         ("鼻下点",side+"鼻翼","鼻底")):
                wedges.append([self.point(k) for k in keys])
            # Return the lateral edges to the underlying loft. With only the
            # front triangles, a grazing ray could slip behind the nose bridge
            # and make a hidden far canthus reappear in profile.
            edge = [self.point(k) for k in ("鼻根",side+"鼻根侧",side+"鼻梁侧",
                                             side+"鼻翼根",side+"鼻翼","鼻底")]
            base = skin_proxy(head,np.asarray(edge),keep_relief=False)
            for a,b,c,d in zip(edge,edge[1:],base,base[1:]):
                wedges.extend(((a,b,c),(b,d,c)))
        self.wedges = np.asarray(wedges)
        candidates = [a for k,a in self.report["anchors"].items()
                      if (a["surface"] or (a.get("eye") and not k.endswith("眼球心")))
                      and a["in_frame"] and a["form"]=="头" and (names is None or k in names)]
        if not candidates:
            return
        for hit, item in zip(self.nose_hits([a["world"] for a in candidates]),candidates):
            if hit:
                item["blocked_by"].append("鼻楔")

    def structure(self, *, measurements_only=False):
        if "头" in self.forms:
            self.cranium(measurements_only=measurements_only)
            # Divide the posed mandibular edge in 3D, before camera projection.
            for side in ("左", "右"):
                a, c = side+"下颌角", side+"颏角"
                point = mix(self.point(a), self.point(c), self.p.model["cheek_split"])
                self.raw[side+"颊面分界落点"] = dict(
                    form="头", world=point, surface=True, chord=[a,c], estimated=True, detail="切面取样")
        for name in ("胸廓","骨盆","掌"):
            if name in self.forms:
                form = self.forms[name]
                self.box(name+"盒",form,(0.,0.,0.),form.radii)

    def brow_cross(self):
        """Distinguish the measured brow from the ideal ellipsoid's equator."""
        skull = self.report["cranium"]
        frame = self.forms["头"].frame
        brow = self.point("眉心")
        forward = rotate(frame.rows,(0,0,skull["radii"][2]))
        ideal = add(skull["center"],forward)
        offset = sub(frame.local(brow),frame.local(ideal))
        skull["brow_cross"] = dict(anchor="眉心",ideal=dict(world=ideal,**self.p.locate(ideal)),
                                   offset_local=offset)
        # Keep the cross between the inner brows and above the nasal root.
        span = min(dist(self.point("左眉头"),self.point("右眉头"))/2,
                   abs(frame.local(brow)[1]-frame.local(self.point("鼻根"))[1]))
        for name,axis in (("眉心横轴",IDENTITY[0]),("眉心纵轴",IDENTITY[1])):
            half = rotate(frame.rows,scale(axis,span))
            tips = [sub(brow,half),brow,add(brow,half)]
            self.p.emit(name,"结构",self.sample(tips),"骨点",through=[brow])

    def nose_hits(self,points):
        import numpy as np
        ends = np.asarray(points)
        return triangle_hits(self.cam.rays(ends), ends, self.wedges)

    def ears(self):
        """Keep the actual attachment and the ideal section center distinct."""
        head = self.forms["头"]
        pins = self.report["anchors"]
        skull = self.report["cranium"]
        result = self.report["face"]["ears"] = {}
        ry,rz = skull["side_radii"]
        for side in "左右":
            name = side+"耳根"
            root = pins[name]
            center = skull[side+"侧削心"]["world"]
            local = head.frame.local(root["world"])
            delta = sub(local,head.frame.local(center))
            offsets = {side+k:sub(head.frame.local(self.point(side+k)),local)
                       for k in ("耳上缘","耳屏","耳垂","耳后缘","颌枢","乳突") if side+k in pins}
            self.p.marks.append(name)
            result[side] = dict(root=name, cut_center=side+"侧削心", offset_local=delta,
                                cut_yz=(delta[1]/ry,delta[2]/rz), from_root=offsets,
                                axis=unit(sub(self.point(side+"耳上缘"),self.point(side+"耳垂"))),
                                block=[side+k for k in EAR_BLOCK],
                                preauricular=[side+k for k in EAR_FRONT])

    def measure_ear_roots(self):
        import numpy as np
        head = self.forms["头"]
        for side,sign in (("左",-1),("右",1)):
            root = self.report["anchors"][side+"耳根"]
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
            if test(head,self.cam.rays(contact),contact)[0] and "头" not in root["blocked_by"]:
                root["blocked_by"].append("头")

    def nostrils(self):
        """Approximate each opening from the alar and columellar directions."""
        import numpy as np
        if "鼻小柱" not in self.raw:
            return
        result = self.report["face"]["nostrils"] = {}
        pins = self.report["anchors"]
        up = rotate(self.forms["头"].frame.rows,(0,1,0))
        base, column, foot = map(self.point, ("鼻底","鼻小柱","鼻下点"))
        for side in "左右":
            pin = pins[side+"鼻孔"]
            center = pin["world"]
            ala,root = self.point(side+"鼻翼"),self.point(side+"鼻翼根")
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
                test = self.p.jaw.occluded if name=="头" and self.p.jaw else occluded
                valid &= ~test(form,starts,patch)
            clear = float(valid.mean())
            result[side] = dict(anchor=side+"鼻孔", normal=normal, facing=cosine,
                                pin_clear=pin["in_frame"] and not pin["blocked_by"],
                                clear_fraction=clear, exposure=max(0.,cosine)*clear,
                                estimated=True)
            if cosine<=EPS:
                pin["blocked_by"].append("鼻底背面")
            elif not clear and not pin["blocked_by"]:
                pin["blocked_by"].append("鼻底遮挡")

    @staticmethod
    def sample(points, steps=24):
        """Include every vertex once and sample the interior of each straight 3D edge."""
        if native is not None:
            return native.sample(points, steps)
        import numpy as np
        a = np.asarray(points)
        inner = np.linspace(a[:-1],a[1:],steps,axis=1,endpoint=False)
        return np.vstack((inner.reshape(-1,3),a[-1]))

    def links(self,name,ids,role,layer="结构"):
        vertices = [self.point(k) for k in ids]
        self.p.emit(name,layer,self.sample(vertices),role,through=vertices)

    def join(self,name,ids,role="切面"):
        """Share actual edges once, including edges behind the subject."""
        self.report["planes"].append(dict(name=name,vertices=ids))
        group = []
        for u,v in zip(ids,ids[1:]):
            edge = tuple(sorted((u,v)))
            if edge in self.edges:
                if group:
                    self.links(name,group,role,"切面")
                group = []
                continue
            self.edges.add(edge)
            if not group:
                group = [u]
            group.append(v)
        if group:
            self.links(name,group,role,"切面")

    def face(self):
        self.join("额中面",["发际","眉心","鼻根"])
        for side in ("左","右"):
            def part(label,ids,pen="切面"):
                self.join(side+label,[side+t[1:] if t.startswith("*") else t for t in ids.split()],pen)
            part("额面","发际 *额角 *眉峰 *眉头 眉心")
            part("颞面","*额角 *颞点 *眉尾 *眉峰")
            part("眼眶","*眶内上 *眶顶 *眶外上 *眶外下 *眶底 *眶内下 *眶内上","骨点")
            if self.p.eyes:
                self.p.eyes.apertures[side].frame_guides()
            part("眉弓","*眉头 *眶内上 鼻根 *鼻根侧 *眶内下")
            part("眶外壁","*眉尾 *眶外上 *颧点 *颧弓 *颞点")
            part("眶底颧面","*眶底 *颧点 *颊折 *鼻翼根 *眶内下")
        self.join("鼻梁折面",["鼻根","鼻梁折","鼻尖","鼻下点","鼻底"],"骨点")
        for side in ("左","右"):
            def part(label,ids,pen="切面"):
                self.join(side+label,[side+t[1:] if t.startswith("*") else t for t in ids.split()],pen)
            part("鼻楔侧面","*鼻根侧 *鼻梁侧 *鼻翼根 *鼻翼 鼻尖","骨点")
            part("鼻底面","*鼻翼 鼻底 *鼻翼根")
            part("口轮块","鼻底 *口轮上 *嘴角 *口轮下 唇下沟","骨点")
            if "下唇心" in self.raw and self.point("唇心") != self.point("下唇心"):
                part("牙弓转折","*口轮上 唇心 下唇心 *口轮下")
                part("口裂定位","唇心 *嘴角 下唇心")
            else:
                part("牙弓转折","*口轮上 唇心 *口轮下")
            part("颊侧","*颧点 *颊折 *颏角 *颊面分界落点 *颧点")
            part("颊折至嘴角","*颊折 *嘴角")
            part("颏面","*颏角 颏点 唇下沟 *颏角")
            self.join(side+"耳前分面",[side+k for k in EAR_FRONT],"切面")
            # The ear block is a placement wedge, with no internal ear detail.
            self.join(side+"耳块",[side+k for k in EAR_BLOCK],"骨点")

    def hand(self,side):
        def face(name,ids):
            self.join(side+name,[side+t for t in ids.split()],"骨点")
        face("鱼际楔","腕内 拇指近节根 鱼际峰 凹心 腕内")
        face("小鱼际面","腕外 小鱼际峰 小指近节根 凹心 腕外")
        face("掌弓前缘","鱼际峰 食指近节根 中指近节根 无名指近节根 小指近节根")
        face("掌凹","中指近节根 凹心 小鱼际峰")
        if side+"虎口" in self.raw:
            face("虎口负形","拇指近节根 虎口 食指近节根")
        if side:
            return
        for name,form in self.forms.items():
            if not name.endswith(("近节","中节","末节")):
                continue
            # A section and a short depth return locate the joint, leaving the
            # digital pad, nail and all outer contours for the artist.
            nodes = self.p.nodes
            key = "指.末节面高度" if name.endswith("末节") else "指.节面高度"
            if key in nodes.values:
                height = scalar(nodes.value(key))
                if not -1 < height < 1:
                    raise ValueError(f"{key} 应位于两个端面之间")
                # Each corner samples this phalanx's actual profile, including its
                # centre offset. The dorsal direction starts on the same section.
                section = [form.world((u, height, 0), "surface") for u in (-90, 0, 90, 180)]
                section.append(section[0])
            else:
                # Preserve the exact geometry of older saved guide plans.
                section = [form.world((u,0,t)) for u,t in [(-1,0),(0,1),(1,0),(0,-1),(-1,0)]]
            self.p.emit(name+"·节面","切面",self.sample(section),
                        "截面" if self.p.colored_guides else "切面",through=section)
            dorsal = self.sample([section[3],form.world(nodes.point("指.背向"))])
            self.p.emit(name+"·指背向","切面",dorsal,"骨点")

    def body(self):
        detailed = "胸骨窝" in self.raw
        if detailed:
            self.join("胸腹中线",["颈前","胸骨窝","剑突","脐位","耻骨"],
                      "辅助" if self.p.colored_guides else "骨点")
        else:
            self.join("胸骨线",["颈根","剑突","胸廓根","耻骨"])
        for side in ("左","右"):
            def joint(label,ids,role="切面"):
                self.join(side+label,[side+t[1:] if t.startswith("*") else t for t in ids.split()],role)
            if detailed:
                joint("颈侧肌","*乳突 胸骨窝 *锁骨内 *乳突")
                joint("肩背","枕下 *上臂根 *肩胛 枕下","背线")
                joint("锁骨","*锁骨内 *上臂根 *肩峰","骨点")
                joint("胸面","*锁骨内 *腋前 *胸外折 剑突")
                joint("肋弓","剑突 *肋缘 *肋侧 *腋前")
                joint("腰侧","*肋侧 *髂嵴 *髂前 耻骨")
                joint("骨盆侧面","*髂前 脐位 *髂嵴 骶点","背线")
                joint("肩帽","*肩峰 *三角肌止 *腋前")
                joint("肘面","*肘内 *肘窝 *肘外 *肘尖 *肘内","骨点")
                joint("前臂转面","*肘外 *桡侧 *肘窝 *尺侧 *肘内")
                joint("腕面","*桡骨茎突 *掌根 *尺骨茎突","骨点")
            else:
                joint("肩带","颈根 *锁骨内 *上臂根 *肩胛 颈根")
                joint("肋弓","*上臂根 剑突 *肋缘 胸廓根")
                joint("骨盆面","胸廓根 *髂嵴 耻骨 骶点 *髂嵴")
            if side+"足" in self.forms:
                if detailed:
                    joint("转子","*髂嵴 *髋外 *髂前")
                    joint("膝面","*膝外 *髌上 *膝内 *髌面 *膝外","骨点")
                    joint("膝下","*膝内 *胫骨结节 *膝外")
                    joint("胫骨棱","*髌面 *胫骨结节 *胫前 *内踝")
                    joint("小腿后面","*腓内 *跟腱 *腓外","背线")
                    joint("踝穴","*内踝 *足背 *外踝 *足跟 *内踝","骨点")
                joint("足楔","*足跟 *足背 *足尖 *内跖 *足弓 *足跟 *外跖 *足尖")
                joint("跖面","*内跖 *外跖 *足背 *内跖")
            for key in ("上臂","前臂","大腿","小腿"):
                if side+key in self.forms:
                    form = self.forms[side+key]
                    samples = self.sample(self.p.nodes.value("四肢.前棱"))
                    world = None
                    if native is not None and form.surface == "loft":
                        world = form.profile._kernel.front_ridge(samples, form.radii, form.frame)
                    if world is None:
                        import numpy as np
                        world = [form.world(p,"surface") for p in np.asarray(samples)]
                    self.p.emit(side+key+"·正面棱线","切面",world,"切面")

    def planes(self):
        if "骨盆" in self.forms:
            self.body()
        if "头" in self.forms:
            self.face()
        for side in ("","左","右"):
            if side+"掌" in self.forms:
                self.hand(side)
