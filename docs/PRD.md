# LoomCast product requirements and design

Design revision 2.2 incorporated the artist review of 2026-12-29. This English edition records the v0.4.4 changes. The migration used `D:\AI-painting` as the reference implementation and `D:\LoomCast` as the destination. Neither absolute path is required at runtime.

**Reading this document.** The roadmap, design targets and original architecture below explain why the project was built this way. The Windows package has used a native resident canvas and an on-demand full editor since 0.4.0. Python interfaces remain available alongside C++ acceleration and incremental export. See the [user guide](../packaging/USER_GUIDE.txt), [development log](DEVLOG.md) and [measured performance](PERFORMANCE.md) for shipping behavior.

**Changes in 0.4.4.** The three guide layers, from back to front, are Perspective, Structure and Planes. The old top marker layer and its three pens have been removed. Every projected landmark remains available for calibration and queries. Choosing a mouth corner highlights that side. An old, unspecified corner needs a side before import. Check and trial summaries include the largest camera registration error. Both interfaces switch between English and Simplified Chinese. Archive and landmark identifiers use English in both languages.

## 1. Overview and scope

### 1.1 Purpose

LoomCast brings the reference project's parametric figure geometry, multi-view fitting, gaze recovery and projection engine into a stand-alone drawing aid. Its central data structure is a Digital Node Archive (DNA) with 223 required fields and three optional controls. Four needs shape the design.

1. **Work across drawing apps.** Artists should be able to take guides into Clip Studio Paint (CSP), Photoshop, Krita, Procreate, SAI2, Figma and other tools that support the appropriate formats.
2. **Keep the reference close.** A single, borderless floating view supports always on top, adjustable opacity, click-through, PureRef-style gestures, a compact heads-up display (HUD) and a drag handle for export.
3. **Keep layers editable.** Applications interpret SVG groups differently. Offer one grouped SVG, three aligned SVGs, a layered RGBA PSD and a PNG or clipboard image.
4. **Let artists and agents take turns.** An agent interprets camera and pose vocabulary, then sends an exact scene through the Model Context Protocol (MCP). The artist adjusts it with gestures or sliders. The design target during interaction is 60 frames per second. The agent can read the latest state before making another change.

### 1.2 Original roadmap

| Milestone | Work proposed |
| --- | --- |
| v0.1 · Core and export | Separate the geometry kernel. Manage, compare and audit DNA. Store presets. Project four models through 14 cameras. Export SVG, split SVG, PSD via Python and PNG. Add stdio MCP, a vocabulary and numerical regression tests against the original kernel. |
| v0.2 · Stage and live link | Deliver the floating Windows trial. Add gestures, HUD, angle and 35 mm equivalent dolly zoom sliders, preset cards, layer visibility, solo and opacity, pen filters, six profiles, settled occlusion and drag-out. Share state via local IPC and the `stage_*` and `preset_*` tools. |
| v0.3 · Fitting and release preparation | Add multi-view fitting, `fit_gaze`, reference registration and marking, an offline HTML atlas and `uvx` distribution. Prepare licenses, artist guides, original public examples and translated introductions. |
| v0.4 · Proposed sculpting studio | Investigate sliders for eye size, roundness, midface length, cheek fullness, chin shape and apparent age. Experimental single-view point dragging would use strong depth priors in `fitting_service`. This remains a design proposal. |

The current distribution uses a bilingual README, English technical material and nine pens across three layers. Historical versions may refer to older counts.

### 1.3 Boundaries

**Included**

- A read-only catalog with `base_female` and `base_male`, writable workspace copies, validation, optimistic updates, same-camera comparison and field sensitivity audits.
- Single- and multi-view registration, level orthographic sections, hair thickness intervals, attachment of the outer canthus to the globe, two- or three-degree-of-freedom gaze recovery, separate eye and lid fits, reports and diagnostic overlays.
- Portraits with an optional independent neck, hands, half figures and full figures. Fourteen camera presets and custom perspective, orthographic and fisheye cameras. Eight detail groups, independent eye opening and a shared gaze target.
- A floating view with overlay controls, direct manipulation, a reference underlay, a compact HUD and cross-application drag-out.
- Layered or split SVG, layered RGBA PSD, PNG with optional paper, and clipboard export.
- A camera and pose vocabulary, two-way MCP control and optimistic synchronization using `revision`.

**Excluded**

- Host-specific process control, Krita bridge plugins, native fill, KRA editing, stroke playback or a dedicated `plan.json` exporter.
- Production linework, stroke ordering, style rules, preset libraries for painting brushes and pressure sampling or curve fitting.
- Private characters, original reference images, historical artwork and textbook scans.
- Automatic face detection or landmark placement. People or a vision model supply observations and uncertainty estimates to the deterministic geometry engine.

## 2. Users and workflows

### 2.1 Users

| User | Goal | Main controls |
| --- | --- | --- |
| Illustrator or comics artist | Keep a guide next to the drawing or overlay it, rotate the figure and begin drawing with editable layers. | Gestures, HUD and drag-out |
| Agent or vision model | Translate instructions into a scene, read manual changes and request landmarks or a preview. | `stage_*`, `dna_*` and `project_guides` |
| Character designer | Fit a reusable archive, hold out independent evidence and check consistency across views. | Batch fitting, manual marking, `dna_compare` and `dna_audit` |

### 2.2 Collaboration loop

The timings are design targets. Results depend on the machine and scene.

```mermaid
flowchart LR
    NL["Slight low angle, three-quarter face, gaze up and right"] --> MCP["Agent uses vocabulary and stage_set or stage_adjust"]
    MCP --> HUB["StageState increments revision"]
    HUB -- "Target under 50 ms" --> WIN["Floating preview at a target of 60 fps"]
    WIN -- "Rotate, zoom or move a slider" --> HUB
    HUB -- "Read exact values via stage_get" --> MCP
    WIN -- "Drag, Ctrl+E or Ctrl+C" --> EXP["Grouped SVG, split SVG, layered PSD or PNG"]
    EXP --> APPS["CSP, Photoshop, Krita, Procreate, SAI2 or Figma"]
```

### 2.3 End-to-end journeys

**Compose, refine and export**

1. Ask for a three-quarter view of `base_female` from slightly below with a moderately wide lens and both eyes looking toward the camera's upper right.
2. The agent reads `loomcast://presets/camera-vocabulary` and sends a scene to the running canvas with `stage_set`.
3. The artist makes a small pitch correction and opens the jaw slightly with the HUD.
4. Ask the agent to retain the angle, move the camera farther away and hide Planes. It calls `stage_get` for the latest parameters and revision before applying an incremental `stage_adjust`.
5. Drag a three-layer SVG or PSD into a compatible app. Alternatively use `Ctrl+E` for export or `Ctrl+C` for a clipboard image.

