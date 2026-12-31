"""Independent medial canthus, globe-bound lateral canthus and orthogonal lid-height sections."""
from math import asin, cos, degrees, dist, radians, sin, tanh

from .space import EPS, add, cross, dot, mix, rotate, scalar, scale, sub, unit, vector


LID_CONTROLS = ("Eye.OuterCanthusDepthRatio", "Eye.UpperLidFollowRatio", "Eye.LowerLidFollowRatio")
PEAKS = ("UpperLidPeak", "LowerLidLow")
LID_PINS = (*PEAKS, "ClosedPoint")
LID_ANGLES = ("Eye.UpperLidPlaneAngle", "Eye.LowerLidPlaneAngle", "Eye.ClosedPlaneAngle")


def neutral_angles(value, fields):
    """Signed elevations in radians. Read older height controls without modifying an archive."""
    if any(k in fields for k in LID_ANGLES):
        if not all(k in fields for k in LID_ANGLES):
            raise ValueError("Supply the upper, lower and closed lid plane angles together")
        angles = tuple(radians(scalar(value(k))) for k in LID_ANGLES)
    else:
        ratios = [vector(value("Eye."+k)) for k in LID_PINS]
        if any(not 0 < p[0] < 1 for p in ratios):
            raise ValueError("Eyelid turning points must lie between the canthi")
        r = scalar(value("Eye.RadiusRatio"))
        angles = tuple(asin(max(-1.,min(1.,p[1]/r))) for p in ratios)
    upper, lower, closed = angles
    if not -radians(90) < lower < closed < upper < radians(90):
        raise ValueError("Eyelid plane angles must satisfy −90° < LowerLid < Closed < UpperLid < 90°")
    return angles


def lid_controls(value, fields):
    upper, lower, closed = neutral_angles(value, fields)
    if not 0 < vector(value("Eye.LidCrease"))[0] < 1:
        raise ValueError("The lid crease must lie between the canthi")
    share = (upper-closed)/(upper-lower)
    controls = tuple(scalar(value(k)) if k in fields else default
                     for k,default in zip(LID_CONTROLS,(1.,share,1.-share)))
    if not all(0 <= x <= 1 for x in controls):
        raise ValueError("Outer canthus depth and both lid follow ratios must be in [0, 1]")
    return controls


def attach_corners(tree, side, ratio, r, inset):
    """Solve the bound canthal distance, not a reference distance measured before attachment.

    The head provides a direction reference B*. The globe has center D − W·inset·forward,
    radius W·r, and the bound corner lies towards B*. W must equal the actual distance
    from that point to the independent inner corner. Gaze and blink never enter the solve.
    """
    inner,outer,socket = (tree.anchors[side+k] for k in ("InnerCanthus","OuterCanthus","EyeSocket"))
    a,b,d = (v["world"] for v in (inner,outer,socket))
    forward = rotate(tree.forms["Head"].frame.rows,(0,0,1))
    reference = add(b,scale(forward,dot(sub(b,a),forward)*(ratio-1)))

    def solve(w):
        c = sub(d,scale(forward,inset*w))
        direction = unit(sub(reference,c))
        pt = add(c,scale(direction,r*w))
        return dist(a,pt)-w,c,direction,pt

    lo,hi = 0.,dist(a,reference)
    if hi<=EPS or dist(a,d)<=EPS:
        raise ValueError("The socket and outer canthus direction reference must be distinct from the inner canthus")
    for _ in range(12):
        if solve(hi)[0]<=0:
            break
        hi *= 1.5
    else:
        raise ValueError("Cannot place the outer canthus on the eye. Check the radius, recession ratio and socket")
    for _ in range(48):
        mid = (lo+hi)*.5
        if solve(mid)[0] > 0:
            lo = mid
        else:
            hi = mid
    w = (lo+hi)*.5
    error,center,direction,point = solve(w)
    if abs(error)>1e-10 or w<=EPS:
        raise ValueError("The spherical outer canthus solver did not converge")
    outer.update(world=point,surface_world=b,reference_world=reference,
                 attachment="Eyeball",radial=direction)
    return center,w


