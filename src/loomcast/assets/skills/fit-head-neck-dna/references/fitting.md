# Fit the head and neck from a current LoomCast template

[Select an archive](#select-an-archive-and-record-points), [register each image](#register-each-image), [estimate the bare skull](#fit-the-bare-skull-before-hair), [fit structure and features](#from-forms-to-details), then [save and verify](#save-and-verify). Each view can have a different camera, pose and expression. All views share one neutral set of nodes.

## Select an archive and record points

1. Confirm that the front, profile and oblique references depict the same character and design. Keep the original dimensions, crop, rotation and uniform scale. Resolve any mirroring first. Never use nonuniform stretching to remove residuals. If designs conflict, identify the primary reference and explain exclusions. Use the front for width and spacing, the profile for depth, chin projection, rear skull and neck slope, and oblique views to check near and far occlusion. With one view, fit only supported components.
2. List archives with `dna_list` or `loomcast dna list`. [Identify the eye model](eyes.md#identify-the-archive) before choosing a legacy file. For a new character, call `dna_copy` on a complete current archive. Preserve all unrelated fields. Face fitting needs no extra gender or age branches. Inherited `references` establish template provenance only. For a DNA-only review, leave reference files closed and make no image calibration claim.
3. Store detailed measurement JSON in the workspace or an authorized directory. Keep originals read-only. Use `--allow-ref-dir` for external references. Record the view and transform, projection name, corresponding feature, measured pixels or range, uncertainty, visibility, confidence (measured, inferred or indeterminate) and intended use. State whether you measured a line center or an anatomical edge. Leave omitted details such as eyelids, nostrils and ear folds unmeasured.
4. Recheck every **Measure** entry in the [landmark reference](landmarks.md) in each view. `in_frame` and `blocked_by` describe a simplified model. Check the image for hair, hands, collars and accessories. Use `observed` for fitting and reserve `check` for holdouts. Inferences bound plausible ranges and carry less weight than direct observations. Keep asymmetry that changes with expression or viewpoint as a residual first.

| Evidence | Prioritize | Remaining uncertainty |
|---|---|---|
| DNA only | Projection, relative positions and valid parameters in the same version | Likeness to a source image is unknown. Do not claim new personal calibration. |
| One frontal view | Visible width, height, proportions, canthi, opening and iris edges | Nose and lip protrusion, globe depth, occiput and hair thickness usually lack independent evidence. |
| One profile or oblique view | Near contour, nose, lips, chin, ear and neck slope | Far features are hidden. Width depends on rotation. A mirrored near side is an estimate. |
| Multiple views | Cross-check front and profile. Hold back an angle or selected features. | Resolve expression, gaze and hairstyle differences before editing neutral structure. |

## Register each image

Use `"model": "portrait"` and keep `pose.Neck` to inspect the joint. Omit the neck when only the head is visible and leave neck fields fixed. For a layered portrait use `"gaze": {}` or a shared world target in `gaze.target`. Use the actual target scene, the current workspace DNA copy and an explicit `"size": [width, height]` for calibration.

- **Position and framing.** Align center, scale and roll from stable features such as canthi, glabella, subnasale and chin. Avoid the hair envelope, hair top and iris centers. Start with `orthographic` for a flat model sheet. Match perspective for foreshortening, depth magnification or lens distortion. Fix one scale so camera and head cannot both drift. In an orthographic preset, pixels per scene unit equal `canvas height / extent`.
- **Pose.** Compare the facial midline, brow and eye axes, ear heights, visible cheek widths and nasal occlusion. Choose either camera orbit or head rotation to represent relative orientation. With a neutral orthographic head, `yaw: 0` is frontal. At `yaw: 90` the paper-right ear is visible and the nose points screen-left. Positive pitch looks down. Head rotation uses `Rz @ Ry @ Rx`. Standalone neck angles use world space. A `lens_override` retains only `target` and `extent` and discards custom angles.
- **Expression and gaze.** Change only `pose.Jaw.rotation[0]`. It moves JawAngle, ChinCorner, Chin, LowerLipCenter and related points. Set `expression.LeftEyeOpenness` and `RightEyeOpenness` from 0 to 1. Empty gaze aims at the camera. For forward-looking profile art set a common target ahead of the head. For unknown gaze, [solve the direction](eyes.md#solve-gaze-direction) with `fit_gaze` and record `scene.gaze.target` per view. Keep eyebrow lifts, smile creases, eyeliner, decorations and exaggerated perspective separate from neutral anatomy.
- **Diagnose alignment.** A common offset suggests translation. Error growing outward from the center suggests scale. A good near side and drifting far side suggest yaw or focal length. Change shape only with direct evidence or a consistent local residual across views.

## Fit the bare skull before hair

1. Mark **Hairline** at the central frontal root, **Crown** at the upper cranial axis after subtracting hair thickness and **HairTop** on the outer main hair mass. Exclude buns, tied roots, hats, decorative ears, clips and stray strands. Separate skin and hair at the temples, ears and occiput as well.
2. Inspect exposed forehead-to-temple curvature, close-fitting hair above the ears, visible scalp at the part and the inward turn at the nape. Constrain the inner arc with a matching-scale view, a close-fitting hairstyle on the same character or clear construction lines. Estimate thickness independently at the top, sides and back. With no evidence, retain the skull and record that the scalp is hidden and thickness is indeterminate.
3. When **projection and sample direction match**, record an outer point `F`, inward screen unit vector `n` and plausible thickness `[t₁,t₂]`. The scalp should lie near the segment from `F+t₁n` to `F+t₂n`. Downward n can work at the top of a level frontal view. For tilt, pitch or off-center hair, use the local projected inward normal and check lateral displacement. If extrema come from different locations, project the root and hair separately in 3D. Subtracting two highest pixels does not give 3D thickness.
4. Check three controls separately. The top rows of `Head.Section` form the vault. `Head.Crown` is an independent box point. `Hair.CrownVolume` offsets the hair from Crown. In both templates crown and cap y equal 1 with slightly different z values. Changing `Head.Crown[1]` changes `R`, the ideal sphere and all midline protrusions while leaving the sections fixed. Changing cap z alone leaves its height fixed. Check both against the scalp interval before choosing a control.
5. If only the hair disagrees, freeze the head and neck and adjust `Hair.*`. If the bare head is too tall, recheck framing and pose, then use the hair-free top-to-bottom height. If necessary, coordinate `Head.SemiAxes[1]`, scene center and section distribution. Recheck brows, eyes, ear roots, nose, lips, chin and neck joints. For excessive rear depth, verify the ear axis and bare occiput in profile before changing `Head.RearDepthRatio`. Preserve facial depth and skull width when matching a hairstyle.
6. Restore hair volume by comparing each `cranium.hair` point and its `root`. The unsigned 3D `distance` needs a separate direction check. Top offset equals `Head.SemiAxes ⊙ Hair.CrownVolume` componentwise. Other hair points use a scene-length normal displacement in component 2. To keep the outer target after reshaping the skull, compute `(target HairTop − new Crown) ÷ new semi-axes` in neutral head space componentwise. Reproject for pitched or depth-ambiguous views. Recheck both sides, behind the ears and at the back as roots move. Hanging locks do not describe scalp-normal thickness.

**Frontal example.** A level 960 × 1200 orthographic view with `extent=1.5` gives 800 px per unit. Suppose HairTop is at `(480,69)`, an independent view supports 50–62 px of thickness and the inward direction is `(0,1)`. The inferred scalp y range is 119–131. A projected crown at 124 already fits. A projected HairTop at about 79.65 is 10.65 px too low. Keep the skull and try `Hair.CrownVolume[1]` from 0.112 to `(124−69)/(800×0.495)≈0.139`. Check the depth offset in profile. These thickness values apply only to this example. A lateral crown error of 20 px still calls for a correspondence and pose check.

**Preserve an aligned face when changing height.** Given reliable scalp and chin-cap rows T and B in a neutral orthographic view, start with `b≈(B−T)/(2×pixels per unit)` and center row `(T+B)/2`. A midline base point without normal displacement at old row p starts near `(center row−p)/(pixels per unit×b)`. To preserve protrusion, remeasure local depth on the new base and use `k_new=(target local Z−new base Z)/R_new`. Distinguish ChinBottom from Chin and the surface base from its protrusion. Reproject each point in 3D for perspective, tilt or an open mouth.

## Jaw angle and facial planes

Use the required surface point **`Head.JawAngle`** with `[longitude°, section height, normal offset]`. The current archive retires `Head.JawCorner` and `Head.JawBase`. The reader removes these keys in memory.

| Template | Initial `Head.JawAngle` | `cheek_split` | Derived points |
|---|---|---|---|
| `base_female` | `[112.1, -0.6185, 0.026]` | `0.155` | `LeftCheekSplit`, `RightCheekSplit` |
| `base_male` | `[110.3, -0.609, 0.04]` | `0.155` | `LeftCheekSplit`, `RightCheekSplit` |

- Locate the turn below the ear toward the chin, at the lower rear corner of the purple PreauricularPlane and the side endpoint of JawBrace. Select LeftJawAngle or RightJawAngle in Calibration. The line from Cheekbone ends at `mix(JawAngle, ChinCorner, 0.155)` in 3D, defined by `assets/guides/head_neck.json`. The fitter reports this as an estimated projection and excludes it.
- `pose.Jaw.rotation[0]` moves JawAngle, ChinCorner, Chin, LowerMuzzle and lower lip. Tragus, Mastoid, JawPivot and Cheekbone stay fixed. Record opening angles separately for closed and open references.
- Use profile or oblique views for longitude `[0]` and normal offset `[2]`. Combine front and profile for height `[1]` and lateral width. Freeze longitude with only a frontal view. Fit front and profile, then check JawAngle and the purple cheek boundary against a held-out oblique view.

## From forms to details

| Pass | Measurements | Review |
|---|---|---|
| Skull and support | Bare width, height, depth, vault, rear skull, cranial axis, facial midline and jaw sides | Check sections by height, jaw angles, chin corners and chin. Use the ideal cut sphere for direction only. Compare `face.outline` before and after opening. Distinguish rear section, forward chin, cap and current lowest point. Leave the silhouette to the artist. |
| Brows and canthi | Hairline, glabella, brow ends and peaks, six rim points and canthi | Set the inner canthus and outer reference first. Check the attached outer canthus and 3D W independently of pixel span. |
| Globe and gaze | Socket, radius, recession, outer depth, gaze, iris, lid angles, follow and crease | Use [six eye passes](eyes.md#six-eye-passes). Place the socket with known gaze, freeze it for multiview globe fitting and check depth separately. Solve unknown gaze per scene. Finish iris, closure, neutral lid angles, follow and crease in order. Recheck all when W changes. |
| Nose, mouth and jaw | Profile for nasal break, tip, subnasale, lips, chin and jaw angle. Front for wings, mouth width and jaw height | Check midline `measurements`. Lock depth without profile evidence. Fit [JawAngle](#jaw-angle-and-facial-planes) independently. Separate opening from neutral chin length. Check lip peaks, tubercle, nostrils and columella last. |
| Ears and neck | Ear attachment and block, mastoid to neck root, occiput to nape and jaw to throat | Orient head and neck independently. Check ear top and lobe, negative space, width and depth before fine detail. Exclude collars and hair. Keep shared ribcage and torso fields fixed. |
| Hair and holdouts | Freeze skeletal points and compare outer hair against the primary and reserved views | Check local thickness at crown and occiput. Distinguish parting and hairline. Choose a primary hairstyle if views disagree. |

Inspect `screen`, `depth`, `blocked_by` and `in_frame` in `anchors`. Filter with `query_landmarks`. Report `Δ = projected pixels − measured pixels` with positive right and down. Compare each image against its own precision. Optionally normalize by the same identifiable landmark span. Separate registration, fitted and held-out points. Check the worst residual and holdouts before aggregates. If profile quality declines, revisit the previous pass, correspondence, pose, style and depth. Retain template values and document disagreements when the change is below readable precision, reaches an unexplained limit or moves in opposite directions across views. With one reference, a synthetic angle is only a structural check.

## Inspect features and outer edges

- Separate orbit, opening and globe. Check the independent inner canthus, socket and globe, attached outer canthus and 3D W, then upper, lower and closed planes. Delay follow ratios until gaze is known and openness matches across images. One high view confounds spacing, canthus depth, nose-root projection and gaze.
- Check the orange ear block against Tragus, EarTop, EarBack and Earlobe. Use purple guides for facial turns. In `face.ears` inspect `offset_local` for root versus ideal cut center, `from_root` for tragus, jaw pivot and mastoid and `axis` for direction. The ear axis joins actual roots. Visible ears can establish the block while the root remains inferred.
- Check `face.nostrils.facing`, `clear_fraction` and `exposure`. A clear pin may face away. Exclude hidden nostrils. Measure Chin at the forward lower turn and ChinBottom at the cap. `face.outline.lowest_source` changes with the camera. Avoid treating the current lowest point as a fixed landmark. `head_marks: false` omits these readings.
- Review `face_before` and `face` per view in `fit_check` and `fit_solve` alongside holdout errors. These are engineering approximations. Label inferred items individually when profiles or motion evidence are absent.

## Save and verify

Create a writable copy only for an authorized calibration. Skip creation and writes for explanations and comparisons. Built-in templates stay read-only.

```powershell
loomcast-cli dna copy base_female SkyFit --description "Multiview calibration copy, initially uncalibrated"
# In a source checkout replace loomcast-cli with .\.venv\Scripts\python.exe -X utf8 -m loomcast.cli
```

For revisions, first make another complete versioned copy such as `SkyFit_v2` to preserve earlier evidence.

- Keep `format`, `version`, `detail_version` and all nodes. Add actual reference sources and measurement paths to `references`. Describe coverage, assumptions and uncalibrated body regions in `description`. Keep `uncalibrated` until traceable measurements, reprojection and visual review support `calibrated`. State all exclusions even after partial calibration. Keep per-image poses and pixel coordinates in scenes and measurements.
- Record field, component, units, original or default source, suggested and adopted values, view and point, before and after error, holdouts and conclusion. Cover jaw angle, socket, canthi, outer depth, radius, recession, iris solid angle, three plane angles, both follow ratios and crease. For each view include `scene.gaze.target`, iris normal, `head_angles_deg`, openness, W, occlusion and missing evidence. Distinguish measured agreement from an unmeasured unchanged value.
- Check the current copy still matches the fit inputs. Apply approved groups via `dna_patch` with `expected_before` from `suggested_patches`. Reproject the same measurements with `fit_check` or `loomcast fit check` under a fresh `out_name`. Recompute after partial adoption because `after` assumes the complete suggestion. Check the new W after changing canthi, skull or globe. Simulations, defaults and other characters’ readings are not measurements of this character.
- For local inspection, use `project_guides` or `loomcast project`, `query_landmarks` and `render_guide_preview`. Check archive, scene and camera in `positions.json` and `snapshot.json`. Run `dna_compare` or `loomcast dna compare` from `dna_a` to `dna_b`. When field sets differ, confirm the meaning of shared anchors before comparing.
- Run `dna_audit` or `loomcast dna audit SkyFit --details`. Inspect `unverified`, `no_guide_change` and responses to edited fields. This verifies software response only. Inspect likeness visually. Use `generate_atlas` or `loomcast atlas` for a standalone HTML reference.
