"""Construction sections for the separate portrait, in the neck's own frame."""
from math import atan2, ceil, cos, degrees, hypot, radians, remainder, sin

from .space import EPS, compose, mix, sub


class PortraitNeck:
    """Tilt surface sections towards the skull without rotating the whole neck."""

    def __init__(self, tree, design, sections):
        self.form = neck = tree.forms["Neck"]
        head = tree.forms["Head"].frame
        a, b, c = neck.radii
        def at(name):
            return tree.anchors[name]["world"]

        socket = at(design["origin"])
        root = neck.frame.local(at(design["chest_offset"]["origin"]))
        self.bottom = root[1]/b
        self.top = neck.frame.local(socket)[1]/b
        self.span = self.top-self.bottom
        if not -1 <= self.bottom < self.top < 1 or self.span <= EPS:
            raise ValueError("The neck root must be below the skull base pivot and the pivot must lie inside the neck")

        # Head axes in neck space. Pitch and roll incline the upper section;
        # axial twist changes muscle directions, never the ring's height.
        rows = compose(tuple(zip(*neck.frame.rows)),head.rows)
        _, _, rx, rz = neck.profile.at(self.top)
        self.slope = (-rows[0][1]*float(rx)*a/b, -rows[2][1]*float(rz)*c/b)
        self.limit = min(1-self.top,self.span)
        turn = degrees(atan2(rows[0][2]-rows[2][0], rows[0][0]+rows[2][2]))
        self.sections = sections
        self.muscles = {}
        self.estimated = []
        for name, link in design["muscles"].items():
            # Unwrap both sides around a common forward direction. Interpolating
            # each ear by its shortest arc flips the far muscle in profile.
            mastoid, chest = at(link["start"]), at(link["end"])
            x, _, z = sub(head.local(mastoid),head.local(socket))
            side = degrees(atan2(x/a,z/c))
            x, _, z = sub(neck.frame.local(chest),root)
            base = degrees(atan2(x/a,z/c))
            # The mastoid and sternal notch usually extend past the two
            # socket heights. Converge at the notch, not at the neck root.
            low = min(self.bottom,neck.frame.local(chest)[1]/b)
            high = max(self.top,neck.frame.local(mastoid)[1]/b)
            rate = (side + remainder(turn-base,360.))/(high-low)
            base += rate*(self.bottom-low)
            sweep = rate*self.span
            stations = [(base+sweep,self.top,0.)]
            for key, ring in link["via"].items():
                p = self.crossing(self.sections[ring],base,sweep)
                if not self.bottom < p[1] < stations[-1][1]:
                    raise ValueError("Order neck muscle rings from top to bottom between the head and neck roots")
                stations.append(p)
                self.estimated.append(key)
                tree.anchors[key] = dict(form="Neck",world=self.world(p),surface=True,
                                         estimated=True,section=ring)
            stations.append((base,self.bottom,0.))
            self.muscles[name] = (mastoid, stations, chest)

    def crossing(self, points, base, sweep):
        """Intersect a muscle direction with an actual DNA path in (angle, height)."""
        def residual(p):
            return p[0]-base-sweep*(p[1]-self.bottom)/self.span
        for i,(a,b) in enumerate(zip(points,points[1:])):
            lo, hi = residual(a), residual(b)
            seam = 360*ceil(min(lo,hi)/360)
            if seam <= max(lo,hi) and abs(hi-lo) > EPS:
                t = (seam-lo)/(hi-lo)
                p = mix(a,b,t)
                if EPS < t < 1-EPS:
                    points.insert(i+1,p)
                # Use the unwrapped angle when traversing between sections.
                return (p[0]-seam,*p[1:])
        raise ValueError("The neck ring does not span the muscle direction")

    def world(self, p):
        angle, y, offset = p
        # A bounded displacement at the socket, fading to zero at the base
        # and upper cap, preserves station order on every single meridian.
        t = radians(angle)
        shift = self.slope[0]*sin(t) + self.slope[1]*cos(t)
        weight = max(0.,min((y-self.bottom)/self.span,(1-y)/(1-self.top)))
        height = y + weight*self.limit*shift/hypot(self.limit,shift)
        return self.form.world((angle,height,offset),"surface")
