# LoomCast roadmap through v0.5

This proposal was written on 2026-12-31 against [v0.4.3](https://github.com/iifaneo/LoomCast/tree/ce405d324049cd6bd7577bdcb61a0a8aa3185826). The v0.4.4 section reflects the local implementation. Later milestones, effort and acceptance criteria are estimates. They have no scheduled release dates.

## Goal

An illustrator or comics artist should be able to fit a character from a front view and a profile, then check the result on a separate three-quarter view. If the jaw appears displaced, show which point missed and which camera to inspect. Let the artist approve a copy and import the three guide layers into a drawing application.

| Sequence | Deliverable | Effort |
| --- | --- | ---: |
| Week 1 · v0.4.4 | Fix mouth corner selection, show camera registration errors and ship public regression samples. | 4 person-days |
| Week 2 · v0.5 internal | Explain the three point groups, summarize the holdout and navigate to a discrepancy. | 5 person-days |
| Week 3 · v0.5 beta | Preview a profile camera correction with accept and undo controls. | 6 person-days |
| Week 4 · Candidate | Clarify agent operations, verify results and test both desktop interfaces. | 4 person-days |
| Week 5 · v0.5.0 | Test permitted real characters, run artist trials, verify importers and publish a complete example. | 5 person-days |

The estimate is 24 person-days for one developer. Adjacent tasks can overlap. Begin arranging reference rights, volunteer artists and host software during the first week. External waiting time is additional. Preserve point selection, review guidance and safe saving if time is limited. Unproven camera suggestions can remain experimental.

## Why check the camera first?

Changes to a character's anatomy can compensate for an inaccurate camera. Differences between stylized views can look similar. Check the camera, landmarks and expression before editing any permanent dimensions.

In the public StarMist example, changing a 90° profile to 86° left the three fitted points within 0.0010 px. The right jaw angle in a separate 40° view missed by 8.88 px. The original template missed by 8.92 px, so the old warning about increased error stayed silent. Restoring the known 90° camera reduced the worst holdout error to 0.0006 px. These are synthetic measurements. The study below describes their limitations.

## 1. v0.4.4 alignment and guides

- The shared menu and packaged `geometry/calibration.json` offer `LeftMouthCorner` and `RightMouthCorner`. A yellow ring shows which point is selected. Identify missing, obstructed and reference-only points separately.
- For a legacy `MouthCorner`, ask the artist to choose the side. Keep the selected group's original coordinates and uncertainty. Resolve an existing same-side record explicitly. Canceling leaves the current draft intact. Screen position alone cannot identify the correct side.
- Both check and trial summaries display the number of comparable `register` points and the worst deviation. The [misaligned profile with registration](examples/synthetic_character_calibration/step1_yaw86_register.json) has five comparable points. View 2 misses `RightTragus` by 18.24 px.
- Test both templates, all three StarMist passes, both mouth corners, 14 camera changes and reselection in public CI. Keep checks against the original local project separate.
- The updated canvas and exports use Perspective, Structure and Planes. Calibration landmarks remain available independently. English template names, DNA nodes and API keys stay stable across English and Chinese UI sessions.

**Acceptance.** Confirm both corners with details on and off. Import, select a side, export and reopen an older measurement without moving its points. Match both interfaces against the same reports for all three examples. Keep old copies and templates unchanged.

## 2. Proposed review guidance

Keep the single canvas and `Ctrl+Shift+C`. Introduce the purpose of each group and suggest setting aside an oblique view. Let the artist skip the suggestion.

| Group | Use | Constraint |
| --- | --- | --- |
| `register` | Place the brow center, near outer canthus, visible tragus or other registration points. | Use as evidence for camera suggestions only on request. Ordinary trials use them for comparison. |
| `observed` | Fit the enabled shape fields against visible features. | Freeze depth and longitude parameters that the available views cannot resolve. |
| `check` | Evaluate features excluded from the fit. | Exclude from camera solving, shape fitting and candidate selection. |

Start with a concrete result such as “In view 3 the right jaw angle still misses by 8.88 px. Check the profile angle and point placement before changing the jaw.” Offer to inspect the displacement, revisit the profile or retain the settings. Display distance and direction. Treat a camera error as a hypothesis.

Distinguish an increase in error from an error that remains outside tolerance. Use original image pixels regardless of preview scale. Preserve numerical, visibility, limit and warning details. Report distance and change when the artist has set no tolerance. Reserve a pass judgment for an explicit threshold.

With zero comparable points, indicate that review is pending. Held-out points from a fitted image give local evidence. Reserve a cross-view result for a whole image excluded from the work. If that view informs another adjustment, treat it as a comparison and reserve a fresh view for the final blind test.

Invalidate suggestions after changes to points, camera, character or bounds. A trial is a preview. Confirm before saving a new copy. An update to an existing character still requires the editor and a conflict check.

**Synthetic acceptance.** At a 3 px tolerance for this example only, offsets of 0° and ±1° should pass. Each offset from ±2° to ±5° should request review. Cover missing or obscured holdouts, character changes and undo separately.

## 3. Proposed profile camera suggestions

Limit the first trial to near-profile orthographic portraits. Align position, scale and tilt manually. Hold the character, pose, expression, framing and other camera settings fixed. Search only within ±6° of the current yaw. Change only the current camera draft, run another trial after acceptance and let the artist restore the original camera.

Require at least four well-spaced, visible registration points as a starting rule. Midline evidence alone is insufficient near profile. Provide shortcuts for both tragi. Ask for another point or view when necessary. Fall back to manual alignment at the search boundary, for contradictory observations, when removing one point changes the estimate substantially or when several angles remain plausible.

| Scenario | Proposed check |
| --- | --- |
| Original StarMist sample without registration | Explain the discrepancy and how to add evidence. Leave the camera unchanged. |
| Two templates × two profile sides × five offsets of 0°, ±2°, ±5° | Keep all four correct cameras. Recover at least 14 of 16 wrong angles to within 1° and halve the independent oblique view's maximum error. Count abstentions in the denominator. |
| Midline-only, occlusion, wrong crop, changing expression or perspective views | Explain the limitation, preserve the image, camera and character, and allow manual work. |

For complex suggestions use the editor's existing calculation service, with an entry point and results on the lightweight canvas. Reuse projection, draft transfer, trial signatures and the seven safeguards. Keep the camera and anatomy solves separate. Face detection is outside this work.

## 4. Agent tools and regression tests

At v0.4.3 the MCP server already exposed 23 tools, 12 fixed resources, one resource template and four prompts. An earlier review had counted 22 tools from v0.4.1 material. The remaining work concerns tool selection, side effects and response fields.

- Document each tool's effects on the stage, reports, files and characters. Both `fit_check` and `fit_solve` write reports by default. Neither changes character DNA.
- Prioritize structured responses alongside text JSON for `stage_get`, `stage_set`, `stage_adjust`, `fit_check`, `fit_solve` and `dna_patch`. Give units and sample values. A target of 90° at a current 86° requires a +4° delta. Read state before adjusting. Pass `expected_revision` or `expected_before` and reread on conflict.
- Verify agent setup, manual changes, readback and export. Check a trial followed by an approved save and reject stale results. Compare diagnostic contents across Python, Qt and the Windows canvas.
- Compare native and Python implementations on Windows and run core and API tests on Linux and macOS. Compare five-run medians on the same machine and scene against v0.4.3. Investigate startup, idle memory or default export regressions above 10%. Keep the editor closed during normal canvas measurements.

## 5. Artist trials before release

| Trial | Suggested outcome |
| --- | --- |
| First use | At least four of five new artists export useful guides in three minutes. At least four identify a pre-marked camera error and save a corrected copy in ten minutes. |
| Character consistency | Use two permitted characters in each of three styles, with at least frontal, profile and oblique references. Fix the unseen view and points. Compare manual and assisted workflows with equal time and initial conditions. Target a 20% or greater error reduction on at least four of six characters. Record regressions and abstentions. |
| Drawing app import | Begin with three split SVGs in CSP and a transparent three-layer PSD in Photoshop and Krita. Record app version, direct opening, drop into an existing document, layer names, opacity and position. Mark any untested combination as pending. |
| Reproducible example | Show an authorized reference, before and after calibration, an unseen angle, layered files and an artist's draft. Identify who marked the points, what the solver did, and one failure and recovery. |

Use the same visible holdouts per character. Divide the median projected distance by a premeasured brow-center-to-chin length. Also report pixels, worst point and comparable count. List exclusions and missing scales separately. An abstention retains the original result. Ask artists to rate anonymized versions and record drawing time and structural revisions. Six characters support an early decision only.

Require safe saving, backward-compatible reads and consistent diagnostics. If references are scarce or assistance is unreliable, ship the verified fixes and guidance while keeping suggestions experimental. Strip private paths and local connection details before sharing. Show only original or explicitly authorized images, overlays and drafts.

## Follow-up work

- **Small shape editor, proposed for v0.6.** After cross-view checks and undo are reliable, let a mouth width slider and a frontal horizontal corner drag control the same parameter. Mirror the opposite side, lock the camera and all other fields, then check front, oblique and profile views. Target less than 0.08 px residual in all eight simulations. Explore jaw height next. Defer outer canthus editing until eye checks are stronger.
- **Public benchmark.** Expand from six to 20 characters after settling the marking rules, permissions and blind evaluation method. Keep real and synthetic results separate.
- **View-dependent shapes.** If several characters in one style still share a consistent error at a fixed angle after camera correction, test optional local adjustments while preserving the base 3D archive.
- **Hands, full figures, macOS packages and sharing.** Keep existing hand, half-body and full-body projection tests. Schedule deeper fitting, platform work and sharing according to actual demand, device verification and rights and privacy requirements.

## Evidence from the v0.4.3 study

These historical measurements motivated the roadmap. They cover the public synthetic example and offscreen editor checks. The study did not measure live pen response, manual drag-and-drop, generalization to real characters or autonomous agent success.

### Reproduce the profile test

Start with an empty calibration draft on `base_female`. Save any work before importing. The three samples use no reference files and require no AI service.

| File | Purpose | Maximum holdout error in the original editor |
| --- | --- | ---: |
| [90° profile](examples/synthetic_character_calibration/step1_jaw_and_nose.json) | Correct baseline | 0.001 px |
| [86° profile](examples/synthetic_character_calibration/step1_yaw86.json) | Camera mismatch without registration | 8.884 px |
| [86° with five registration points](examples/synthetic_character_calibration/step1_yaw86_register.json) | Alignment summary and manual recovery | 8.884 px |

The third file adds the brow center, nose root, chin, right outer canthus and right tragus from the 90° target. The original Qt and native summaries omitted registration despite the 18.238 px discrepancy in the report. Adding 4° to view 2 reduced the worst holdout error to 0.0006 px and registration error to below 0.0001 px. Subtracting 4° restored 8.8836 px. This manual correction uses known synthetic ground truth.

### Eleven camera angles

Start each run with a 960 × 1200 orthographic portrait. Fit three points — the frontal right jaw angle and the profile's right jaw angle and nose tip. Hold out the same two landmarks in the 40° view. Vary only the profile yaw in `fit_solve(..., write_output=False)`. Read the post-fit maxima in `errors_px.used` and `errors_px.check` and inspect `warnings`.

| Offset | Yaw | Fitted max (px) | Holdout max (px) | Increased-error warning |
| ---: | ---: | ---: | ---: | --- |
| −5° | 85° | 0.001044 | 11.1039 | Yes |
| −4° | 86° | 0.000995 | 8.8836 | No |
| −3° | 87° | 0.000957 | 6.6645 | No |
| −2° | 88° | 0.000930 | 4.4450 | No |
| −1° | 89° | 0.000913 | 2.2241 | No |
| 0° | 90° | 0.000908 | 0.0006 | No |
| +1° | 91° | 0.000913 | 2.2283 | No |
| +2° | 92° | 0.000930 | 4.4624 | No |
| +3° | 93° | 0.000957 | 6.7034 | No |
| +4° | 94° | 0.000995 | 8.9529 | Yes |
| +5° | 95° | 0.001044 | 11.2122 | Yes |

The initial right jaw error was 8.9211 px. At −4° the measured point was near (646.21, 783.01) and the trial projected it to (637.32, 783.01). The [original check](https://github.com/iifaneo/LoomCast/blob/v0.4.3/src/loomcast/services/fitting_service.py#L1263-L1276) warned when an individual holdout worsened by more than 0.00001 px. A large remaining distance can still be a numerical improvement. A separate real-character tutorial reported a **mean** improvement from 28.86 to 13.40 px over 33 common holdouts. The values below use synthetic maxima.

### Five hundred noisy trials

Use Python 3.12.14 and NumPy 2.3.5 for the historical setup. Generate `np.random.default_rng(20261231).normal(0, 2.0, (100, 3, 2))`. Add the same 100 paired sets of independent 2 px Gaussian offsets to the three measured points in file order at each angle. Set their measurement uncertainty to 2 px. Keep both holdouts fixed. All five points were comparable in every trial.

| Offset | Median holdout max (px) | 95th percentile (px) | Above 6 px | Above 6 px without warning | All warnings |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 0° | 2.19 | 3.98 | 1 | 1 | 0 |
| −2° | 4.88 | 7.61 | 31 | 30 | 1 |
| +2° | 4.49 | 7.69 | 19 | 19 | 0 |
| −5° | 11.32 | 14.14 | 100 | 9 | 91 |
| +5° | 10.87 | 14.16 | 99 | 17 | 82 |

Of 200 runs at ±2°, 50 exceeded the study's 6 px comparison line. Of these, 49 had no increased-error warning. One baseline run also exceeded the line. Crossing it alone cannot establish a camera error. A separate 30-trial review used different sampling conditions.

### Landmark sensitivity and shape simulations

Hold pose, center and framing fixed. Measure projected displacement from 90° to 88° in pixels.

| Template | Brow center | Nose root | Nose base | Chin | Right outer canthus | Right tragus |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `base_female` | 0.21 | 0.20 | 0.21 | 0.18 | 5.91 | 9.13 |
| `base_male` | 0.22 | 0.20 | 0.22 | 0.19 | 6.55 | 9.87 |

Midline points have little leverage near profile. Sensitivity changes around 40°. Check visibility and projected movement before choosing points. The tragus is different from the internal ear root.

In v0.4.3 the 36-item menu included `MouthCorner`, absent from both templates' frontal projections with or without detail groups. Both sided names returned one comparable point each. For the shape simulations, move the target by ±6 px in a frontal orthographic image with 1.5 px uncertainty and release one component at a time.

| Requested motion | Field and bound | Trials | Residual | Observation |
| --- | --- | ---: | --- | --- |
| Horizontal mouth corner | `Head.MouthCorner[0]`, 4° | 8 | 0.054–0.078 px | The opposite corner moves symmetrically. |
| Vertical right jaw angle | `Head.JawAngle[1]`, 0.04 | 4 | 2.081–2.645 px | The surface shifts horizontally too. Try a slider first. |
| Vertical right outer canthus | `Head.OuterCanthus[1]`, 0.025 | 4 | 0.174–0.653 px | All four changed the 3D canthus distance. Recheck the globe and iris. |

All candidates validated and projected at 40° and 90°. Changes along a surface affect depth, so recheck the profile even when only one parameter changes. These were solver simulations. A live dragging interface remains proposed.