**Use a temporary overlay**

1. Position the borderless window with a right drag and enable always on top.
2. Use `Ctrl+wheel` to set opacity to about 35–50%, choose a suitable background and enable click-through.
3. Draw in the underlying program with the mouse or pen. Press the recovery shortcut to regain control of the overlay.

**Fit and validate a character**

1. Copy either template to an independent workspace character.
2. Run `fit_check`, `fit_solve` and `fit_gaze` as needed, or load a reference, align the camera, mark points and run a trial in the calibration panel.
3. Inspect the four groups in `errors_px`, changes to the 3D canthus distance `W`, `limits_reached`, `visibility_changed` and the overlay PNG. Apply accepted values to the copy with `dna_patch` and `expected_before`.

**Compare, audit and identify landmarks**

1. Use `dna_compare` to inspect differences and `shift_px` under the same camera and pose.
2. Run `dna_audit` to perturb fields individually and find any with no measurable effect.
3. Use `generate_atlas` to build a self-contained `atlas.html` for a person or a vision model to identify landmarks offline.

## 3. Source audit and separation

### 3.1 Migration map

Source paths are relative to the original project. Former non-English asset names are described by function. Destination paths below are relative to `src/loomcast/`.

| Source | Destination | Migration and responsibility |
| --- | --- | --- |
| `drawing/space.py` | `core/space.py` | Vectors, matrices, `Rz @ Ry @ Rx`, `Frame`, three `Camera` types, 14 `ANGLES` presets and Liang–Barsky clipping |
| `drawing/solids.py` | `core/solids.py` | Piecewise monotone cubic `Profile` interpolation, rear skull depth blending, occlusion rays, `Jaw` hinge and `lowest_contact` |
| `drawing/construction.py` | `core/construction.py` | `Form` and `Construction` trees. Replace the bridge protocol with `core.validation`. |
| `drawing/models.py` | `core/models.py` | Four-model `Builder` and packaged head guides |
| Head and neck guide JSON | `assets/guides/head_neck.json` | `cheek_split = 0.155`, `eyelid_marks` and `portrait_neck` |
| `drawing/dna.py` | `core/dna.py` | Load and validate archives, convert retired fields in memory, track `Nodes` usage and separate the two libraries. |
| `drawing/node_fields.json` | `assets/schema/node_fields.json` | Field types for 223 required and three optional nodes |
| Female and male template JSON | `assets/dna/base_female.json` and `assets/dna/base_male.json` | Public read-only templates |
| `drawing/lids.py` | `core/lids.py` | Joint solution of outer canthus attachment and `W`, `Opening` planes, lid follow and crease |
| `drawing/eyes.py` | `core/eyes.py` | `EyeStudy`, iris cone solid angle, `fixation` and gaze arrows |
| `drawing/aperture.py` | `core/aperture.py` | `Aperture` visibility and nose bridge occlusion |
| `drawing/neck.py` | `core/neck.py` | `PortraitNeck` tilted sections and sternocleidomastoid intersections |
| `drawing/details.py` | `core/details.py` | Generate and validate eight groups of detail landmarks. |
| `drawing/planes.py` | `core/planes.py` | `ConstructionGuides` for the cranial sphere, side cut, ear block, preauricular and facial planes |
| `drawing/face_metrics.py` | `core/face_metrics.py` | `chord_metrics` and facial `summary` |
| `drawing/projection.py` | `core/projection.py` | `Projector` and a fast interaction path |
| `drawing/guide_pens.json` | `assets/guides/guide_styles.json` | Keep nine colors, widths, opacities, layer assignments and paper. Remove brush, flow, blend, pressure, speed and tilt settings. |
| `drawing/scene.py` | `core/scene.py` | Default poses, `make_scene` and `camera_settings` validation |
| `drawing/audit.py` | `services/audit_service.py` | Per-field perturbations independent of `bridge.layers.LAYOUT` |
| `drawing/compare.py` | `services/compare_service.py` | Same-scene comparison and ranked displacements |
| Fitting skill, `scripts/fit.py` | `services/fitting_service.py` | Separate `fit_check`, `fit_solve`, `fit_gaze` and overlay rendering. |
| Fitting skill, `scripts/atlas.py` | `render/atlas_exporter.py` | Generate one offline HTML file. |
| Fitting skill, `assets/atlas.html` | `assets/atlas/atlas.html` | Atlas interface template |
| Fitting skill, `references/landmarks.md` | `assets/atlas/landmarks.md` | Structured point definitions |

### 3.2 Module boundaries

1. The shared utilities `keys`, `label`, `number`, `slug`, `child`, `read_json` and `write_json` belong in `core/validation.py`. No bridge installation is needed.
2. Drawing apps consume the standard output files `guides.svg`, `layers/*.svg`, `guides.psd` and `guides.png`.
3. `core/guide_styles.py` describes three layers and nine pens independently of host brush engines.
4. The core and services have no Qt dependency. A headless CLI or MCP server can run without a GUI. The interactive editor uses PySide6 Essentials.

In `aperture.py` and `planes.py`, “bridge” in names such as `bridge_occluded` refers to the nose.

### 3.3 Material left in the source project

- `bridge/`, including the Krita worker, plugin, paint bucket, region probes and player.
- `styles/`, `brushes/` and `pressure/`.
- The original `drawing/` modules for hands drawn by stroke, linework, pressure, styles, project tools and workflows. The design borrows the concepts of `compile_plan` and a SHA-256 `fingerprint`.
- All private archives, references, prior artwork and textbook PDFs.

## 4. Functional specifications

### 4.1 Digital Node Archive v1

A shortened example shows the envelope. A real archive contains the complete node set.

```json
{
  "format": "Digital Node Archive",
  "version": 1,
  "detail_version": 1,
  "character": "base_female",
  "description": "Starting nodes based on the female head, skeleton and hand plates by Andrew Loomis.",
  "calibration": "uncalibrated",
  "references": ["Andrew Loomis, Drawing the Head and Hands"],
  "nodes": {"Center": [0, 0, 0], "Head.SemiAxes": [0.351, 0.495, 0.438]}
}
```

Each built-in archive contains **226 nodes**. The three optional fields are `Eye.OuterCanthusDepthRatio`, `Eye.UpperLidFollowRatio` and `Eye.LowerLidFollowRatio`. A portrait with a neck reads 92 required and three optional fields. Five of these 95 are shared read-only values — `Torso.SectionRing`, `Ribcage.SemiAxes`, `Ribcage.NeckNotch`, `Ribcage.SternalNotch` and `Center`. Allowed calibration states are `uncalibrated` and `calibrated`. Calibrated characters require a nonempty list of sources.

#### Coordinates and parameter types

