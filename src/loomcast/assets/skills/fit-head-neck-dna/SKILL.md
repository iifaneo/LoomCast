---
name: fit-head-neck-dna
description: Fit or review LoomCast head and neck DNA from one or more reference views. Use for landmark identification, jaw angle, eye corners, eye position and size, gaze, iris solid angle, eyelids and interpretation of projection and fitting reports.
---

# Fit head and neck DNA in LoomCast

Use the LoomCast MCP server, the CLI (`loomcast-cli` or `loomcast`) or the stage calibration panel (`Ctrl+Shift+C`). For a **DNA-only review**, inspect nodes, structural definitions and the current projection only. Leave images, notes and old drawings listed in `references` unopened.

The two built-in templates, `base_female` and `base_male`, contain **223 required and 3 optional nodes** each. A portrait with a neck reads **92 required and 3 optional fields**, including 5 shared read-only values. Keep the complete archive when fitting a subset.

- The built-ins are permanently read-only. Attempts to change them return `READONLY_BUILTIN`.
- Keep retired fields `Head.JawCorner`, `Head.JawBase`, `Eye.IrisRadiusRatio` and `Eye.Pupil*` out of current archives.
- Fitting measures visibility by default (`measure_visibility=True`). The stage and exports draw full lines in their original colors by default. Use `dim_occluded` or `visible_only` for an accurate still view.
- Use English keys in saved data in either UI language. Left and right refer to the neutral front view on the page.

| Task | Entry point |
|---|---|
| Locate points and interpret projection | [Landmark reference](references/landmarks.md), `loomcast://guides/head-neck-spec`, `generate_atlas` or `loomcast atlas` |
| Review an existing fit | [Measurements and reports](references/measurements.md), `loomcast://guides/measurements-and-reports`. Run `fit_check` or `loomcast fit check` to ignore `adjust` and `fit_gaze` and keep the original archive intact. |
| Create or revise a character | Use `dna_copy` or `loomcast dna copy` to copy a full template (default `base_female`) into the workspace. Apply approved suggestions through `dna_patch` with `expected_before`. |
| Plan or troubleshoot a fit | [Fitting procedure](references/fitting.md), `loomcast://guides/fitting-methodology`, [Eye fitting](references/eyes.md), `loomcast://guides/eye-fitting` |
| Mark image points | Open **Calibrate** with `Ctrl+Shift+C`. Load and align references, mark points, preview a trial fit and save a new copy. |

## Fitting sequence

1. **Choose the archive and [register each image](references/fitting.md#register-each-image).** Record orientation, mirroring, crop and uniform scale. Define `size` and `scene` for each view, including camera, head and neck pose, jaw rotation, eye openness and gaze. Share one neutral `nodes` object across views. For references outside the workspace, explicitly allow the directory with `--allow-ref-dir`.
2. **[Fit the bare skull](references/fitting.md#fit-the-bare-skull-before-hair).** Distinguish hairline, top section, crown and outer hair surface. Set head semi-axes, sections, rear depth and facial midline first.
3. **[Fit the jaw and facial planes](references/fitting.md#jaw-angle-and-facial-planes).** Check nose, lips and chin. Fit `Head.JawAngle` independently at the turn below the ear that moves with the jaw. The template derives `CheekSplit` at `cheek_split = 0.155`. Exclude it from measurements. Check the ear roots, ear blocks and neck sections. Keep the ribcage and shared middle ring fixed.
4. **[Fit the eyes in separate passes](references/eyes.md).** Follow this order and apply the seven safeguards below.
   - **Canthi.** Locate `Head.InnerCanthus` and `Head.OuterCanthus`, then the optional `Eye.OuterCanthusDepthRatio`. Recheck attached 3D canthus distance `W`.
   - **Socket.** Use iris centers from frontal or oblique views with known gaze to place `Head.EyeSocket`.
   - **Globe.** Hold the socket fixed. Fit `Eye.RadiusRatio` and `Eye.RecessionRatio` from at least two independent views with known gaze.
   - **Gaze.** Specify `fit_gaze` for each measurement view or call the tool directly. With one eye and fixed distance, solve yaw and pitch. Two eyes can also solve convergence by default. Store `scene.gaze.target` for that view only.
   - **Iris.** Set `Eye.IrisSolidAngle` in steradians using the gaze normal and two opposite edges of one iris or one edge plus a measured center.
   - **Lids.** Fit `Eye.ClosedPlaneAngle` from closed eyes. Prefer fully open, forward-looking observations for `Eye.UpperLidPlaneAngle` and `Eye.LowerLidPlaneAngle`. Use the same eye and openness at different gaze pitches for `Eye.UpperLidFollowRatio` and `Eye.LowerLidFollowRatio`. Freeze the upper lid before fitting `Eye.LidCrease`.
5. **Run grouped trials and restore hair volume.** Call `fit_solve` or `loomcast fit solve`. Use `render_overlay=True` for `view-*.png`. Compare `observed`, `used` and held-out `check` pixel errors and visibility. Remeasure `W` after changing the head, socket, canthi or globe. Fit `Hair.*` separately once the bare head and features are confirmed.
6. **[Save and verify](references/fitting.md#save-and-verify).** Record values, evidence, unresolved items, `W`, per-view gaze and residuals. Apply approved changes only to the authorized workspace copy using `dna_patch` with `expected_before`. Reproject with `fit_check`, then run `dna_compare` and `dna_audit`. Confirm `unverified` is empty. Optionally generate an atlas.

## Seven coupling safeguards

Violations return `COUPLING_VIOLATION`.

1. Separate bare-head fields and `Hair.*`.
2. During a `crown` interval trial for `Head.SemiAxes[1]`, freeze `Head.Crown`.
3. Fit `Head.EyeSocket` separately from `Eye.RadiusRatio` and `Eye.RecessionRatio`.
4. Fit `Eye.OuterCanthusDepthRatio` separately from `Head.OuterCanthus`, `Head.InnerCanthus`, `Head.EyeSocket`, `Eye.RadiusRatio` and `Eye.RecessionRatio`.
5. Separate each lid follow ratio from its corresponding neutral plane angle.
6. Separate `Eye.LidCrease` from `Eye.UpperLidPlaneAngle` and `Eye.UpperLidFollowRatio`.
7. Exclude views with `fit_gaze` enabled from socket, radius and recession solves.

## Structured errors

| Code | Recovery |
|---|---|
| `COUPLING_VIOLATION` | Split the trial into independent passes or add a known-gaze view with `fit_gaze` off. |
| `ILL_CONDITIONED_FIT` | A singular value is too small or a probe left its valid range. Add an independent angle, freeze weak variables or reduce `adjust` bounds. |
| `SANDBOX_VIOLATION` | Check scene and reference paths. Set `--allow-ref-dir` for an authorized external directory. |
| `CONFLICT_OR_EXISTS` | Use a new `out_name` for reports or atlases. For an outdated `expected_before`, read current values with `dna_get`. |
| `READONLY_BUILTIN` | Create a workspace copy with `dna_copy`. |
| `VALIDATION_ERROR` | Use `message`, `hint` and `details` to correct missing fields, types, ranges or a mismatch between image dimensions and `size`. |