class Opening:
    """The head frame fixes a globe grid. The two heights follow gaze, the corners do not."""
    def __init__(self, tree, side, openness, eye, controls, *, gaze=True):
        self.side, self.openness = side, openness
        self.center, self.radius = eye["center"], eye["radius"]
        a,b = (tree.anchors[side+k]["world"] for k in ("InnerCanthus","OuterCanthus"))
        self.inner, self.outer, self.width = a,b,dist(a,b)
        axes = tree.forms["Head"].frame.rows
        self.sign = 1 if side=="Right" else -1
        self.across = rotate(axes,(self.sign,0,0))
        self.up = rotate(axes,(0,1,0))
        self.front = rotate(axes,(0,0,1))
        self.outer_ray = unit(sub(b,self.center))
        if dot(self.outer_ray,self.across)<=EPS or dot(sub(a,self.center),self.across)>=-EPS:
            raise ValueError("Canthi must lie on opposite sides of the eye meridian. Check the socket and both canthi")
        pitch = asin(min(1.,max(-1.,dot(eye["axis"],self.up)))) if gaze else 0.
        self.pitch = degrees(pitch)
        nodes = tree.nodes
        upper,lower,shut = neutral_angles(nodes.value, nodes.values)
        self.keys = dict(zip(LID_PINS, LID_ANGLES if LID_ANGLES[0] in nodes.values
                             else tuple("Eye."+k for k in LID_PINS)))
        self.keys["LidCrease"] = "Eye.LidCrease"
        self.angles = {"ClosedPoint":shut}
        self.shift = {}
        for name,angle,gain in zip(PEAKS,(upper,lower),controls[1:]):
            travel = abs(angle-shut)
            base = shut + openness*(angle-shut)
            limit = min(travel, radians(90)-abs(angle)) if pitch*(angle-shut)>0 else travel
            shift = openness*limit*tanh(gain*pitch/limit)
            self.angles[name] = base+shift
            self.shift[name] = self.radius*(sin(base+shift)-sin(base))
        # The height planes contain the horizontal diameter. Their normals are
        # perpendicular to the meridian normal, including after a blink or roll.
        self.normals = {name:add(scale(self.up,cos(t)),scale(self.front,-sin(t)))
                        for name,t in self.angles.items()}
        self.outer_normals = {name:scale(unit(cross(self.ray(t),self.outer_ray)),self.sign)
                              for name,t in self.angles.items()}
        t,h,q = nodes.point("Eye.LidCrease")
        self.crease = add(mix(a,b,t),add(scale(self.up,h*self.width+self.shift[PEAKS[0]]),
                                         scale(self.front,q*self.width)))

    def ray(self, elevation):
        return add(scale(self.front,cos(elevation)),scale(self.up,sin(elevation)))

    def point(self, name):
        if name=="LidCrease":
            return self.crease
        return add(self.center,scale(self.ray(self.angles[name]),self.radius))

    def samples(self, angle, azimuth):
        """A plane through the horizontal diameter cuts a great circle at elevation angle."""
        import numpy as np
        t,p = np.broadcast_arrays(angle, azimuth)
        forward = np.cos(t)[...,None]*self.front + np.sin(t)[...,None]*self.up
        return self.center + self.radius*(np.sin(p)[...,None]*self.across+np.cos(p)[...,None]*forward)

    def boundary(self, angle, steps=32):
        """One straight segment from the medial canthus, then a minor arc to the lateral one."""
        import numpy as np
        ray = self.ray(angle)
        apex = add(self.center,scale(ray,self.radius))
        medial = np.linspace(self.inner,apex,steps+1)
        # The normalized positive linear combination covers only the shorter
        # arc, stays on the sphere and lies in the plane of the two radii.
        q = np.linspace(ray,self.outer_ray,steps+1)
        lateral = self.center + self.radius*q/np.linalg.norm(q,axis=1)[:,None]
        lateral[0],lateral[-1] = apex,self.outer
        return np.vstack((medial,lateral[1:]))

    def planes(self):
        return {label:dict(origin=self.center,normal=self.normals[k],
                           angle_deg=degrees(self.angles[k]),intersection=self.side+k)
                for label,k in zip(("UpperLid","LowerLid"), PEAKS)}

    def frame(self):
        """List the four construction edges in traversal order, without baking any ink path."""
        a,b = (self.side+k for k in ("InnerCanthus","OuterCanthus"))
        result = []
        labels = (("UpperLid",PEAKS[0]),("LowerLid",PEAKS[1])) if self.openness else (("ClosedEye","ClosedPoint"),)
        for label,key in labels:
            peak = self.side+key
            result.extend((dict(name=self.side+label+"InnerLine",kind="line",vertices=[a,peak]),
                           dict(name=self.side+label+"OuterArc",kind="sphere_arc",vertices=[peak,b],
                                origin=self.center,normal=self.outer_normals[key])))
        if self.openness:
            result[2:] = reversed(result[2:])
            for item in result[2:]:
                item["vertices"].reverse()
        return result