Local axes are right-handed. X points right, Y up and Z forward. Column vectors use `Rz @ Ry @ Rx`. Symmetric nodes store the reference side only. The builder derives `Mirror.<key>` during assembly and omits it from the file.

| Type | Values and units |
| --- | --- |
| Box | `[u, v, w] → [a·u, b·v, c·w]` for the owning form's semi-axes `[a, b, c]`. |
| Frontal | `[0, y, k]` starts at longitude 0° and height `y` on the head. Add `k·R` along local +Z, where `R = Head.SemiAxes[1] × (Head.Crown[1] - Head.CranialCenter[1])`. |
| Surface | `[longitude°, y, d]` uses 0° forward, +90° right and ±180° behind. Height lies in `[-1, 1]`. The outward normal offset `d` is in scene units. |
| Ear surface | `[longitude°, latitude°, d]` uses ellipsoid latitudes in `[-90°, 90°]` and a normal offset. |
| Crease | For `Eye.LidCrease`, `[t, h, q]` samples the actual canthus chord at `0 < t < 1` and adds `h·W` up and `q·W` forward. It follows the upper lid as gaze changes. |
| Angle | A constant-height plane relative to the eye equator. Positive angles point toward the top of the head. |
| Solid angle | `Eye.IrisSolidAngle` is the solid angle Ω of a cone in steradians. `Ω = 2π(1 - cos α)`. |
| Chord | `[t, dy, dz]` interpolates two endpoints at `0 ≤ t ≤ 1` and adds `[0, b·dy, c·dz]` in head space. |
| Offset | `[dx, dy, dz]` adds head-local `[a·dx, b·dy, c·dz]` at the specified anchor. |
| Ratio | A dimensionless multiplier of a reference length such as `W`, section depth or the uncut lateral radius. |
| Control | Outer canthus depth and the two lid follow ratios each lie in `[0, 1]`. |

#### Geometric constraints

- Every component in `.SemiAxes` and `Head.CranialWidthDepth` must be positive.
- Section rows use `[y, x0, z0, rx, rz]` with strictly increasing `y` from −1 to 1. Internal radii are positive. End radii may be zero.
- Require `Head.RearDepthRatio > 0`, `0 < Head.SideCut < 1` and `-1 ≤ Head.JawAngle[1] ≤ 1`. Both `Finger.JointHeight` and `Finger.DistalJointHeight` lie in `(-1, 1)`.
- Require `Eye.RadiusRatio ≥ 0.5`, `Eye.RecessionRatio > 0`, `0 < Eye.IrisSolidAngle < 2π` and `0 < Eye.LidCrease[0] < 1`. The globe center must stay within the rear skull profile.
- The lower, closed and upper planes obey `-90° < L < S < U < 90°`. Missing outer canthus depth defaults to 1. Upper and lower follow ratios default to `(U - S) / (U - L)` and `(S - L) / (U - L)`.

#### Older files and workspace isolation

Translate known legacy identifiers only in schema fields. Reject collisions between an alias and its canonical key. Preserve the user's own names, paths, notes and references. During import, remove retired `Head.JawCorner` and `Head.JawBase` from the working copy. Convert the retired `Eye.IrisRadiusRatio` using `Ω = 4π · sin²(0.5 · asin(iris / r))` and discard obsolete pupil values during conversion. Old eyelid triplets remain readable for projection.

Attempts to edit a template return `READONLY_BUILTIN`. Store copies under `<workspace>/dna/` with `dna_copy` and protect explicit writes through `dna_patch` with `expected_before`.

### 4.2 Multi-view fitting

#### Inputs and sampling

Each view has `size` and `scene`. An optional authorized `image` must match the declared dimensions after EXIF orientation. Supply measured `observed` points as `[x, y, sigma]` with positive uncertainty, and camera `register` points and held-out `check` points as `[x, y]`. Optional `crown` data includes `outer`, `inward` and `range_px`, with optional `basis` and `sigma_px`. Optional `fit_gaze` accepts a boolean or an object with `distance` and `vergence` options. Global `adjust` maps each indexed field to its maximum absolute change in the field's own units.

Level orthographic views allow sparse samples such as `HeadSection[3]LeftEnd` or `NeckSection[2]FrontEnd`. The four directions are Left, Right, Front and Back. Head sections require a neutral jaw.

Exclude points that are outside the frame, obstructed, internal, inconsistent with eye opening or inappropriate for the current hair or skull pass. Exclude `HeadMetrics` and inferred landmarks, including `CheekSplit` derived at 0.155 and neck muscle intersections. Internal examples include scalp roots, globe centers, jaw pivots, sockets, ear roots, `Crown`, `CranialCenter`, `SkullBase`, `HeadRoot`, `NeckRoot`, `Occiput`, `OcciputBase`, `RearCrown`, the lateral crown and skull points behind the ear.

#### Six ordered stages

```mermaid
flowchart TD
    A["1 · Geometry with bounds, template prior, SVD and crown interval"] --> B["2 · Outer canthus depth from an oblique view"]
    B --> C["3 · Globe radius and recession from known gaze"]
    C --> D["4 · Recover per-view gaze from inverse rays"]
    D --> E["5 · Iris solid angle from edge vectors"]
    E --> F["6 · Closed plane, neutral lid planes and follow ratios"]
```

`bounded_fit` normalizes changes to `[-1, 1]` and performs up to eight damped Gauss–Newton steps with backtracking. It solves `(JᵀJ + I)Δx = -Jᵀr - x`. A singular value below `1e-6 × max(1, σ_max)` triggers `ILL_CONDITIONED_FIT` in the general case. Specialized lid and eye depth checks use a threshold of 1.0.

`calibrate_gaze` initializes from inverse rays for perspective, orthographic and fisheye cameras. Reject an iris center that misses the outline by more than `max(3σ, 3 px)` or faces away with `dot(n, fwd) ≤ 0.02`. Use at most 15 damped iterations. One eye or a fixed distance gives yaw and pitch. Two eyes normally add convergence. Keep the resulting `gaze_after` specific to that view. For the iris pass, use translation-invariant vectors between opposite edges and check horizontal and vertical agreement.

#### Seven coupling safeguards

Invalid combinations return `COUPLING_VIOLATION`.

1. Fit the bare head and `Hair.*` in separate passes.
2. When using a crown interval for `Head.SemiAxes[1]`, hold `Head.Crown` fixed.
3. Hold `Head.EyeSocket` fixed while solving `Eye.RadiusRatio` or `Eye.RecessionRatio`.
4. For `Eye.OuterCanthusDepthRatio`, freeze `Head.OuterCanthus`, `Head.InnerCanthus`, `Head.EyeSocket`, `Eye.RadiusRatio` and `Eye.RecessionRatio`.
5. Separate each lid's follow ratio from its neutral plane angle.
6. Separate `Eye.LidCrease` from `Eye.UpperLidPlaneAngle` and `Eye.UpperLidFollowRatio`.
7. Exclude views with `fit_gaze` enabled from the socket, radius and recession solves.

