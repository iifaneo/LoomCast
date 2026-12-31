# Measure, fit and reproject head and neck DNA

[Quick start](#quick-start) · [Eye passes](#fit-the-globe-and-iris-separately) · [Atlas](#open-the-head-and-neck-atlas) · [Two views](#reproducible-two-view-example) · [Sections](#measure-neck-width-and-depth) · [Hair interval](#estimate-head-height-from-hair-thickness) · [Reports](#read-the-report)

The MCP tools `fit_check`, `fit_solve` and `fit_gaze` and CLI commands `loomcast-cli fit check|solve|gaze` reuse the same geometry kernel. Inspect authorized images, identify [landmarks](landmarks.md) manually and fix registration, pose and camera per view. The tools compare corresponding points, suggest changes to selected DNA components and optionally write overlays for explicitly supplied images. They perform no facial recognition and never edit source DNA or images automatically.

## Quick start

Save UTF-8 JSON. Choose a new `out_name` under the workspace’s `reports/` directory for every run. Existing destinations return `CONFLICT_OR_EXISTS`.

```powershell
# For a source checkout replace loomcast-cli with .\.venv\Scripts\python.exe -X utf8 -m loomcast.cli
loomcast-cli fit check .work\measurements.json --dna base_female --out-name check_01
# Allow an external reference directory and render overlays when image is present.
loomcast-cli fit check .work\measurements.json --dna base_female --out-name check_02 --render-overlay --allow-ref-dir D:\MyRefs
```

The MCP equivalents are `fit_check(dna, views, out_name, render_overlay=False)`, `fit_solve(dna, views, adjust, out_name, render_overlay=False)` and `fit_gaze(dna, views, out_name, distance=None, vergence=None, render_overlay=False)`.

- Each view needs `scene` as a complete object or an allowed JSON path, plus positive integer `size: [width, height]`. Include only authorized images in optional `image`. Relative paths resolve from the measurement file and must stay inside the workspace or an allowed directory. Dimensions after EXIF orientation must match `size`. Preserve originals and prepare working images using recorded uniform scaling.
- Use `"RightOuterCanthus": [x, y, sigma_px]` in `observed`. Larger positive uncertainty reduces influence. Put points already used for camera alignment in `register` and independent holdouts in `check`, both as `[x, y]`. Neither group enters the solve. Select projection names from `anchors`. Reserve node keys such as `Head.OuterCanthus` for adjustments. Use `LeftMouthCorner` or `RightMouthCorner`. For an old ambiguous MouthCorner, choose the side when importing in Calibration. See [section samples](#measure-neck-width-and-depth). Record bounds for hidden or inferred features and avoid invented coordinates or duplicate measurements in a view.
- Optional `crown` uses `outer` for the outer hair point, `inward` for the automatically normalized screen direction and `range_px` for supported thickness bounds. The default is review only. Omit unpaired readings and record why. For a separate hair fit, measure `HairTop` in `observed`.
- **Start with `fit_check`.** It ignores `adjust` and `fit_gaze` and makes no suggestions. With `image` and `render_overlay=True` it still writes overlays. For a trial use `fit_solve` with a fresh name. Each `adjust` key is a current head or neck field with optional zero-based indices. Its value is a positive absolute change limit in native units. `Head.OuterCanthus[0]` uses degrees, `Head.Section[8][3]` selects the ninth row’s half-width and `Eye.IrisSolidAngle` uses sr. Select a few identifiable components of one region. Only three optional current coefficients can start from effective defaults.
- Per-view `fit_gaze` is independent of DNA adjustments. Use `true` for two degrees of freedom with one eye or three with binocular convergence, `{"distance": 25}` for fixed distance or `{"vergence": false}` to disable convergence fitting.

## Fit the globe and iris separately

Use the [six eye passes](eyes.md#six-eye-passes). Each row is an example pass with maximum changes. Set bounds from actual reading precision. See [synthetic observations](eyes.md#reproducible-synthetic-observations) for complete input.

| Example adjustment | Observed points | Conditions |
|---|---|---|
| `{"Head.OuterCanthus[1]":0.02}` | Visible outer corners | Measure the attached point. Fix globe, depth and gaze. |
| `{"Eye.OuterCanthusDepthRatio":0.2}` | Same-side oblique outer canthus | Fix corner references, socket and globe. Recheck W. |
| `{"Head.EyeSocket[0]":2,"Head.EyeSocket[1]":0.02}` | Frontal or oblique iris centers with known gaze | Separate from globe and outer depth. Exclude gaze-solving views. |
| `{"Eye.RadiusRatio":0.1,"Eye.RecessionRatio":0.08}` | Visible iris centers with known gaze | Fix socket. Use at least two independent projections with `fit_gaze` off. |
| Per-view `"fit_gaze": true` or `{"distance": 25}` | Open-eye `LeftIrisCenter` or `RightIrisCenter` | Fit yaw, pitch and optional convergence for `scene.gaze.target`. Keep DNA fixed. |
| `{"Eye.IrisSolidAngle":0.08}` | Opposite visible endpoints of one iris or one endpoint and its measured center | Use the correct gaze normal and sr. |
| `{"Eye.ClosedPlaneAngle":5}` | `RightClosedPoint` or `LeftClosedPoint` on a closed eye | Openness 0. Use degrees. |
| `{"Eye.UpperLidPlaneAngle":6,"Eye.LowerLidPlaneAngle":5}` | Fully open straight-ahead upper peak and lower low point | Fit each height intersection independently. Freeze follow. |
| `{"Eye.UpperLidFollowRatio":0.25,"Eye.LowerLidFollowRatio":0.25}` | Same eye and openness at different known gaze pitches | Independent controls. Continue with one if the other lacks evidence. |
| `{"Eye.LidCrease[0]":0.08,"Eye.LidCrease[1]":0.04}` | Clear main crease | Fix the upper lid angle and follow ratio first. |

The solver proceeds through geometry (including jaw angle, canthi and socket), outer canthus depth, radius and recession from known-gaze views, per-view gaze, iris solid angle, closure, neutral lid angles and follow ratios. Separate socket from globe, depth from canthi/socket/globe, and crease from upper angle/follow. The solver reattaches the outer canthus for each probe. Check `reason` for missing evidence. Legacy lid triplets are read-only. An `adjust` entry cannot add current angles to an old archive.

## Jaw angle and per-view gaze

`Head.JawAngle` uses `[longitude°, section height, normal offset]`. Take height from the front and longitude and protrusion from profile and oblique views. The template derives CheekSplit with `cheek_split = 0.155`. The fitter excludes this estimate with `excluded_before: "Estimated projection"`. The following `base_female` simulation targets `Head.JawAngle = [110.0, -0.63, 0.029]`.

```json
{
  "views": [
    {
      "size": [960, 1200],
      "scene": {
        "version": 1, "model": "portrait", "gaze": {},
        "pose": {"Head":{"position":[0,0,0]},"Neck":{"rotation":[0,0,0]}},
        "camera": {"lens":"orthographic","target":[0,-0.1,0],"extent":1.5}
      },
      "observed": {"RightJawAngle": [678.4233, 783.0103, 0.2]}
    },
    {
      "size": [960, 1200],
      "scene": {
        "version": 1, "model": "portrait", "gaze": {},
        "pose": {"Head":{"position":[0,0,0]},"Neck":{"rotation":[0,0,0]}},
        "camera": {"lens":"orthographic","yaw":90,"target":[0,-0.1,0],"extent":1.5}
      },
      "observed": {"RightJawAngle": [502.0999, 783.0103, 0.2]}
    },
    {
      "size": [960, 1200],
      "scene": {
        "version": 1, "model": "portrait", "gaze": {},
        "pose": {"Head":{"position":[0,0,0]},"Neck":{"rotation":[0,0,0]}},
        "camera": {"lens":"orthographic","yaw":40,"target":[0,-0.1,0],"extent":1.5}
      },
      "check": {"RightJawAngle": [646.2066, 783.0103]}
    }
  ],
  "adjust": {"Head.JawAngle[0]": 8, "Head.JawAngle[1]": 0.04, "Head.JawAngle[2]": 0.02}
}
```

See [gaze direction](eyes.md#solve-gaze-direction) for per-view settings and the combined trial.

## Open the head and neck atlas

Generate a self-contained HTML file under `atlas/`. This uses no images or network. Choose a fresh output name if the file exists.

```powershell
loomcast-cli atlas --out-name head_neck_atlas
loomcast-cli atlas --dna base_female --compare SkyFit --out-name compare_atlas
```

The MCP equivalent is `generate_atlas(dna_primary=None, dna_compare=None, out_name="head_neck_atlas")`.

The default compares `base_female` and `base_male`. Choose Oblique, Profile or RearOblique for the second view. Search for `RightOuterCanthus` or `LeftIrisTop` and use **All landmarks** to isolate one point. Select `Head.Section` or `Neck.Section` to inspect heights. Compare **top section**, **Crown** and **HairTop**. Orange diamonds pair hair and scalp. Guides keep their original colors and show full lines. The atlas does not determine occlusion. Separate coincident points in the selector and check the original image before measuring.

The closed angle selects a separate projection with both eyes closed. Other fields use fully open eyes and zero gaze pitch in orthographic projection. The eye panel reports W on both sides, equator heights, depth, follow and effective defaults. Verify follow in separate shifted-gaze scenes. Legacy archives show their original lid controls and a legacy indicator. Search for ChinBottom or LowestFacePoint to read the outline. Generation checks the landmark table against nodes and derived anchors. Always confirm the actual scene and pose for fitting.

## Reproducible two-view example

Save these synthetic readings as `.work/two_views.json`. Measure frontal canthi and the profile nose tip. Hold out the right outer canthus in profile. The visible hair top stays outside the skull pass. Replace the numbers with current measurements for real use.

```json
{
  "views": [
    {
      "size": [960, 1200],
      "scene": {
        "version": 1, "model": "portrait", "gaze": {},
        "pose": {"Head": {"position": [0,0,0]}, "Neck": {"rotation": [0,0,0]}},
        "camera": {"lens": "orthographic", "target": [0,-0.1,0], "extent": 1.5}
      },
      "observed": {"LeftOuterCanthus": [299,551,1], "RightOuterCanthus": [661,551,1], "HairTop": [480,69,2]},
      "register": {"Glabella": [480,491], "Chin": [480,899]},
      "crown": {"outer": [480,69], "inward": [0,1], "range_px": [50,62]}
    },
    {
      "size": [960, 1200],
      "scene": {
        "version": 1, "model": "portrait", "gaze": {},
        "pose": {"Head": {"position": [0,0,0]}, "Neck": {"rotation": [0,0,0]}},
        "camera": {"lens": "orthographic", "target": [0,-0.1,0], "extent": 1.5, "yaw": 90}
      },
      "observed": {"NoseTip": [57,663,1]},
      "check": {"RightOuterCanthus": [255,551]}
    }
  ],
  "adjust": {"Head.OuterCanthus[0]": 4, "Head.OuterCanthus[1]": 0.025, "Head.NoseTip[2]": 0.08}
}
```

```powershell
loomcast-cli fit solve .work\two_views.json --dna base_female --out-name two_view_01
```

This case intentionally contains an unacceptable corner measurement. The outer longitude reaches its 4° limit with about 6.92 px remaining frontally. Profile holdout error drops from 51.47 to 43.78 px, still too large to adopt. Recheck eye parameters if W changes. HairTop still misses by about 10.65 px while Crown y=124 lies in the expected range 119–131. To try a separate hair pass, change to `"adjust": {"Hair.CrownVolume[1]": 0.05}` and choose a new output name. Accept verified skull changes on a copy before fitting hair on a real character.

For an isolated nose trial, keep only `"adjust": {"Head.NoseTip[2]": 0.08}`. Protrusion changes from `0.237 R` to about `0.278203 R` and the profile nose error drops from 15.15 to 0.44 px. The held-out canthus still misses by 51.47 px. Only the nose is supported.

## Measure neck width and depth

FrontNeck, Suboccipital and NeckRoot lie on the midline. Width needs two skin boundaries at the same height. Check section height in the atlas or matching projection. Fix neck axis, length, position and camera. Read endpoints along the projected section when the camera is rolled. Change semi-axes for consistent errors at several levels. Check an individual row radius for a single discrepancy.

- Use a temporary name such as `NeckSection[2]LeftEnd` in `observed`, `register` or `check`. This is row 2 of `Neck.Section`, using zero-based indices. Both current templates use y=−0.28 at row 2 and y=0.372 at row 3. Verify actual values. Avoid end caps. Keep temporary sample names out of DNA and permanent projection anchors.
- Use a level orthographic view **relative to the neck itself**. In front and rear views use left and right ends (−90°, +90°). In strict profile use front and back (0°, 180°). Left and right follow the neutral front sheet. A turned head can still have a frontal neck. Oblique, pitched and perspective views usually show contours from different longitudes. The solver rejects those direct pairings. Use anatomical measurements and reproject.
- Apply the same rule to bare head sections such as `HeadSection[8]LeftEnd` with a neutral jaw. **The matching skin must be visible.** The model checks simplified occlusion by jaw and ears. Exclude hair, collars, scarves and facial protrusions manually. Use a scalp interval when hair hides the skull.
- With no roll, estimate the lateral semi-axis as `pixel span ÷ (2 × pixels per unit × row half-width)`. Use half-depth in profile for the depth semi-axis. With only one row, hold either the row radius or the corresponding semi-axis fixed because only their product is identifiable. Verify at another height.

This simulation measures width and depth at row 2 and reserves row 3 for review.

```json
{
  "views": [
    {
      "size": [1000,1200],
      "scene": {
        "version": 1, "model": "portrait", "gaze": {},
        "pose": {"Head": {"position": [0,0,0]}, "Neck": {"rotation": [0,0,0]}},
        "camera": {"lens": "orthographic", "target": [0,-0.205,0], "extent": 1.78}
      },
      "observed": {"NeckSection[2]LeftEnd": [380,955.31,1], "NeckSection[2]RightEnd": [620,955.31,1]},
      "check": {"NeckSection[3]LeftEnd": [366,786.96], "NeckSection[3]RightEnd": [634,786.96]}
    },
    {
      "size": [1000,1200],
      "scene": {
        "version": 1, "model": "portrait", "gaze": {},
        "pose": {"Head": {"position": [0,0,0]}, "Neck": {"rotation": [0,0,0]}},
        "camera": {"lens": "orthographic", "target": [0,-0.205,0], "extent": 1.78, "yaw": 90}
      },
      "observed": {"NeckSection[2]FrontEnd": [430,955.31,1], "NeckSection[2]BackEnd": [709,955.31,1]},
      "check": {"NeckSection[3]FrontEnd": [419,786.96], "NeckSection[3]BackEnd": [720,786.96]}
    }
  ],
  "adjust": {"Neck.SemiAxes[0]": 0.035, "Neck.SemiAxes[2]": 0.035}
}
```

The proposed `Neck.SemiAxes` are about `[0.22169, 0.383, 0.23252]`, preserving neck length. All four holdouts at row 3 have residuals below 0.13 px. Actual acceptance thresholds depend on image resolution and measurement confidence.

## Estimate head height from hair thickness

Proceed only if the outer hair point corresponds to the top of the bare cranial axis. Document [thickness evidence](fitting.md#fit-the-bare-skull-before-hair) and freeze pose and framing.

1. Add `basis` and positive `sigma_px` to `crown` in supported views. For example, `"crown": {"outer":[480,69],"inward":[0,1],"range_px":[50,62],"basis":"Inner arc from a close-fitting hairstyle at the same facial scale","sigma_px":6}`. Give weaker evidence larger uncertainty. Omit both fields if uncertain.
2. Select `Head.SemiAxes[1]` explicitly in `adjust` and set its limit. Otherwise the interval is review-only. Add visible stable facial measurements to `observed`. Exclude HairTop and inferred Crown as facial measurements. Freeze `Head.Crown` to avoid `COUPLING_VIOLATION`.
3. The soft constraint uses the shortest distance to the estimated segment. A point on the segment has zero cost anywhere along it. The solver keeps scene center and facial height distribution fixed. For lateral drift, check point identity and view. Compare `crown_before` and `crown` and review the top section, eyes, brows, nose, lips, ear roots and chin bottom. Reject inconsistent changes across views. One view supports an estimate only.

## Read the report

Check inputs and holdouts before suggestions. `report.json` leaves `calibration` unchanged.

| Location | What to check |
|---|---|
| `source`, `calibration`, `node_count`, `views[].scene` and `size` | Input archive, original status, actual node count and per-view scene and pixel size. Retain input files for replay. |
| `adjust` and `errors_px` | Bounds, totals, comparable counts, maximum errors, view and point for `observed`, `register`, `check` and `used`. In `fit_check`, `adjust` is empty and `used` is zero. |
| `eye_calibration.before/after` | Model `angular` or `legacy`. Compare `width`, `ratios`, `lengths`, `solid_angle_sr`, `neutral_angles_deg`, `controls` and `defaulted`. |
| `eye_calibration.fields` and `lid_calibration` | Inspect `fitted`, `status`, `evidence` and skipped reasons. Distinguish point errors from endpoint-vector errors. A fitted value still needs review. |
| `gaze_calibration` and `views[].gaze_after` | Compare target, `head_angles_deg` (yaw and pitch), `distance`, `vergence_fitted`, `normals`, `fixation` and evidence before and after. Save accepted gaze per scene. |
| `views[].canthi_before/canthi` | Compare `surface_world`, `reference_world` and `world` to separate depth adjustment from spherical attachment. |
| `views[].irises_before/irises` and `face_before/face` | Inspect normals, solid angles, `openings`, `fixation`, `ears`, `nostrils` and optional `outline`. |
| `suggested_patches` in service and MCP summaries | Each `{key, expected_before, after}` can be passed to `dna_patch` after visual or reprojection review. |

A changed optional field with `before: null` was absent. `effective_before` is the previous active value. Write `after` only for accepted changes. Keep defaults omitted if evidence is weak or supports the default. Recheck `controls` because changed angles may alter implicit follow ratios.

`errors_px` compares the same points before and after using Euclidean screen distance. Details retain clipped, hidden, incompatible, internal and estimated points with `excluded_before` and `excluded_after`. A null maximum means no comparable points. Neutral lid fitting prioritizes forward fully open intersections and keeps other observations for comparison. Check `eye_calibration.width_changed` and W even with no warnings.

- `changes` contains whole fields. Confirm the copy matches `before` before adopting `after`. `views[].points` records measurements, pixels before and after, `delta_px`, occlusion, `used` and `role`. Check `warnings` for increasing holdout errors, crown drift and `visibility_changed`. An all-`check` view provides independent validation.
- `crown.inward_px` measures projected inward travel from the reference hair top. `outside_range_px` gives the excess beyond the interval. `lateral_px` is signed lateral mismatch. `distance_to_segment_px` is the shortest distance to the estimated segment. `distance_world` is 3D hair thickness. Check all of them.
- `projected_cap`, `projected_root` and `projected_hair` describe the top section center, Crown and HairTop. `cap_to_root_px` measures the first two. `cap_distance_to_segment_px` is an independent check on the section center. Tilt, depth shifts or an open cap may place another point higher.
- Open each `view-1.png` and subsequent overlay when `render_overlay` is enabled with images. Cyan numbered circles identify references. Red squares indicate proposed projections and gray-purple squares model occlusion. For the crown, a cyan square marks observed hair, orange circles mark inferred endpoints, a purple square marks Crown and a blue circle marks the top section center. Sparse marker numbers match report `id`.
- The solver fixes the camera, normalizes residuals by uncertainty, regularizes toward the template and iterates by reprojection. For `limits_reached`, check labels, pose and missing angles before increasing bounds. Freeze weak variables or add evidence. Frontal orthographic views alone cannot determine nose tip +Z protrusion.
- Separate head and neck from `Hair.*`. The solver excludes known occlusions, points outside the frame, some internal points, neck estimates and the view-dependent lowest facial point. Check hair, collars and style differences manually. If holdout errors rise, key visibility changes, shapes distort or evidence is inadequate, reject the suggestion and return to [registration and verification](fitting.md).
