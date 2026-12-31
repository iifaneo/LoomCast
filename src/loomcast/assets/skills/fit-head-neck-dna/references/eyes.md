# Fit spherical eyes, gaze, irises and lids

Identify the [landmarks](landmarks.md#temples-brows-orbits-and-lids) and [register each image](fitting.md#register-each-image) before changing the eye model. Use the attached 3D canthus distance `W` and the eye radius `r`. The capital `R` used in midline protrusion is the cranial height.

## Identify the archive

Both old and new archives can have `version` and `detail_version` equal to 1. Run `dna_validate` using the complete `nodes` set. See `loomcast.core.dna`. A character name or field count alone cannot identify an eye model. Current templates have 223 required and 3 optional fields.

| Feature | Current DNA fields | Scene | Measure in projection |
|---|---|---|---|
| Canthi | `Head.InnerCanthus`, `Head.OuterCanthus`, optional `Eye.OuterCanthusDepthRatio` | — | `surface_world`, `reference_world`, `world` and W |
| Eye position | `Head.EyeSocket` surface triplet | — | Center C and displacement from socket |
| Radius and depth | `Eye.RadiusRatio` and `Eye.RecessionRatio` in units of W | — | `r = W·Eye.RadiusRatio` and recession `W·Eye.RecessionRatio` |
| Gaze | — | `gaze.target` shared fixation point | `eyes.spheres.*.iris.normal`, per-view yaw, pitch and `fixation` |
| Iris | `Eye.IrisSolidAngle` in sr | — | Center, four endpoints and exposed fraction |
| Lids and crease | `Eye.UpperLidPlaneAngle`, `Eye.LowerLidPlaneAngle`, `Eye.ClosedPlaneAngle` in degrees, optional `Eye.UpperLidFollowRatio` and `Eye.LowerLidFollowRatio`, and `Eye.LidCrease` | `expression.LeftEyeOpenness`, `expression.RightEyeOpenness` | UpperLidPeak, LowerLidLow and ClosedPoint on each side |

The legacy reader converts the iris-to-eye radius ratio into solid angle and treats old lid triplets as read-only. The source file stays intact. Keep retired `Eye.IrisRadiusRatio` and `Eye.Pupil*` fields out of current archives.

### Uncalibrated starting values

| Template | `Head.EyeSocket` | `Head.InnerCanthus` | `Head.OuterCanthus` | Upper / lower / closed angle | Depth / upper follow / lower follow |
|---|---|---|---|---|---|
| `base_female` | `[24, -0.082, 0.004]` | `[9, -0.09156, 0.007]` | `[41, -0.07098, 0.004]` | 31.8° / −16.0° / −5.2° | 0.40 / 0.62 / 0.32 |
| `base_male` | `[24, -0.082, 0.012]` | `[9, -0.09281, 0.007]` | `[41, -0.07142, 0.004]` | 28.1° / −15.3° / −4.7° | 0.40 / 0.62 / 0.32 |

Both templates store `Eye.RadiusRatio = 0.55`, `Eye.RecessionRatio = 0.43`, `Eye.IrisSolidAngle ≈ 0.36610749 sr` (radius `0.185 W`) and `Eye.LidCrease = [0.51, 0.266, 0.044]`.

Omitted controls have separate defaults. Depth defaults to 1. Given fully open upper and lower angles U and L and closed angle S, upper follow defaults to `(U−S)/(U−L)` and lower follow to `(S−L)/(U−L)`. Explicit follow ratios need not add to 1. Changing a plane angle can change an omitted control’s effective value. See `loomcast.core.lids.lid_controls`.

## Six eye passes

| Pass | Observations | Adjust | Hold fixed or exclude |
|---|---|---|---|
| 1. Canthi | Actual corners in front and oblique views | Identifiable components of `Head.InnerCanthus` and `Head.OuterCanthus` | Freeze socket and globe. Exclude lash extensions, highlights, orbital rim and sclera edges. |
| 1b. Outer depth | Visible oblique outer canthus | `Eye.OuterCanthusDepthRatio` | Freeze canthi, socket, radius and recession. Frontal span alone cannot establish depth. |
| 2. Position | Iris centers in front and oblique views with known gaze | `Head.EyeSocket[0]` and `[1]`, plus `[2]` if necessary | Freeze radius, recession and outer depth. Exclude `fit_gaze` views. |
| 3. Size and depth | Iris centers in at least two independent known-gaze views | `Eye.RadiusRatio` and `Eye.RecessionRatio` | Freeze socket and exclude `fit_gaze` views. Repeated frontal views, roll alone or both eyes in one view may be insufficient. |
| 4. Gaze | Open-eye `LeftIrisCenter` or `RightIrisCenter` | Per-view `fit_gaze` for `scene.gaze.target` | Keep DNA fixed. Revisit registration or passes 2 and 3 if the measured center falls outside the globe. |
| 5. Iris | Visible opposite endpoints or one endpoint and a measured center on the same eye in one image | `Eye.IrisSolidAngle` in sr | Establish the normal first. `LeftIrisRight` is the local right endpoint of the left iris. |
| 6a. Closure | Midline ClosedPoint with openness 0 | `Eye.ClosedPlaneAngle` | Exclude imaginary closed points from open eyes. |
| 6b. Neutral lids | UpperLidPeak and LowerLidLow in fully open, straight-ahead views | `Eye.UpperLidPlaneAngle` and `Eye.LowerLidPlaneAngle` | Fix globe and closure. Mark partial-opening or pitched-gaze estimates as inferred. |
| 6c. Follow | Same eye, equal nonzero openness, different known pitch | `Eye.UpperLidFollowRatio` and `Eye.LowerLidFollowRatio` in [0,1] | Freeze neutral angles. Exclude other-eye substitutions, crease, closure, horizontal shifts and camera roll. |
| 6d. Crease | Clearly drawn main crease | `Eye.LidCrease[0/1/2]` | Establish the chord. Freeze the upper angle and follow ratio. Keep input values if the crease is omitted. |

Check `in_frame`, `blocked_by`, image occlusion and openness before each pass. Keep measured `observed`, alignment `register` and held-out `check` points separate. Ignore shadows, eyeliner, makeup and glints.

## Canthi and the 3D distance W

1. The six orbital points describe the bony opening. The medial canthus A attaches independently to the head. `Head.OuterCanthus` supplies reference B₀. Multiply its head-local Z difference from A by `Eye.OuterCanthusDepthRatio`, preserving X and Y, to obtain B*.
2. With socket D and head forward f, `C = D − f·W·Eye.RecessionRatio` and `r = W·Eye.RadiusRatio`. Attach the outer canthus at `B = C + r·unit(B* − C)`. The solver in `loomcast.core.lids` jointly resolves `W = ‖B − A‖`.
3. In `anchors.RightOuterCanthus` or its left counterpart, distinguish `surface_world` (B₀), `reference_world` (B*) and `world` (B). Compare the measured corner to B. `face.openings.Right.chord.width` is W and `span_px` is projected chord length. **Recheck W after changing the skull, either canthus, depth, socket or globe.** Blinks and gaze shifts keep both canthi fixed.
4. `face.openings.*.equator_heights` uses `(P − C)·v / r` for height relative to the equator. The templates give about −0.05 and +0.05. Pixel height differences depend on camera roll.

## Eye position and size

For socket D, unit gaze normal n and head forward f, let ρ be `Eye.RadiusRatio` and ι be `Eye.RecessionRatio`. The iris center is

$$I = C + r n = D + W(\rho n - \iota f).$$

- **Position.** With straight-ahead gaze (`n = f`), center offsets chiefly constrain `Head.EyeSocket[0]` (longitude) and `[1]` (height). Start with a known frontal gaze. If profile or oblique views still show a depth offset, review `Head.EyeSocket[2]` and `Eye.RecessionRatio` in separate passes.
- **Depth.** With D fixed, a profile or oblique view with `n = f` constrains pole protrusion `r − W·ι`. A frontal orthographic view alone cannot determine depth.
- **Size.** Require ρ ≥ 0.5 so the globe spans the opening. Keep its center inside the rear skull. With D fixed, iris center travel under different gaze directions constrains radius `W·ρ`. A frontal iris diameter alone is insufficient.
- **Coupling.** `fit_solve` returns `COUPLING_VIOLATION` if the socket is freed with radius, recession or outer depth. Views with `fit_gaze` enabled do not constrain socket or globe geometry.

## Solve gaze direction

Gaze belongs to the scene of each reference. Set the following in the measurement view or use MCP `fit_gaze` or CLI `loomcast fit gaze`.

- `"fit_gaze": true` solves head-local yaw and pitch for one visible eye at the existing target distance or 25 scene units. With two visible eyes and no fixed distance, the default also fits convergence distance for three degrees of freedom.
- `"fit_gaze": {"distance": 25}` fixes distance and solves yaw and pitch, useful for approximately parallel model-sheet gaze.
- `"fit_gaze": {"vergence": false}` suppresses convergence fitting even with both eyes visible.

`fit_solve` runs `calibrate_gaze` after geometry, outer depth and known-gaze globe calibration. The resulting normal and `pitch_deg` drive iris and lid passes in order. `fit_check` ignores `fit_gaze`.

Initialization intersects the camera back-ray with the current eye. A measurement outside the globe by `px_miss > max(3σ, 3px)` or facing away with `dot(n, fwd) <= 0.02` is rejected. Recheck registration, socket and radius. If the residual still exceeds sigma, check the shared-fixation assumption and globe parameters.

When accepted, copy `gaze_calibration[].after` or `gaze_after` to that view’s `scene.gaze`. Retain `head_angles_deg` and `normals` for review. Leave neutral DNA unchanged.

## Iris normal and solid angle

Each unit normal n points from C toward `gaze.target`. The center is `C + r·n`. With `"gaze": {}`, perspective cameras use the eye-to-camera direction and orthographic cameras use a common viewing direction. Check `face.fixation`.

For `Eye.IrisSolidAngle`, use `0 < Ω < 2π sr`, cone half-angle `α = 2 asin√(Ω/(4π))` and iris radius `r·sin α`. Inspect `normal`, `solid_angle_sr` and `half_angle_rad` in `eyes.spheres.Right.iris` and the left counterpart. See `loomcast.core.eyes` and `loomcast.core.aperture`.

- Opposite-edge vector residuals tolerate translation of the entire iris. Even a precise solid angle can coexist with a misplaced ring. Check each absolute endpoint error and holdout in `views[].points`.
- If horizontal and vertical pairs disagree, recheck the normal and lid occlusion.

## Opening, lids and crease

- The equator and vertical meridian planes pass through C with normals head-up v and same-side temporal u. Both turn with the head. A height plane passes through the transverse diameter with normal `v cos θ − f sin θ`. Its anterior intersection with the meridian is `C + r(f cos θ + v sin θ)`. Projected angles can differ from 90°.
- `edges` follows InnerCanthus → UpperLidPeak → OuterCanthus → LowerLidLow → InnerCanthus. The two nasal segments stay straight even with a fisheye lens. The temporal segments are short spherical arcs. At closure the two pairs coincide and follow becomes zero.
- Require `−90° < L < S < U < 90°`. Prefer fully open frontal views for U and L. Measure follow using one eye at equal openness and different known gaze pitches.
- `Eye.LidCrease = [t,h,q]` starts at fraction t along the actual canthus chord and adds `h·W` up and `q·W` forward in head coordinates. It follows the upper lid. Fit separately from the upper angle and follow ratio.

These definitions describe LoomCast’s deterministic geometry.

## Reproducible synthetic observations

These three `base_female` projections combine frontal, turned and shifted known gaze. Save the following as `.work/eye_measurements.json` or pass `views` and `adjust` to `fit_solve`. These readings test the calculation only.

```json
{
  "views": [
    {
      "size": [960,1200],
      "scene": {
        "version": 1, "model": "portrait", "gaze": {},
        "pose": {"Head":{"position":[0,0,0]},"Neck":{"rotation":[0,0,0]}},
        "camera": {"lens":"orthographic","target":[0,-0.1,0],"extent":1.5}
      },
      "observed": {
        "LeftIrisLeft": [343.8425,552.5574,0.2],
        "LeftIrisRight": [400.0173,552.5574,0.2],
        "RightIrisLeft": [559.9827,552.5574,0.2],
        "RightIrisRight": [616.1575,552.5574,0.2]
      },
      "check": {
        "RightIrisCenter": [588.0701,552.5574]
      }
    },
    {
      "size": [960,1200],
      "scene": {
        "version": 1, "model": "portrait", "gaze": {"target":[0,0,25]},
        "pose": {"Head":{"position":[0,0,0]},"Neck":{"rotation":[0,0,0]}},
        "camera": {"lens":"orthographic","yaw":40,"target":[0,-0.1,0],"extent":1.5}
      },
      "observed": {
        "LeftIrisCenter": [199.3575,552.4237,0.2],
        "RightIrisCenter": [364.2505,552.4237,0.2]
      },
      "check": {
        "RightIrisLeft": [346.0762,552.432],
        "RightIrisRight": [388.9106,552.432]
      }
    },
    {
      "size": [960,1200],
      "scene": {
        "version": 1, "model": "portrait", "gaze": {"target":[5,0,12]},
        "pose": {"Head":{"position":[0,0,0]},"Neck":{"rotation":[0,0,0]}},
        "camera": {"lens":"orthographic","target":[0,-0.1,0],"extent":1.5}
      },
      "observed": {
        "LeftIrisCenter": [404.526,552.2991,0.2],
        "RightIrisCenter": [619.2093,552.297,0.2]
      },
      "check": {
        "RightIrisLeft": [591.3471,552.313]
      }
    }
  ],
  "adjust": {"Eye.RadiusRatio":0.1,"Eye.RecessionRatio":0.08,"Eye.IrisSolidAngle":0.08}
}
```

```powershell
loomcast-cli fit solve .work\eye_measurements.json --dna base_female --out-name eye_review_01
```

The targets are radius ratio 0.610, recession ratio 0.464 and solid angle 0.38785613 sr. Check eight active points and four holdouts. Recheck lid positions with the updated W.

### Solve gaze and iris size together

Use `"fit_gaze": true` for binocular fitting or `"fit_gaze": {"distance": 25}` for one eye or near-parallel gaze. Hold eye position and size fixed, infer `gaze.target`, then fit `Eye.IrisSolidAngle` in the same trial. With paired pitches you can also fit lid follow. This `base_female` simulation targets `gaze.target = [3.5, 0.5, 25]` and `Eye.IrisSolidAngle = 0.44 sr`.

```json
{
  "views": [
    {
      "size": [960, 1200],
      "fit_gaze": {"distance": 25},
      "scene": {
        "version": 1, "model": "portrait", "gaze": {},
        "pose": {"Head":{"position":[0,0,0]},"Neck":{"rotation":[0,0,0]}},
        "camera": {"lens":"orthographic","yaw":18,"target":[0,-0.1,0],"extent":1.5}
      },
      "observed": {
        "RightIrisCenter": [498.0379, 551.0166, 0.2],
        "RightIrisLeft": [473.2083, 551.1245, 0.2],
        "RightIrisRight": [524.6378, 551.1245, 0.2]
      },
      "check": {
        "RightIrisTop": [499.0238, 524.9992]
      }
    }
  ],
  "adjust": {"Eye.IrisSolidAngle": 0.15}
}
```

Review `gaze_calibration[].head_angles_deg`, `normals`, `eye_calibration.fields["Eye.IrisSolidAngle"]` and the residual for held-out `RightIrisTop`.