#### Reports and calibration

A trial leaves the archive untouched. `report.json` records `changes`, four groups of `errors_px`, `eye_calibration`, `lid_calibration`, `gaze_calibration`, `warnings`, `limits_reached` and `visibility_changed`. Optional diagnostic PNGs distinguish reference circles in cyan, projected squares in red or muted violet, and four colors for crown thickness.

In calibration mode, load a reference under the guides, align the camera, mark pixels and uncertainty, then preview a trial. Review the comparison and registration errors before saving to a workspace copy. The [synthetic example](examples/synthetic_character_calibration/README.md) exercises all three passes of a character fitting session.

### 4.3 Construction and projection

The four model IDs are `portrait` with optional `Neck`, `hand` with `ThumbMetacarpal` opposition, `half_body` and `full_body`. The eight `detail_marks` groups remain metadata. Portraits and figures accept `Eyelids`, `Lips`, `NoseAndEar` and `HairVolume`. Hands and figures accept `Nails` and `FingerPad`. `Toes` is for full figures and `GarmentEdges` for both figure models.

`expression` controls independent eye opening in `[0, 1]`. Omit `gaze` to look straight ahead, use `{}` for camera-directed gaze or specify a world-space `{"target": [x, y, z]}`. Head measurements include `ChinBottom` and `LowestFacePoint`.

#### Cameras

Presets allow overrides of `target`, `extent`, `yaw`, `pitch`, `roll`, `fov` and `distance` as applicable. Custom cameras can use any of the three projection types.

| Lens | Projection | Yaw (°) | Pitch (°) | Vertical FOV (°) |
| --- | --- | ---: | ---: | ---: |
| `one_point` | perspective | 0 | 0 | 34 |
| `two_point` | perspective | 32 | 0 | 34 |
| `three_point` | perspective | 32 | 25 | 34 |
| `high_angle` | perspective | 0 | 40 | 34 |
| `low_angle` | perspective | 0 | -32 | 34 |
| `birds_eye` | perspective | 25 | 68 | 34 |
| `worms_eye` | perspective | 30 | -60 | 34 |
| `orthographic` | orthographic | 0 | 0 | — |
| `isometric` | orthographic | 45 | 35.2644 | — |
| `fisheye` | fisheye | 0 | 0 | 118 |
| `wide` | perspective | 17 | 12 | 78 |
| `telephoto` | perspective | 16 | 0 | 16 |
| `top_down` | perspective | 0 | 90 | 34 |
| `bottom_up` | perspective | 0 | -90 | 34 |

#### Occlusion and pen defaults

| Mode | Rendering | Use |
| --- | --- | --- |
| `full` | All lines in their normal colors and opacities. Default for interaction. | Construction and motion |
| `dim_occluded` | Occluded segments at 28% of normal opacity, within the 25–30% design range. | Sketching with depth cues |
| `visible_only` | Omit hidden segments. | Inspecting profiles, eye shapes and silhouettes |

Use `obstructed()` and existing eye and nose bridge tests when the view settles. Apply the selected mode to SVG, PSD and PNG exports. Start verification with portraits and eyes.

| Layer | Pen | Color | Width (px) | Opacity | Purpose |
| --- | --- | --- | ---: | ---: | --- |
| Perspective | `Perspective` | `#986021` | 2.2 | 0.42 | Horizon and reference axes |
| Structure | `Guides` | `#2056CC` | 2.7 | 0.64 | Major axes, skull, ears, neck and muscle lines |
| Structure | `Section` | `#00897B` | 2.5 | 0.63 | Side cut, eye and nose rings, torso and neck sections |
| Structure | `BackLines` | `#78828E` | 2.1 | 0.32 | Occipital and jaw braces, globe sections |
| Structure | `BonePoints` | `#DC5413` | 3.0 | 0.69 | Ear blocks and skeletal references |
| Structure | `EyeGrid` | `#4286A1` | 2.1 | 0.54 | Eye equator, vertical midline and height arcs |
| Structure | `IrisCap` | `#2459AD` | 2.5 | 0.76 | Iris ring, visual axes and arrows |
| Structure | `EyeOpening` | `#DB9D00` | 3.1 | 0.83 | Eye aperture, inner lines and outer arcs |
| Planes | `Planes` | `#873ABB` | 2.6 | 0.57 | Preauricular, cheek and facial plane changes |

### 4.4 Floating reference window

#### View and gestures

Keep the single view uncluttered. The original design uses a resizable borderless window with gentle edge snapping, a dark floating HUD and no permanent title bar, menu or sidebar. Support transparent, white, neutral gray and checkerboard backgrounds. Remember window position, size, topmost state and canvas settings. Recover from click-through using the registered shortcut. Disable click-through when a safe way back is unavailable.

The overlay is useful for temporary comparisons. It moves independently of the host document. Import the layers for a long drawing session so that they follow zoom, rotation, mirroring and panning.

| Input | Action |
| --- | --- |
| Left drag | Orbit with yaw and pitch |
| Shift + left drag or middle drag | Pan the camera target |
| Alt + left drag | Roll the camera |
| Wheel | Change framing extent or dolly distance |
| Right drag | Move the window |
| Ctrl + wheel | Set window opacity from 20% to 100% |
| 1, 2, 3 | Toggle Perspective, Structure, Planes respectively. Key 4 is unused. |
| Tab | Show or hide Controls. The HUD design also allows access from the edge. |
| Ctrl+C | Copy the image with transparency |
| Ctrl+E | Show the export bar |
| Ctrl+Shift+T | Toggle always on top |
| Ctrl+Shift+O | Enter or leave click-through |
| Ctrl+Shift+C | Toggle reference calibration |
| Ctrl+Shift+L | Switch interface language without changing the scene |
| R | Restore the latest reset point or preset |

The language button shows the other language. On first use, Chinese system locales select Simplified Chinese and other locales select English. Store the explicit choice per workspace. Keep canonical IDs separate from displayed strings so that a language change preserves point selection, measurements, edits and pending results.

#### Character and camera controls

The HUD offers both templates, user archives and the four models. Yaw and roll span ±180° and pitch spans ±90°. A perspective view pairs a vertical field of view with a 35 mm equivalent focal length from 12 to 200 mm. Given a 24 mm sensor height, `f_35mm = 12 / tan(fov_y / 2)` with radians in the trigonometric function.

| Focal length | Approximate vertical FOV | Visual effect |
| ---: | ---: | --- |
| 16 mm | 74° | Strong foreshortening |
| 24 mm | 53° | Dynamic wide shot |
| 35 mm | 38° | Slight exaggeration |
| 50 mm | 27° | Natural perspective |
| 85 mm | 16° | Gentle portrait perspective |
| 135 mm | 10° | Compressed depth |

