# KHR_character debug mode

Tools that show, for a KHR_character export, three different things side by side and never mix them up:

- **what the file carries** (`FILE`, blue): values read from the exported glTF, plus values the spec defines as
  a formula of the file (`SPEC-CALC`, blue, dashed or italic, with its inputs);
- **what Blender did** (`BLENDER`, purple): authoring state and the exporter's transforms (sampling, slicing,
  moved cameras, dropped channels);
- **what this exporter chose** (`POLICY`, orange): rules the spec does not require, each with the spec line
  that leaves the choice open.

Red (`✖ SPEC KEY:line`) shows only when the file does not obey a spec MUST, with its line. A purple `⚠ BLENDER` is Blender
refusing or warning about the data. Grey `HOST-DEFINED` marks what the spec leaves to the application. The
word gives the meaning. The colour gives the same information again. Spec lines are cited as `KEY:line` at revision `d854c22f`
(`CH` KHR_character, `EX` expression, `SU` suppression, `MP` mapping, `SK` skeleton mapping, `RP` reference
pose, `CAM` camera hint, `LA` look-at target, `NVH` node visibility hint, `PVH` primitive visibility hint).

Everything is off by default. With the report option and the preference off, nothing from this folder is
imported, and the exported file is byte-identical.

## Export report

In **File > Export > glTF 2.0**, open the **KHR_character** sub-panel, enable it, then tick **Write Semantic
Report**. Next to `<name>.glb` the export writes:

- `<name>.khr_report.json`: the `khr-character-semantics/1` summary (schema
  `khr-character-semantics-1.schema.json`), `tool: "blender"`, `file.state: "written"`, plus `events`
  (exporter transforms and checks), `derived` (Blender state) and `policy` (the exporter's rules);
- `<name>.khr_report.html`: the same as a self-contained page (no network access) with the tabs **File**,
  **Exporter transforms** and **Policy and checks**.

When **Strict Validation** stops the export, no `.glb` is written, but the report still is: `file.state` is
`"predicted"`, only the extension listing is known, and each failed rule is an issue (`EXPORT_RULE_...`), shown
on the page under a "no file was written" banner. Spec MUSTs the data would have broken are shown as
"would break", not red, since no file carries them; the banner also says when a file of the same name from an
earlier export is in the folder, and when glTF Separate textures may already have been written. If the report itself cannot be written, the export is not
affected: Blender shows a warning, and no partial or stale sidecar is left (both are written, or neither).

### Report tour

![The Exporter transforms tab of a report for a synthetic test scene](report_tour.png)

- **Header.** The file name, `FILE written HH:MM` (or a dashed `FILE predicted · not written` with a banner
  when strict validation stopped the export), the file's sha256 and generator, the spec revision and the token
  version, then the legend: one chip per class with the words it stands for.
- **File.** What the written file says: the designation (a listing, never an object), the extension listing,
  a bar splitting the animations into expression, reference-pose and other clips (other clip names folded away),
  the expression table with `T` as a spec formula, the mapping and skeleton tables, reference poses, camera
  hints with the `default_view` star, look-at markers and visibility hints, then host-defined notes and the
  file's own spec issues.
- **Exporter transforms.** One row per thing Blender did on the way to the file (`BLENDER`), for example a
  camera moved into its hint or `threshold dropped (SU:94)`, and the Blender state that shaped the export.
- **Policy and checks.** Failed rules and warnings (red only when the written file does not obey a spec MUST, orange
  for this exporter's rules, purple when Blender refused data), the exporter choices applied in this export,
  and the exporter's policy table with the spec line that leaves each choice open.

## Debug UI

Enable **Edit > Preferences > Add-ons > glTF 2.0 format > KHR_character Debug UI**. The 3D Viewport sidebar
(press `N`) then has a **KHR** tab with the **KHR Inspect** panel. Turning the preference off removes it again.

The panel has the sections Designation, Expressions, Mapping, Skeleton, Reference Poses, Hints and Policy. Each
shows three columns: **BLENDER** (your authoring data), **FILE** and **POLICY** (this exporter's choices).
In a narrow sidebar the columns turn into stacked rows (FILE and POLICY indented under BLENDER) and long text
wraps; widen the sidebar to get the three columns side by side.

- Before any export the FILE column reads **FILE (predicted)**: names and counts worked out from the authoring
  data, without exporting.
- **Run Preview Export** exports to a temporary file (deleted afterwards) with the report on and Strict
  Validation off, starting from your export settings, and fills the FILE column from that file: **FILE
  (written HH:MM)**. Your export settings, your files, the mode, the current frame and your undo history are
  not changed, also when the preview fails; a saved export setting that is no longer valid is skipped with a
  warning. **X** next to the
  button goes back to the prediction. A preview is forgotten when another file is opened.
- The Policy section lists the exporter's rules with the spec line that leaves each open, whether it affects
  this scene, and the failed checks of the last preview.

## Viewport overlay

Turn it on with the overlay button and its **KHR** popover at the right end of the 3D Viewport header, or with the
checkbox in the **Overlay** section header of the KHR tab (both are the same setting, off by default). The 3D
Viewport then shows:

- role labels at the head of every mapped bone (`FILE` blue; purple when the exporter keeps a non-deform bone;
  a purple `⚠` when the role is not in the set's vocabulary, so the exporter drops it, `SK:59`); every
  mapped bone keeps a dot even when its label is left out to avoid overlaps;
- for each camera hint: its display name and role (label > object name > role, `CAM:119`), a `BLENDER` label
  with Blender's own lens, sensor fit and shift (Blender draws its usual frustum), and, dashed in blue, the
  projection the export is predicted to write; a line and crosshair to the subject point, which does not
  orient the camera; a star on the hint a host would pick automatically for `default_view` ("SHOULD;
  automatic choice only", `CAM:103`), from the predicted node order until a preview export gives the real one;
- a crosshair at each look-at marker with its hint.

The popover and the Overlay section switch the three layers. Labels on armatures with more than 80 mapped bones show
only while the armature is selected.

## Files

| File | What it is |
|---|---|
| `debug-tokens.json` | The shared visual vocabulary (`khr-debug-tokens/1`), vendored unchanged |
| `khr_debug_style.py` | Token access: badge words and sRGB colours (HTML, viewport text and lines alike) |
| `khr-character-semantics-1.schema.json` | The X-1 summary schema (`khr-character-semantics/1`), vendored unchanged |
| `summary.py` | The X-1 summariser for the file and spec-calc layers |
| `policy.py` | The exporter's policy table |
| `report.py` | The JSON and HTML report writer |
| `inspect.py` | The KHR Inspect sidebar, the prediction and the preview export |
| `overlay.py` | The viewport overlay (draw handlers exist only while it is on) and its header popover |
| `report_tour.png` | Screenshot for the report tour above |

## Tests

From the root of a checkout, with only Blender installed:

    blender -b --factory-startup --python tests/khr_character/run_tests.py

The runner loads this checkout's add-on (not the one bundled with Blender) and stops if it cannot. The debug
tests are `tests/khr_character/test_debug_*.py`. Optional cross-checks against the shared debug-tool folder run
when `KHR_DEBUG_SHARED` (and, for the goldens, `KHR_DEBUG_SAMPLES`) are set; otherwise they are skipped.
