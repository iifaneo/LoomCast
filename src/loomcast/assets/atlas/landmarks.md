# Head and neck DNA landmark reference

Both `base_female` and `base_male` contain 223 required and 3 optional fields. A portrait with a neck reads 92 required fields and all 3 optional controls, including 5 shared values that must stay fixed. Keep the remaining fields for other models. The first column gives current `nodes` keys. Use projection names in `observed`, `register` and `check`. Use field names and zero-based component indices in `adjust`. Verify against `loomcast://schema/node-fields`, `assets/schema/node_fields.json`, `loomcast.core.models` and `assets/guides/head_neck.json`. Check `loomcast://guides/eye-fitting` before opening a legacy archive.

[Coordinates](#coordinates-and-measurements) · [Skull](#head-form-and-guides) · [Eyes](#temples-brows-orbits-and-lids) · [Nose](#nose) · [Jaw](#lips-cheeks-and-jaw) · [Ears](#ears) · [Neck](#neck-attachment) · [Hair](#scalp-and-hair-volume) · [Derived points](#projection-only-points)

## Coordinates and measurements

- Left and right refer to the paper in a neutral front view. They remain fixed even from the back. Expand `BothInnerCanthus` to `LeftInnerCanthus` and `RightInnerCanthus`. The same rule applies to every `Both` prefix. The archive stores right-side values and the engine mirrors them. A local X such as that of the tragus can be negative. Keep the original names, avoid adding side-specific fields and allow projected coordinates to be asymmetric.
- Local X points right, Y up and Z forward from the face. Screen y increases down from the upper-left corner. Define points in neutral local space. Projection handles pose, camera and joint motion. **Measure** marks a clear, visible feature. **Infer** uses surrounding structure. **Construct** describes a modeling control. **Lock** identifies a shared value. Mark obscured, cropped or omitted features as inferred or indeterminate.
- `[a,b,c]` gives the lateral, vertical and depth semi-axes of the parent form. `R = Head.SemiAxes[1] × (Head.Crown[1] − Head.CranialCenter[1])`. `W` is the straight **3D distance** between the two canthi of one eye. Solve in local units, then project in the actual scene. Never copy pixel values directly into nodes.

| Notation | Components |
|---|---|
| Box | `[u,v,w] → [a·u,b·v,c·w]` relative to the form center. The point can lie off the surface. |
| Midline | `[0,y,k]` adds `k·R` along head +Z to the 0° surface point at height y. Negative values are valid. Check the base and signed protrusion in `measurements`. |
| Surface | `[longitude°,y,d]` uses 0° front, +90° right and ±180° back. Height y is in [−1,1]. The offset d is a **scene length along the local outward normal** and can change several coordinates. |
| Ear surface | `[longitude°,latitude°,d]` uses ellipsoid latitude −90° to 90° and the same normal offset. Use ear box coordinates for the outline and ear surface coordinates for internal details. |
| Lid | For the crease only. Start at fraction t along the actual canthus chord, then add h·W up and q·W forward in head space. The crease follows the upper lid as gaze changes. Use 0 < t < 1. |
| Degrees | Rotate the height plane around the horizontal eye diameter. Up from the equator is positive. Its perpendicular intersection with the vertical meridian sets lid height. |
| Steradians | The solid angle Ω of a cone at the eye center, in sr. Scene gaze sets the normal. |
| Chord | `[t,dy,dz]` interpolates from the first 3D endpoint to the second at t in [0,1], then adds head-local `[0,b·dy,c·dz]`. |
| Offset | `[dx,dy,dz]` adds head-local `[a·dx,b·dy,c·dz]` to the specified anchor. It uses box units with a different origin. |
| Ratio | Multiply the dimensionless value by the length indicated in the row. Semi-axes themselves use scene lengths. |
| Coefficient | Values in [0,1]. Depth scales the head-local Z difference. Each lid follow control sets the response to gaze pitch independently. |

## Head form and guides

| DNA field | Projection name or purpose | Type | What to look for |
|---|---|---|---|
| `Head.SemiAxes` | Head scale | Construct | Exclude hair and ears. Measure width and height from the front and depth in profile. Scaling changes every head section. The widest radius may differ from a. Set framing separately. |
| `Head.Section` | Head shell by height | Construct | Compare bare-head width, the frontal base and the surface behind the ears at each local y. Exclude hair, ears and the extra protrusion of the nose and lips. |
| `Head.Crown` | Crown | Box · Infer | Upper end of the cranial axis at the scalp after subtracting hair thickness. Check the top section. Tilting the head may put another point higher on screen. |
| `Head.CranialCenter` | CranialCenter | Box · Infer | Internal center near the neutral brow level. Estimate depth from the ears and front and rear arcs. Keep it separate from the glabella and the center of the hair envelope. |
| `Head.SkullBase` | SkullBase | Box · Infer | Lower end of the cranial axis below the ears at the base of the cranial cavity. Sets the lower extent of rear skull deformation. Distinguish it from the neck joint and chin bottom. |
| `Head.CranialWidthDepth` | Ideal cranial sphere | Construct | Two positive factors times R give width and depth radii before side cuts. Vertical radius equals R. Check the forehead arc and side divisions independently of the actual sections. |
| `Head.SideCut` | BothSideCutCenter | Ratio · Construct | Distance from CranialCenter to each cut plane divided by the original lateral radius, in (0,1). Larger values push the plane out and shrink the circle. Use the temple plane, ignoring hair. |
| `Head.RearDepthRatio` | Rear section half | Ratio · Infer | In profile, subtract hair and compare the ear root to the back of the scalp. A positive factor scales only the rear half-depth. It acts fully from the cranial center upward and tapers to the skull base. |
| `Head.Midline` | Head·Head.Midline | Surface path · Construct | Follow the underlying facial midline upward from the lower face past the chin, lips, nose and forehead toward the crown. The base path may pass behind the nose tip. |
| `Head.EyeRing` | Head·Head.EyeRing | Surface path · Construct | Horizontal section arc between the temples at socket height. Compare eye levels in space independently of eyeliner, irises and creases. |
| `Head.NoseBaseRing` | Head·Head.NoseBaseRing | Surface path · Construct | Compare the nose base level with the lower ears from side to side. Changing this guide leaves the nasal wings and base point fixed. |
| `Head.Hairline` | Hairline | Midline · Measure | Central boundary between skin and long hair roots. Record a widow’s peak at its actual center. Ignore fringe tips and the outer edge of the parting. |
| `Head.Glabella` | Glabella | Midline · Measure | Midpoint of the brow ridge above the nose root between the medial brow ends. Keep it fixed when an expression raises the brows. |

**Each section row is a sample.** `[y,x0,z0,rx,rz]` stores normalized height, lateral center, depth center, half-width and half-depth. Neutral lateral limits are `a(x0±rx)`. Front and rear extrema are `c(z0+rz)` and `c(z0−effective rear half-depth)`. Height is `b·y`. Heights must increase strictly from −1 to 1. Interior radii must be positive. End caps may close to zero. Width changes both sides, depth changes both front and back and a change to z0 moves both together. Interpolate actual turns in the reference. A particular index has no permanent anatomical meaning.

**Each surface path triplet is one sample.** Both templates start `Head.Midline` near the chin bottom and end at the front of the vault, at 0° longitude. `Head.EyeRing` runs from −82° to +82° and `Head.NoseBaseRing` from −90° to +90°, both crossing 0°. Their endpoints describe sample limits independently of eye corners, nose wings and ears. For added samples, check longitude, height and normal displacement individually.

The height index below describes `base_female` and `base_male`. Use it to locate neighboring sections and check the actual y values in other archives. See [neck attachment](#neck-attachment) for neck levels.

| Head y | Region |
|---|---|
| −1 | Lowest chin cap. Check ChinBottom and the forward Chin point separately. |
| −0.969 | Narrow opening next to the tip of the chin. |
| −0.873 | Width where the chin starts to flare. |
| −0.74 | Jaw body near the labiomental fold. |
| −0.53 | Upper mouth to lateral cheek, near the skull base behind. |
| −0.375 | Cheek width beside the lower nose and cranial transition near the lower ear. |
| −0.23 | Infraorbital cheek and rear skull below the ear root. |
| −0.085 | Width and depth near the socket and outer canthus. |
| 0.083 | Glabella, temples and cranial center. |
| 0.3 | Upper central forehead and skull wall above the ear. |
| 0.53 | Forehead just below the hairline and turn toward the rear crown. |
| 0.73 | Forehead and occiput converging toward the vault. |
| 0.89 | Upper arc shoulder. Exclude raised hair. |
| 0.976 | Narrow vault ring. Check for a pointed or flattened crown. |
| 1 | Bare skull cap. Compare it with the separately stored top of the cranial axis. |

## Temples, brows, orbits and lids

| DNA field | Projection name or purpose | Type | What to look for |
|---|---|---|---|
| `Head.ForeheadCorner` | BothForeheadCorner | Surface · Infer | The turn from upper forehead toward the temple, often near a bend in the hairline. Ignore stray strands. |
| `Head.Temple` | BothTemple | Surface · Infer | Side of the temple behind the brow tail and above the zygomatic arch, where the forehead turns toward the temporal plane. |
| `Head.BrowStart` | BothBrowStart | Surface · Measure | Center of the main brow at its medial end, excluding stray hairs. |
| `Head.BrowPeak` | BothBrowPeak | Surface · Measure | Turning point of the brow’s main arc. Use the centerline of a thick brow. Infer the main turn if unclear on a flat brow. |
| `Head.BrowTail` | BothBrowTail | Surface · Measure | Tapered outer end toward the temple. Ignore hair tips and the outer canthus. |
| `Head.UpperMedialRim` | BothUpperMedialRim | Surface · Infer | Upper medial orbital rim above the inner canthus, beside the nose root, turning toward the brow ridge. |
| `Head.OrbitTop` | BothOrbitTop | Surface · Infer | Highest turn of the upper orbital rim between the lid and the brow. Keep clear of the brow peak and lid crease. |
| `Head.UpperLateralRim` | BothUpperLateralRim | Surface · Infer | Below the brow tail and above the outer canthus where the upper rim turns onto the lateral wall. |
| `Head.LowerLateralRim` | BothLowerLateralRim | Surface · Infer | Lower lateral corner below the outer canthus where the lateral wall meets the cheek. |
| `Head.OrbitBottom` | BothOrbitBottom | Surface · Infer | Low point of the orbital rim below the lower lid and above the cheek. Distinguish it from LowerLidLow. |
| `Head.LowerMedialRim` | BothLowerMedialRim | Surface · Infer | Turn below the inner canthus from the orbital floor toward the nasal wall at the start of the tear trough. |
| `Head.InnerCanthus` | BothInnerCanthus | Surface · Measure | Junction of the lids on the nasal side. Exclude highlights, nose shadow and extended eyeliner. |
| `Head.OuterCanthus` | BothOuterCanthus | Surface · Measure | Check `surface_world` and the recessed `reference_world`. The final `world` lies one eye radius from the center along the reference direction, where the outer arcs meet. Ignore lash extensions. |
| `Eye.OuterCanthusDepthRatio` | BothOuterCanthus | Coefficient · Infer · Optional | Reference Z equals inner canthus Z plus this coefficient times the surface Z difference. Reference X and Y stay fixed. Attachment can change all three coordinates. Fix the globe and measure obliquely. Default 1. |
| `Eye.UpperLidFollowRatio` | BothUpperLidPeak | Coefficient · Infer · Optional | Measure the upper peak of the same eye at equal nonzero openness with different gaze pitches. The crease follows the same height change. Defaults to the upper lid’s share of closure travel. |
| `Eye.LowerLidFollowRatio` | BothLowerLidLow | Coefficient · Infer · Optional | Independently measure the lower low point under the same conditions. Defaults to the lower lid’s share of closure travel. |
| `Head.EyeSocket` | BothEyeSocket | Surface · Infer | Facial attachment D sets the baseline eye position. Center `C = D − f·W·Eye.RecessionRatio`. Use iris centers with known gaze. Keep the socket fixed during eye rotation and fit separately from radius, recession and outer canthus depth. |
| `Eye.UpperLidPlaneAngle` | BothUpperLidPeak | Degrees · Measure | Front intersection of the upper height arc and vertical meridian in a fully open, straight-ahead eye. Exclude the lash tips. |
| `Eye.LowerLidPlaneAngle` | BothLowerLidLow | Degrees · Measure | Corresponding lower intersection in a fully open, straight-ahead eye. Ignore the fold below the eye. |
| `Eye.LidCrease` | BothLidCrease | Lid · Measure | Main crease above the upper lid. Ignore shading and decorative lines. Freeze the upper angle and follow ratio before fitting independently. Leave omitted creases unmeasured. |
| `Eye.ClosedPlaneAngle` | BothClosedPoint | Degrees · Measure | The two planes coincide when closed. Use only closed-eye observations. The angle must lie strictly between the lower and upper angles. |
| `Eye.RadiusRatio` | Eyeball radius | Ratio · Infer | Full eye radius divided by `W`, at least 0.5. Freeze the socket and use iris center travel across known gaze directions. Visible sclera and iris size cannot determine globe radius. |
| `Eye.RecessionRatio` | BothEyeballCenter | Ratio · Infer | Positive distance from the socket to the center along head −Z divided by `W`. Use known gaze and oblique iris centers with a fixed socket. Keep the center inside the rear skull. |
| `Eye.IrisSolidAngle` | IrisRing | Steradians · Measure | Gaze supplies the unit normal, optionally solved per view with `fit_gaze`. Solid angle Ω sets the cap size. Measure two visible opposite endpoints on one axis of the same eye, or one endpoint and the center. |

Follow `loomcast://guides/eye-fitting`. Use the attached 3D canthus distance for W. Under `face.openings`, `equator_heights` uses eye radii, `chord.width` uses scene lengths and `chord.span_px` uses pixels. The current `grid`, `planes` and `edges` describe meridians and parallels, height planes and lid boundaries. Closed boundaries coincide. Keep gaze and perspective compression in the scene.

## Nose

Check NoseRoot, NasalBreak, NoseTip, Subnasale and NoseBase from top to bottom in profile. Separate the last three in profile before adjusting protrusion if they overlap in front. A single drawn dot can identify at most one feature. Decide whether it depicts the tip, a nostril or a base shadow.

| DNA field | Projection name or purpose | Type | What to look for |
|---|---|---|---|
| `Head.NoseRoot` | NoseRoot | Midline · Measure | Depression between the eyes where the glabella meets the nasal bridge. Check the forehead-to-nose turn in profile. |
| `Head.NoseRootSide` | BothNoseRootSide | Surface · Infer | Upper corners of the nose root as it spreads toward each inner canthus and medial orbital wall. |
| `Head.NasalBreak` | NasalBreak | Midline · Measure | Change in slope from bridge to nasal tip. Infer it on a straight bridge with no obvious break. |
| `Head.NoseBridgeSide` | BothNoseBridgeSide | Surface · Infer | Boundary between the bridge face and side wall at mid-height. Side lighting is only a clue. |
| `Head.NoseTip` | NoseTip | Midline · Measure | Most protruding midline point on the tip. Prefer the profile. Ignore the highlight center. |
| `Head.NoseWing` | BothNoseWing | Surface · Measure | Bulge of each nasal wing. Use width and protrusion to distinguish it from the attachment farther back. |
| `Head.NoseWingRoot` | BothNoseWingRoot | Surface · Measure | Foot of the groove where each wing curves back to attach to the cheek. |
| `Head.Subnasale` | Subnasale | Midline · Measure | Midpoint where the underside of the tip curves back to the lower columella and meets the philtrum. Local origin for nostrils and columella. |
| `Head.NoseBase` | NoseBase | Midline · Infer | Midline where the nasal base plane returns to the face above the muzzle. Use for vertical proportions. Compare protrusion separately even when its height matches Subnasale. |
| `Nose.Nostril` | BothNostril | Chord · Measure | Center of the visible opening along the chord from Subnasale to the same-side wing. Ignore cast shadows if the opening is hidden. |
| `Nose.Columella` | Columella | Offset · Measure | Relative to Subnasale, find the lower or front turn of the narrow central column between the nostrils. Prefer low and profile views. |

## Lips, cheeks and jaw

| DNA field | Projection name or purpose | Type | What to look for |
|---|---|---|---|
| `Head.LipCenter` | LipCenter, LowerLipCenter | Midline · Measure | Midpoint of the contact seam in a neutral closed mouth. LipCenter stays on the upper edge as LowerLipCenter descends with the jaw. Avoid the center of the gap. |
| `Head.MouthCorner` | BothMouthCorner | Surface · Measure | Actual junction of upper and lower lip edges. Exclude smile lift, corner accents and dimples from neutral mouth width. |
| `Head.UpperMuzzle` | BothUpperMuzzle | Surface · Infer | Upper shoulder of the muzzle below the nasal wing and above and medial to the mouth corner. It turns over the upper dental arch, separate from the vermilion edge. |
| `Head.LowerMuzzle` | BothLowerMuzzle | Surface · Infer | Lower shoulder of the muzzle below and medial to the corner, between the lower lip and front of the jaw. Follows the jaw. |
| `Lip.CupidPeak` | BothCupidPeak | Chord · Measure | Peaks of the upper lip border flanking the philtrum. Use the chord from LipCenter to each mouth corner. |
| `Lip.LipTubercle` | LipTubercle | Offset · Measure | Forward bulge of the central upper lip pad between the peaks, relative to LipCenter. Ignore reflected light. |
| `Lip.LowerLipEdge` | LowerLipEdge | Offset · Measure | Relative to neutral LipCenter, mark the turn where the central lower lip bulges forward and rolls down. Follows the jaw. |
| `Lip.LowerLipSide` | BothLowerLipSide | Chord · Measure | Lower side edge where the lip lobe thins toward the corner. Use the neutral LipCenter-to-corner chord. Follows the jaw. |
| `Head.LabiomentalFold` | LabiomentalFold | Midline · Measure | Deepest point of the groove between lower lip and chin prominence. Follows the jaw. |
| `Head.Cheekbone` | BothCheekbone | Surface · Infer | Forward and lateral cheekbone prominence below the outer orbit. An oblique view is best. The point can lie inside the silhouette. |
| `Head.ZygomaticArch` | BothZygomaticArch | Surface · Infer | Lateral bony arch running from the cheekbone toward the ear below the temple. |
| `Head.CheekFold` | BothCheekFold | Surface · Infer | Cheek turning inward above and outside the mouth corner near the front of the masseter. Ignore blush, smile lines and isolated shadows. |
| `Head.JawPivot` | BothJawPivot | Box · Infer | Hinge endpoint at the top of the ramus in front of the tragus. Estimate from paired closed and open views. The ear canal and jaw angle are distinct. |
| `Head.JawAngle` | BothJawAngle | Surface · Measure | Turn below the ear where the jawline heads toward the chin. It is the lower rear corner of the purple preauricular plane and the jaw brace endpoint. Fit independently using profile and oblique views for longitude and normal offset, then front and profile for height. Follows the jaw. |
| `Head.ChinCorner` | BothChinCorner | Surface · Measure | Small turn where the jaw narrows into the chin. Controls chin width and roundness. |
| `Head.Chin` | Chin | Midline · Measure | Lower front midline turn of the chin. Check protrusion in profile and compare separately with the lowest section cap. |

Jaw rotation accepts only the first angle. JawAngle, ChinCorner and Chin follow the jaw. MouthCorner, UpperMuzzle and Mastoid stay fixed. Treat opening, pursing and smiling as expression residuals first.

## Ears

`face.ears.Right` and `face.ears.Left` each list `root` and `cut_center`. `offset_local` is the head-local difference between the root and ideal side cut center. `from_root` gives local offsets to same-side points. `axis` is the world direction from earlobe to ear top. The ear axis connects the actual roots. The orange ear block joins Tragus → EarTop → EarBack → Earlobe → Tragus. The purple preauricular plane follows Cheekbone → ZygomaticArch → Tragus → JawAngle → CheekSplit → Cheekbone. Use them to check extent and plane changes. Neither is a contour to trace.

| DNA field | Projection name or purpose | Type | What to look for |
|---|---|---|---|
| `Head.EarRoot` | BothEarRoot | Head box · Infer | Center of attachment to the skull. Infer it from EarTop, Earlobe and Tragus. Distinguish the canal, outermost helix and jaw pivot. |
| `Ear.SemiAxes` | Ear block scale | Construct | Half-thickness outward, half-height and half-depth. Check protrusion in front and width and height in profile. Exclude jewelry. |
| `Ear.EarTop` | BothEarTop | Ear box · Measure | Highest physical rim of the helix. Ignore overlying hair. |
| `Ear.Earlobe` | BothEarlobe | Ear box · Measure | Lower end of the soft lobe, excluding earrings and studs. |
| `Ear.EarBack` | BothEarBack | Ear box · Measure | Rear turn of the helix toward the occiput. Check profile and rear oblique views. |
| `Ear.Tragus` | BothTragus | Ear box · Measure | Cartilaginous projection in front of the ear canal, defining how the ear meets the face. |
| `Ear.HelixFold` | BothHelixFold | Ear surface · Measure | Main inward fold of the upper helix below the highest rim. |
| `Ear.Concha` | BothConcha | Ear surface · Measure | Center of the hollow behind the tragus. Record the location only. No cavity depth measurement is needed. |
| `Ear.Antihelix` | BothAntihelix | Ear surface · Measure | Turn of the second ridge above and outside the concha, inside the helix near the main fork. |

## Neck attachment

Set `model` to `portrait` and include `Neck` in `pose`. Read support along SkullBase → HeadRoot → NeckRoot. **HeadRoot is both the head pivot and the upper neck support in world space.** The local coordinates describe one joint on two forms. SkullBase is a separate cranial-axis point. The portrait head is the root form. `pose.Head.position` places its center and neck angles use world coordinates.

| DNA field | Projection name or purpose | Type | What to look for |
|---|---|---|---|
| `Head.Pivot` | HeadRoot | Head box · Infer | Head-side pivot at the base of the skull. Use the space below the ear, behind the jaw and at the nape. Moving it translates the entire attached neck. |
| `Head.Mastoid` | BothMastoid | Head box · Infer | Bony attachment behind and below the ear root at the top of the lateral neck muscle. Moves with the head independently of the earlobe and jaw. |
| `Neck.SkullBase` | Neck pivot at HeadRoot | Neck box · Infer | Internal position where the neck joins HeadRoot. Adjusting it changes the neck relative to the joint. It has no separate visible skull base. |
| `Neck.SemiAxes` | Neck scale | Construct | Half-width, half-length and half-depth. Inspect the bare neck from the front and side, excluding collar and hanging hair. |
| `Neck.Section` | Neck shell | Construct | Sample thickness, center shifts and depth along the neck. Caps extending into the head and shoulders are often hidden. |
| `Neck.Root` | NeckRoot | Neck box · Infer | Axis center where the neck enters the shoulder girdle, between the neck-to-shoulder turns and usually behind the sternal notch. |
| `Neck.Suboccipital` | Suboccipital | Neck box · Infer | Median hollow below the mastoids where the skull turns into the nape. Use a rear oblique view and ignore the rear hairline. |
| `Neck.FrontNeck` | FrontNeck | Neck box · Infer | Midline support at the throat under the chin. Estimate it from the space below the jaw and the throat slope. Ignore the collar and avoid assuming it coincides with the larynx. |
| `Neck.UpperSectionRing` | NeckUpperSectionRing | Surface path · Construct | Upper ring running from the nape all the way around. Compare the neck direction below the jaw. The ring sets the sample location independently of thickness. |
| `Torso.SectionRing` | MidNeckRing | Surface path · Lock | Reused for the mid-neck ring and shared by other forms. Keep the template value. Change neck sections to adjust width. |
| `Ribcage.SemiAxes` | Sternal notch scale | Lock | Supplies the neutral ribcage offset scale. A portrait does not measure the ribcage. |
| `Ribcage.NeckNotch` | Sternal notch origin | Ribcage box · Lock | Ribcage attachment reference for the neck. A portrait borrows the offset only. Ignore chin and collar. |
| `Ribcage.SternalNotch` | Sternal notch target | Ribcage box · Lock | Depression between the medial clavicles. A standalone portrait estimates the direction only. Keep the ribcage fixed even when the notch is visible. |
| `Center` | Shared origin | Box · Lock | The ear block attaches its local origin to the root. Other models share this zero point. Center the head through the scene. |

| Neck y | Region |
|---|---|
| −1 | Lower cap entering the torso. |
| −0.787 | Flare near the neck root. |
| −0.28 | Narrower part of the lower neck. |
| 0.372 | Upper neck width and depth near the upper ring. |
| 0.886 | Portion entering the head above the upper pivot. |
| 1 | Upper cap, usually hidden inside the head. |

In both templates `Neck.UpperSectionRing` and the shared middle ring start at −180°, pass −90° left, 0° front and +90° right and end at +180°. The rear seam endpoints coincide and count as one measurement. Neutral upper and middle heights are 0.33 and 0. Order rings from high to low between HeadRoot and NeckRoot, spanning both muscle directions. Head pitch and roll relative to the neck tilt the rings. Pure yaw changes the muscle direction. See `loomcast.core.neck`.

## Scalp and hair volume

`Hair.*` describes outer volume and direction. Find `cranium.hair[projection_name].root` before marking the corresponding hair surface. Usually the hidden scalp root must be inferred. Follow the thickness procedure in `loomcast://guides/fitting-methodology`.

| DNA field | Projection name or purpose | Type | What to look for |
|---|---|---|---|
| `Hair.CrownVolume` | HairTop | Offset · Measure | Local 3D offset from Crown to the top of the main hair mass. Allow sideways or depth shifts. Ignore accessories, flyaways, buns and ponytails. |
| `Hair.Parting` | Parting | Surface · Measure | Point on the outer layer where the main locks separate. Visible scalp in the part constrains the root. This point is asymmetric. |
| `Hair.HairWhorl` | HairWhorl | Surface · Measure | Center where locks radiate or converge behind the crown. Check high and rear views. Ignore accessories and the highest point. |
| `Hair.Fringe` | Fringe | Surface · Measure | Forward bulge of the main hair sheet over the forehead. Record fringe tips separately from thickness. |
| `Hair.Sideburn` | BothSideburn | Surface · Measure | Hair surface near its root from temple to front of the ear. Ignore the hanging ends of long locks. |
| `Hair.SideVolume` | BothSideVolume | Surface · Measure | Main bulge above each ear. Compare with the scalp at the same height and keep skull width independent. |
| `Hair.BehindEar` | BothBehindEar | Surface · Measure | Hair surface where a strand wraps behind the ear toward the skull. Avoid the ear rim and jewelry. |
| `Hair.BackVolume` | BackVolume | Surface · Measure | Rear bulge of the central hair mass. Pair with its scalp root in profile or rear oblique views. Exclude hair tied far from the scalp. |

## Projection-only points

Look under `projection.anchors` in `positions.json`. The engine derives these names from DNA and scene. Never add them to `nodes`. Expand `Both` to `Left` and `Right`. UpperLidPeak, LowerLidLow and ClosedPoint also derive from plane angles. A scene without the neck omits neck estimates. `head_marks: false` omits ChinBottom and LowestFacePoint.

| Derived points | Meaning |
|---|---|
| BothCheekSplit | The cheek diagonal meets the segment from JawAngle to ChinCorner at `cheek_split = 0.155`. This estimate cannot be fitted as a measured point. |
| LowerLipCenter | Center of the lower contact edge. Coincides with LipCenter when closed and follows the jaw when open. |
| BothEyeballCenter | Internal eye center behind the socket. |
| BothIrisCenter | Front pole where the visual axis meets the globe. Moves with gaze. |
| BothIrisLeft, BothIrisRight, BothIrisTop, BothIrisBottom | Four endpoints on the iris’s own horizontal and vertical axes. `LeftIrisRight` is the rightward endpoint of the left iris. |
| RearCrown, BothCrownSide | Scalp samples halfway up from CranialCenter to the top section at 180° rear and ±135° rear oblique. |
| Occiput, OcciputBase | The rearmost scalp sample from SkullBase to crown and the rear midline point at SkullBase height. Both exclude hair. |
| BothSkullBehindEar | Scalp at ear-root height and ±135°. Keep separate from EarBack, BehindEar and Mastoid. |
| PartingScalpRoot, HairWhorlScalpRoot, FringeScalpRoot, BackVolumeScalpRoot, BothSideburnScalpRoot, BothSideVolumeScalpRoot, BothBehindEarScalpRoot | Scalp at the corresponding hair longitude and height with zero normal offset. The root of HairTop is Crown. |
| SternalNotch | NeckRoot plus the difference between two ribcage references scaled by ribcage semi-axes. |
| BothNeckMuscleLine·NeckUpperSectionRing, BothNeckMuscleLine·MidNeckRing | Four estimated intersections from the mastoids through both rings toward SternalNotch. These and the notch appear in `neck.estimated`. Use only to review support and twist. |
| ChinBottom, LowestFacePoint | The first follows the jaw at the bottom of the head loft. The second compares screen y across the loft and individual surface landmarks and can coincide with Chin. See `face.outline.lowest_source`. Avoid cross-view fitting. |

Also inspect `cranium.LeftSideCutCenter`, `cranium.RightSideCutCenter` and `cranium.brow_cross.ideal` on a portrait with a neck. These are the two ideal cut centers and the brow intersection on the ideal sphere. Read the actual glabella offset in `offset_local` without forcing it to zero. `cranium.posterior.ear_to_occiput` and `crown_to_occiput` give depth and height differences in head-local units, independent of screen distance.