Fisheye extends to 180°. Orthographic mode uses extent in place of focal length. Subject size is locked by default. Changing focal length then changes camera distance using `distance = extent / (2 × tan(fov / 2))`. Compare 16 mm with 135 mm at nearly constant framing. Unlock to zoom from a fixed camera position.

Precision controls include Shift-drag at 0.1× sensitivity, numeric entry and a right-click reset. The original design also calls for double-click entry and title reset. The interaction target is 60 fps.

#### Presets and display filters

Save a name, optional note and generated thumbnail under `<workspace>/presets/`. Offer application, update, rename, deletion, favorites and filtering through the HUD and `preset_*` tools.

- `camera_only` captures the camera type, angles, focal length or FOV, extent and target.
- `camera_and_pose` also captures head, neck, jaw and limb poses, eye opening, gaze and detail metadata.
- `full` includes the selected DNA and display settings, including layer visibility and opacity.

Each guide layer has an eye switch and 0–100% opacity. Alt-click to isolate a layer and repeat to restore the previous selection. The pen controls filter strokes within the three layers. Global width ranges from 0.5× to 2.5×. Select an occlusion mode separately.

| Profile | Pens retained | Intended use |
| --- | --- | --- |
| `minimal_sketch` | Guides | Start with the main axes |
| `head_planes` | Section, Planes, BackLines, Guides | Study head orientation and light transitions |
| `eye_study` | EyeGrid, IrisCap, EyeOpening | Inspect the globe, iris and lids |
| `landmarks_only` | BonePoints | Check bony transitions, eye sockets, nose and muzzle |
| `perspective_grid` | Perspective, Guides, Section | Compare foreshortening and compression |
| `full_structure` | All nine pens | Default view, anatomy and audits |

Honor filters, occlusion and opacity in exported files. The SVG design allows omitted hidden content or `display="none"` and uses group opacity for visible layers. PSD stores layer visibility and opacity as a byte from 0 to 255. PNG composites the same selection.

The pose panel covers head and neck rotation, jaw opening, each eye's openness and gaze straight ahead, at the camera or at a custom target. The corner drag handle remembers the preferred export format.

#### Interaction and settling

The original Qt design draws antialiased polylines with `QPainter` during drags, skipping expensive visibility rays and redundant simplification. The frame target is under 16 ms. After 120 ms at rest, run a precise projection, refresh `positions`, the `face` summary and requested visibility diagnostics, and publish the final state without flicker. The Windows canvas has its own native drawing path.

### 4.5 Interchange with drawing apps

Different importers handle SVG groups differently. Provide four complementary paths.

**Grouped SVG.** `guides.svg` uses the SVG 1.1 and Inkscape conventions. Name the groups Perspective, Structure and Planes. Keep the part and pen metadata on each vector object. An illustrative fragment follows.

```xml
<g id="Perspective" inkscape:groupmode="layer" inkscape:label="Perspective" opacity="1.0">
  <polyline points="0,30 120,30" fill="none" stroke="#986021" stroke-width="2.2"
            stroke-opacity="0.42" stroke-linecap="round" stroke-linejoin="round"
            data-part="Horizon" data-pen="Perspective" />
</g>
```

**Split SVG.** `layers/01-Perspective.svg`, `layers/02-Structure.svg` and `layers/03-Planes.svg` share identical dimensions and viewBox. Import separately to retain independent vector editing when a host merges SVG groups.

**Layered PSD.** `guides.psd` has 8-bit RGB color, per-layer alpha and PackBits RLE compression. Keep all three named guide layers independently editable at the chosen output scale, including 1× or 2×. Optional paper adds a background below them. The Python implementation uses NumPy and Pillow and runs without Photoshop.

**PNG and clipboard.** `guides.png` supports a transparent or paper background. The preview design includes 2× supersampling, `box` and `zoom` inspection and optional numbered legends. `Ctrl+C` copies an image, with PNG and DIB as the preferred Windows formats.

#### Compatibility

Opening a file and dropping it into an existing document can produce different structures. Only the marked Krita open-file behavior has been confirmed. The other entries are test expectations. Record the app version with each result.

| App | Suggested format | Open or import as a new document | Drop into an existing document |
| --- | --- | --- | --- |
| CSP | Split SVG or PSD | One vector layer per SVG, or three raster layers in PSD | Test three independent vectors. A single SVG may merge. |
| Photoshop | PSD | Three named transparent layers | May become a single smart object with layers inside |
| Krita 5.3.4.1 | PSD or SVG | **Verified** three transparent guide layers, optional fourth paper layer, or one vector layer with three named SVG groups | Pending |
| Procreate | PSD via cloud storage or AirDrop | Expect three named transparent layers | Desktop workflow does not apply |
| SAI2 and MediBang | PSD | Expect three named transparent layers | Version-specific check pending |
| Illustrator, Affinity, Inkscape and Figma | Grouped SVG | Expect editable vectors in three named groups or layers | Check preservation of group IDs in Figma |

The HUD or corner drag handle passes temporary file URLs to the operating system. The Qt path uses `QDrag`. Let the user choose grouped SVG, split SVG, layered PSD or transparent PNG.

### 4.6 Agent and artist synchronization

An MCP client interprets natural language with the read-only `loomcast://presets/camera-vocabulary` resource. Examples give the agent a starting point for a precise scene.

- Front, slight turn, three-quarter, profile and rear oblique correspond to yaw 0°, 15°, 32–38°, 90° and 145°.
- Level, slightly above, high angle, slightly below, low angle and worm's eye correspond to pitch 0°, 15°, 40°, −12° to −18°, −32° and −60°.
- Portrait compression uses `telephoto` at 16–24°. Standard framing uses 34–45°, dramatic perspective uses `wide` at 70–90° and extreme distortion uses `fisheye` at 110–130°. Use `orthographic` for undistorted turnarounds.
- Map a face close-up, bust, half figure or full figure to the model and extent.
- A slightly open mouth suggests 8–14° on the first jaw rotation component. Closed and half-open eyes use 0 and 0.5. Camera gaze uses `{}`. For up-left or up-right, supply a world-space `gaze.target`.

Send a full scene with `stage_set`. Before a relative change such as raising the camera 8° or widening the lens, read `stage_get` and request `stage_adjust`. The shared `StageState` includes a monotonic `revision`, `source`, DNA, scene, size, visibility, opacity, stroke scale, export preset and update timestamp. Sources include `ui`, `mcp` and `preset`.

Pass `expected_revision` to protect a manual adjustment made since the previous read. A stale request returns `CONFLICT_OR_EXISTS` with `details.current_state`. With no live canvas, use the configured launch behavior of `stage_set` or run `project_guides` headlessly.

## 5. MCP interface

### 5.1 Transport and configuration

Use stdio by default with clients such as Antigravity, Claude Desktop, Cursor or Codex. The optional Streamable HTTP endpoint binds to `127.0.0.1` with token authentication.

- `--workspace <path>` or `LOOMCAST_WORKSPACE` selects the writable root.
- Repeat `--allow-ref-dir <path>` to authorize external reference directories for reading.
- `--stage-ipc` or `LOOMCAST_STAGE_IPC` selects the local session descriptor for a running stage.

### 5.2 Tools

The 23 tools fall into six groups. Store large IR, SVG, PSD and PNG files on disk. Return summaries, paths and hashes so that clients can request specific nodes, landmarks or crops when needed. A question mark marks an optional argument. The server's tool schemas give the exact types and defaults.

| Tool | Effect | Arguments | Result |
| --- | --- | --- | --- |
| `stage_get` | Read | `include_landmarks?` | Revision, character, scene, size, subject lock, filters, opacity, occlusion, width, source and optional landmarks |
| `stage_set` | Change stage | `dna?, scene?, size?, lock_subject_size?, view_profile?, layer_visibility?, pen_visibility?, layer_opacity?, occlusion_mode?, stroke_scale?, expected_revision?, auto_launch?` | Updated revision and scene, with a target under 50 ms for a live refresh |
| `stage_adjust` | Change stage | `delta, expected_revision?` | Relative change to the latest stage state |
| `stage_export` | Write | `formats?, out_name?, scale?, transparent?, copy_to_clipboard?` | Files, layer information, hashes and clipboard status for the current display |
| `preset_list` | Read | `scope?, pinned_only?` | Names, scopes, thumbnails, pin state and settings |
| `preset_save` | Write | `name, scope, data?, overwrite?, description?, pinned?, source?` | Preset and thumbnail from the live stage or supplied scene |
| `preset_apply` | Change stage | `name, expected_revision?` | Updated revision and state |
| `preset_delete` | Delete | `name` | Removal of a workspace preset and thumbnail |
| `dna_list` | Read | `source?` | Names, sources, calibration, counts and descriptions for all, built-in or workspace archives |
| `dna_get` | Read | `name, prefix?, keys?` | Metadata and selected nodes |
| `dna_validate` | Read | `name?` or `data?` | Validity, field count, compatibility notes and constraint errors |
| `dna_copy` | Write | `source, dest, description?` | New uncalibrated copy and path |
| `dna_patch` | Write | `name, changes, calibration?, references?, description?` | Atomic update after validation. Each change includes `key`, `expected_before` and `after`. |
| `dna_compare` | Read | `dna_a, dna_b, scene, size, parts?, lens?` | Node differences and anchors sorted by `shift_px` |
| `dna_audit` | Read | `name, include_details?, models?` | Progress, `counts`, `by_model`, `no_guide_change` and `unverified` |
| `scene_init` | Optional write | `model, lens, width?, height?, output_path?` | A valid default scene |
| `project_guides` | Write | `dna, scene, size, name, formats?, view_profile?, pen_visibility?, layer_visibility?, layer_opacity?, stroke_scale?, occlusion_mode?, measure_visibility?, lens_override?, scale?, transparent?` | Output directory, files, `projection_hash`, counts and geometry |
| `query_landmarks` | Read | `projection_dir, parts?, groups?, in_frame_only?, include_paths?` | Filtered anchor coordinates, depth, obstruction and optional path data |
| `render_guide_preview` | Image or file | `projection_dir, layers?, view_profile?, pen_visibility?, transparent?, box?, zoom?, show_labels?, show_legend?, inline_image?, out_name?` | PNG path or inline MCP image content |
| `fit_check` | Report | `dna, views, out_name, render_overlay?` | Four error groups, exclusions and crown checks. Ignores adjustments and gaze recovery. |
| `fit_solve` | Report | `dna, views, adjust, out_name, render_overlay?` | Six-stage suggestions, errors and eye, lid and gaze reports. DNA stays unchanged. |
| `fit_gaze` | Report | `dna, views, out_name, distance?, vergence?, render_overlay?` | Per-view target and iris normals with fixed globes |
| `generate_atlas` | Write | `dna_primary?, dna_compare?, out_name?` | Offline HTML atlas and coverage summary |

Choose `svg_layered`, `svg_split`, `psd`, `png` or `ir` as appropriate. Set the image size as `[width, height]`. Preview selection uses a `[x, y, width, height]` box and optional magnification.

A `stage_adjust` delta can select a character, model or lens, adjust orbit, FOV, focal length, subject lock, extent, camera distance or target, rotate head or neck, open the jaw or eyes, control gaze, select details, hide or show layers, filter pens and change display settings. For example, after reading revision 7, request this adjustment.

```json
{
  "expected_revision": 7,
  "delta": {
    "pitch": -6.0,
    "yaw": 8.0,
    "fov": 12.0,
    "jaw_angle": 10.0,
    "gaze_offset": [1.5, 0.8, 0.0],
    "hide_layers": ["Planes"]
  }
}
```

### 5.3 Resources

The original nine entries now include four additional fitting references. The first eight entries serve `application/json` and the five guides serve `text/markdown`.

| URI | Contents |
| --- | --- |
| `loomcast://presets/camera-vocabulary` | Camera descriptions, angles, focal lengths, framing and expressions |
| `loomcast://presets/user` | Saved presets |
| `loomcast://dna/catalog` | Built-in and workspace archives |
| `loomcast://dna/{name}` | Full DNA by name |
| `loomcast://schema/node-fields` | Types for 223 required and three optional nodes |
| `loomcast://presets/lenses` | Fourteen cameras and their settings |
| `loomcast://presets/models` | Four models, available detail groups and framing |
| `loomcast://presets/guide-styles` | Three layers, nine colors, widths and opacities |
| `loomcast://guides/head-neck-spec` | Point definitions and units |
| `loomcast://guides/fitting-workflow` | Fitting sequence and safeguards |
| `loomcast://guides/fitting-methodology` | Registration, crown, jaw and acceptance criteria |
| `loomcast://guides/eye-fitting` | Canthus distance, gaze and lid passes |
| `loomcast://guides/measurements-and-reports` | Section samples, intervals, overlays and report fields |

### 5.4 Prompt templates

| Prompt | Arguments | Purpose |
| --- | --- | --- |
| `nl_to_camera_stage` | `description, character?, preserve_current?` | Translate a camera, expression, gaze or named preset into a stage update or preset application. |
| `calibrate_head_neck_workflow` | `character, view_count?, has_side_view?` | Guide a six-stage fit with seven safeguards. |
| `create_character_guides` | `character?, model?, lens?, purpose?` | Export layers headlessly and inspect a crop. |
| `audit_dna_change` | `before_dna, after_dna, focus_parts?` | Compare archives, recheck held-out views and audit changes. |

### 5.5 Structured errors

Errors carry `isError: true` and a payload with `code`, `message`, `hint` and `details`.

| Code | Cause | Recovery |
| --- | --- | --- |
| `VALIDATION_ERROR` | Missing, mistyped, out-of-range or unordered values, invalid camera or export settings | Inspect `details` and correct the input. |
| `COUPLING_VIOLATION` | A fitting safeguard failed | Split adjustments or exclude gaze-solving views. |
| `ILL_CONDITIONED_FIT` | Weak singular value, insufficient views or an invalid trial | Add an independent angle, freeze weak variables or narrow bounds. |
| `CONFLICT_OR_EXISTS` | Existing output or stale `expected_before` or `expected_revision` | Choose a new output or read the current values before retrying. |
| `READONLY_BUILTIN` | Attempt to write a template | Use `dna_copy` first. |
| `SANDBOX_VIOLATION` | Path outside the authorized directories | Use the workspace or authorize a read-only reference folder. |

## 6. Architecture

### 6.1 Desktop framework choice

The original editor design chose PySide6 and Qt 6 for a single floating view with compact, dark controls. The team also evaluated a web view with a Python sidecar. This comparison describes that design review. The current Windows package adds a native C++ canvas alongside the Qt editor.

| Requirement | PySide6 and Qt 6 | Tauri with a Python sidecar |
| --- | --- | --- |
| Borderless, topmost and translucent windows | `FramelessWindowHint`, `WindowStaysOnTopHint` and `windowOpacity` | Additional WebView2 transparency and Win32 integration |
| Click-through | `WindowTransparentForInput` | A custom platform input path |
| Drag files into desktop apps | `QDrag` and `QMimeData.setUrls` | Additional handling to deliver local files |
| Rapid vector updates | `QPainter` can consume polylines in the same process | Requires interprocess geometry transfer or separate canvas rendering |
| Maintenance | Python editor and geometry share a toolchain | Rust, TypeScript and Python tooling |

### 6.2 Processes and communication

```mermaid
flowchart TB
    subgraph External["Clients and drawing apps"]
        Agent["AI agent or vision model"]
        Artist["Mouse or stylus"]
        Host["CSP, Photoshop, Krita, Procreate, Figma"]
    end
    subgraph Desktop["Desktop stage"]
        Canvas["Floating canvas and Qt editor"]
        HUD["Controls and drag handle"]
        IPC["Token-authenticated loopback IPC"]
        State["StageState and revision"]
    end
    subgraph Server["loomcast mcp"]
        MCP["23 tools, 13 resource entries, 4 prompts"]
        Client["Stage IPC client"]
    end
    subgraph Kernel["Shared interfaces"]
        Services["DNA, projection, presets, fitting, comparison, audit, atlas"]
        Core["Validation, solids, models, eyes, lids and projection"]
        Render["SVG, PSD, PNG, overlays and HTML"]
    end
    Agent --> MCP
    MCP --> Services
    MCP --> Client
    Client -- "Read, set, adjust or export" --> IPC
    IPC <--> State
    Artist <--> Canvas
    Artist <--> HUD
    Canvas <--> State
    HUD <--> State
    Canvas --> Core
    HUD --> Render
    Services --> Core
    Services --> Render
    Render -- "File import" --> Host
    HUD -- "Drag files" --> Host
```

### 6.3 Source directory map

```text
LoomCast/
├── pyproject.toml                 Package metadata and dependencies
├── README.md                     English and Simplified Chinese
├── docs/                         Design, history, performance and examples
├── .agents/skills/                English fitting skill
├── native/                       C++ stage and compiled extensions
├── packaging/                    Build, smoke tests and distribution
├── src/loomcast/
│   ├── __init__.py
│   ├── mcp_server.py             Tools, resources and prompts
│   ├── cli.py                    UI, MCP, project and fit entry points
│   ├── workspace.py              Authorized paths and output directories
│   ├── errors.py                 Six structured error codes
│   ├── localization.py           Language choice and display strings
│   ├── stage/
│   │   ├── state.py              Revisions and optimistic updates
│   │   └── ipc.py                Authenticated loopback IPC
│   ├── core/
│   │   ├── identifiers.py        Legacy input aliases
│   │   ├── validation.py
│   │   ├── guide_styles.py       Three layers and nine pens
│   │   ├── dna.py
│   │   ├── space.py
│   │   ├── solids.py
│   │   ├── construction.py
│   │   ├── models.py
│   │   ├── lids.py
│   │   ├── eyes.py
│   │   ├── aperture.py
│   │   ├── neck.py
│   │   ├── details.py
│   │   ├── planes.py
│   │   ├── face_metrics.py
│   │   ├── projection.py         Interactive and precise paths
│   │   └── scene.py
│   ├── services/
│   │   ├── dna_service.py
│   │   ├── projection_service.py
│   │   ├── presets_service.py    Three scopes and thumbnails
│   │   ├── fitting_service.py
│   │   ├── compare_service.py
│   │   ├── audit_service.py
│   │   └── atlas_service.py
│   ├── render/
│   │   ├── svg_exporter.py       Grouped and split SVG
│   │   ├── psd_exporter.py       Named RGBA layers and RLE
│   │   ├── png_renderer.py       Previews, crops and legends
│   │   ├── overlay_renderer.py   Fit diagnostics
│   │   └── atlas_exporter.py     Stand-alone HTML atlas
│   ├── ui/
│   │   ├── app.py
│   │   ├── window.py             Window and overlay controls
│   │   ├── canvas.py             Qt rendering and gestures
│   │   ├── hud.py                Camera, filters and drag-out
│   │   ├── i18n.py               Live widget translation
│   │   ├── presets_panel.py      Thumbnail cards
│   │   └── calibration.py       Registration and marking
│   └── assets/
│       ├── dna/                  base_female.json, base_male.json
│       ├── schema/               node_fields.json, camera_vocabulary.json
│       ├── guides/               head_neck.json, guide_styles.json
│       ├── i18n/                 Names, labels and messages
│       ├── skills/               Packaged copy of the fitting skill
│       └── atlas/                atlas.html, landmarks.md
├── benchmarks/                   Native and portable regression checks
└── tests/                        Geometry, APIs, exports, fitting and UI
```

### 6.4 Dependencies

The original headless target was Python 3.10+, MCP 1.0+, NumPy 1.24 to below 3 and Pillow 10 to below 14, with PySide6 6.6+ as an optional UI dependency. Check `pyproject.toml` for the current constraints. The v0.4.4 package installs `mcp>=1.30,<2` and `PySide6-Essentials>=6.6` by default. The `ui` extra remains available for compatibility. The design avoids Qt WebEngine, OpenCV, PyTorch and Cairo.

## 7. Acceptance and safety

### 7.1 Numerical parity

Use both built-in templates, identical scenes and identical canvas sizes.

- For each of the four models, compare `two_point`, `orthographic`, `fisheye` and `low_angle` with the reference project. Projected anchor discrepancies must be below `1e-6 px`.
- Compare the suggested values in five fitting simulations within `1e-6`. Cover three-view jaw angle, three-view globe and iris, unknown gaze, orthographic neck sections and crown-interval head height.
- Both template audits must finish with no `unverified` fields.

### 7.2 Window and export targets

These are acceptance targets. See [Performance](PERFORMANCE.md) for actual measurements.

| Metric | Target |
| --- | ---: |
| Cold start | Under 1.5 s |
| Resident memory | Under 120 MB |
| Interactive rotation or zoom | Under 16 ms per frame, at least 60 fps |
| Settled calculation | Under 100 ms |
| From a stage update response to visible refresh | Under 50 ms |
| Grouped SVG at 1200 × 1500 | Under 50 ms |
| Three split SVGs at 1200 × 1500 | Under 80 ms |
| Three-layer RGBA PSD at 1200 × 1500 | Under 350 ms |

Offscreen timing is a regression measure. Confirm visual smoothness and stylus behavior on a real display and tablet.

- `guides.svg` must have three top-level Inkscape layer groups. Krita 5.3.4.1 opens them as three named groups on one vector layer. Illustrator and Figma need separate verification.
- All split SVGs must have the same size. With paper enabled, only `01-Perspective.svg` includes the paper rectangle. Krita opens each separately. Simultaneous CSP import remains to be tested.
- A transparent PSD must open with Perspective, Structure and Planes as separate layers. Paper adds an editable bottom layer. Confirmed in Krita 5.3.4.1. Photoshop and Procreate remain to be tested.

### 7.3 Safety and privacy

- Validate canonical paths with `child(base, ...)` and reject traversal. Limit fitting images to the workspace and explicit read-only reference directories.
- Bind local IPC to `127.0.0.1` on a selected or assigned port and authenticate each session using a temporary random token.
- Keep both templates read-only. Fitting generates reports. Apply approved changes to an existing workspace character through `dna_patch` with an optimistic lock.
- A future character sharing feature should remove local absolute paths and original reference images by default.

### 7.4 Artist usability

These trials assess how easily artists complete real work. Record the results separately from engineering benchmarks.

| Question | Method | Proposed outcome |
| --- | --- | --- |
| Can a new artist get started? | Give the portable package to someone without a development background. | Export useful guides within three minutes and discover AI-assisted fitting. |
| Can the artist frame a shot? | Give an angle and perspective description. | Obtain a suitable reference in 30 seconds. |
| Can they read the guides? | Compare six profiles and the occlusion modes at difficult angles and in profile. | Identify facial features and major plane changes quickly. |
| Is the character consistent? | Check a view excluded from the fit. | Preserve the main proportions without obvious distortion. |
| Is the character recognizable? | Hide names and compare the structures of several characters. | Improve recognition over the two starting templates. |
| Does sketching become faster? | Compare equally difficult tasks with the artist's usual workflow. | Record sketch time and structural corrections. |
| Are pen controls reliable? | Test orbit, sliders and click-through on tablets and pen displays. | Avoid accidental actions, blocked input and lockouts. |
| Will the artist reuse it? | Follow up during a commission or practice session. | The artist voluntarily opens LoomCast for a later drawing. |

## 8. Milestones and open-source preparation

### 8.1 Original exit criteria

| Milestone | Deliverables | Criteria |
| --- | --- | --- |
| v0.1 | Headless geometry and DNA, presets, scene creation, projection, queries, previews, PSD, both SVG paths, camera vocabulary and stdio MCP | No UI imports in core, parity within `1e-6`, complete audits, automated format checks, versioned open and drop trials in CSP, Photoshop and Krita. |
| v0.2 | Floating Qt canvas, gestures, overlay, HUD, dolly zoom, preset cards, filters, occlusion, clipboard, drag-out, stage IPC, MCP stage and preset tools, camera prompt and Windows trial | Target 60 fps and <50 ms stage refresh. Complete the agent–artist feedback loop through manual adjustment, presets, filters, readback and export. Collect [artist feedback](#74-artist-usability). |
| v0.3 | Check, solve, gaze, overlays, reference registration and marking, offline atlas, `uvx` and public materials | Five fitting simulations within `1e-6`, all seven safeguard tests, atlas and window calibration trials and release preparation. |
| Proposed v0.4 studio | Shape controls and single-view dragging with depth regularization | An artist can adjust a character without learning 226 fields. Verify view consistency and run `dna_validate` after editing. |

### 8.2 Public materials

Review the following materials for artists, technical users and agent developers before distribution.

- A license compatible with dependencies and reference rights. LoomCast uses [MIT](../LICENSE).
- [Separate terms for DNA and derived data](DNA_LICENSE.md), including sharing and commercial use.
- An [artist guide](../packaging/USER_GUIDE.txt) covering controls, layered output and fitting.
- A reproducible original character example with measurements, held-out evidence and multi-view comparisons. See [StarMist](examples/synthetic_character_calibration/README.md) for the public synthetic exercise.
- Real artist sketch studies comparing lenses and profiles, with permission to share the work.
- A [bilingual README](../README.md). A Japanese edition was suggested as a future option.

## 9. Decision log

The first four decisions came from the product owner and the last three from the artist review on 2026-12-29. The table reflects the current three-layer design where counts changed.

| ID | Decision | Design consequences |
| --- | --- | --- |
| D1 | Choose PySide6 and Qt 6 for the editor. | Native window controls, transparent input, file dragging and in-process drawing. Keep Qt out of the geometry kernel. |
| D2 | Combine an MCP language interface with precise manual controls. | Pair yaw, pitch and roll with 12–200 mm focal length and FOV. Provide three preset scopes, thumbnails and export-synchronized visibility, solo and opacity. |
| D3 | Prioritize CSP, Photoshop and Krita. Give SVG and PSD equal support. | Deliver grouped SVG, split SVG and layered RGBA PSD. Test direct opening and dropping separately by app version. |
| D4 | Keep a single viewport. | Switch views through preset cards. |
| D5 | Filter nine pens within three exported layers. | Supply six profiles, fast full-line interaction and three settled visibility modes using occlusion tests. |
| D6 | Lock subject size by default. | Keep extent while changing distance to compare 16 mm with 135 mm. Allow ordinary zoom when unlocked. |
| D7 | Move the portable trial to v0.2 and plan a later sculpting studio. | Use overlay for quick checks and imported layers for sustained drawing. Collect real artist feedback before expanding shape controls. |
