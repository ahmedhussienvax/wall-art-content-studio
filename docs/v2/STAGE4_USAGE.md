# V2 Stage 4: templates and mockups for 6–12 pieces

Stage 4 adds versioned wall templates, deterministic full-composition and frontal-detail images, and separate template/mockup decisions. It supports each count from 6 through 12, mixed sizes and multiple rows. Existing smaller-layout workflows remain available through their existing commands. See [ADR 004](ADR-004-template-production.md) and the [milestone record](STAGE4_MILESTONE.md).

Run commands from the directory containing `workflow.py`. To use an isolated data workspace, put `--root DATA_ROOT` before `v2`; input paths are relative to that data root. Preparing or implementing a template does not approve it.

## Start with an editable illustrative draft

```powershell
python workflow.py v2 prepare Batch_001
python workflow.py v2 templates prepare Batch_001 --count 6
```

`--count` accepts 6, 7, 8, 9, 10, 11 or 12. Preparation returns `draft_path`, `background_path` and `template_id`. The generated `illustrative-6` draft uses a locally drawn synthetic background and assumed coordinate dimensions. It is a starting example, not an owner-approved room reference or measured installation plan. Repeating preparation preserves an existing editable draft.

Edit the returned JSON draft. Use your actual room background and measured layout where available, retain uncertainty where it is not, and keep source files unchanged. Template geometry must match the selected artistic candidate's layout exactly; changing its arrangement requires submitting and reviewing the matching candidate through [Stage 3](STAGE3_USAGE.md).

## Template fields

The top-level document has `schema_version: 2` and `kind: "wall-template"`:

| Field | Meaning |
| --- | --- |
| `template_id`, `name` | Stable working identifier and a descriptive title. |
| `layout` | The existing [V2 layout contract](USAGE.md): wall, scale/evidence, 6–12 distinct slots, print/frame/mat dimensions, positions and minimum spacing. |
| `background` | Local `path` plus `origin`, `rights` and `evidence`. Unresolved provenance blocks approval; nonempty statements document the operator's evidence, not independently proven rights. |
| `projection` | `kind` is `front-facing` or `perspective`; `quad` lists `[x,y]` corners in top-left, top-right, bottom-right, bottom-left order. |
| `finish` | Six-digit hexadecimal `frame_color` and `mat_color`, plus `shadow` settings. |
| `output` | Integer `width_px`, `height_px` and `detail_px`. |

All quad coordinates refer to the **output canvas in pixels**. The background is proportionally contained and centered on that canvas, with padding when needed; it is not cropped or stretched. Place the quad against that fitted background. A front-facing rectangle must preserve the declared wall's aspect ratio. Perspective uses a planar projective transform; corners must be ordered, convex, within the canvas and sufficiently separated for stable rendering. Pixel coordinates never establish physical scale.

Use `layout.wall.scale: "illustrative"` for assumed dimensions. `"measured"` requires actual wall measurement evidence. Approved illustrative templates and mockups remain illustrative; they cannot establish measured installation claims.

Output sides are 256–2400 pixels, capped at four million pixels in total; frontal-detail size is 256–1600 pixels. Background/artwork inputs are single-frame local raster images, capped at 64 MiB, 24 million pixels and 12,000 pixels per side. A selected render is also capped at 128 MiB of input bytes. Unsupported, degenerate or oversized inputs fail explicitly. Shadow offsets and blur use 0–32 pixels; opacity uses 0–0.6. These are rendering settings, not physical measurements.

Print plus mat and frame borders must equal outer-frame dimensions. Slots must remain within the wall, satisfy declared gaps and contain distinct artwork identities. Complete artwork is proportionally fitted inside each print aperture, with no automatic crop, mirroring or inferred clean-master substitution. EXIF orientation is respected and transparency is flattened over white.

## Submit and review the template

For the six-piece example, use the returned draft path:

```powershell
python workflow.py v2 templates submit Batch_001 work/v2/Batch_001/template-drafts/illustrative-6.draft.json
python workflow.py v2 templates review Batch_001 illustrative-6
```

Submission snapshots the background and draft, retains immutable template versions and generates a layout study with placeholder slots. Review returns `review_path` and the exact `review_hash`. Open the local HTML and inspect the complete wall, slot geometry, background placement, finishes, scale and unresolved evidence. Placeholder slots are not selected artwork.

Only after the owner decides on that displayed version:

```powershell
python workflow.py v2 templates decide Batch_001 illustrative-6 approve --expected-hash REVIEW_HASH --reviewer REVIEWER --evidence "ACTUAL_DECISION_TEXT_OR_REFERENCE"
```

The uppercase arguments are placeholders. Substitute the exact displayed hash, actual reviewer and real evidence. `reject` and `request-changes` record the corresponding feedback. Template approval covers its background, declared geometry, projection and finishes; it does not approve an artistic selection or product facts.

## Render a selected candidate

First submit the image-capable agent's candidate through Stage 3, using the template's exact layout. Supply actual inspection and curatorial evidence; do not copy synthetic evidence into a real batch.

```powershell
python workflow.py v2 mockups render Batch_001 CANDIDATE_ID illustrative-6
python workflow.py v2 mockups review Batch_001 CANDIDATE_ID illustrative-6
```

Rendering returns `full_path`, per-slot `details`, a render version, scale and approval blockers. It can create a clearly provisional preview while factual or approval prerequisites are incomplete. Product photographs remain intact, including photographed frames and shadows, and are labeled as unsuitable for clean-master production rendering. The renderer never silently substitutes another source.

The local review shows the complete projected composition and each piece's **frontal detail**. Those details preserve the full framed source; the whole composition shows perspective placement. Open original snapshots when inspecting fine source detail. Rendering and receiving image paths do not themselves constitute visual inspection.

Keep the HTML review and its manifest with the PNG files: they carry the scale, provisional status, evidence and decisions. PNGs preserve the declared canvas without covering artwork with status overlays. An older render keeps its saved scale label when current template requirements change; its review separately reports stale dependencies.

A mockup becomes eligible for approval only with the matching current template decision, current creative approval, compatible approved source/product evidence, and the exact selected approved artwork-only masters. An approved photo/master mapping alone does not make the original product photograph a clean master.

After actual review and an owner decision:

```powershell
python workflow.py v2 mockups decide Batch_001 CANDIDATE_ID illustrative-6 approve --expected-hash REVIEW_HASH --reviewer REVIEWER --evidence "ACTUAL_DECISION_TEXT_OR_REFERENCE"
```

This approves the exact rendered version and its current dependencies. It does not approve articles or publication. A general instruction to implement Stage 4 is not template or mockup consent.

## Check readiness and revise safely

```powershell
python workflow.py v2 readiness Batch_001 PROPOSAL.json --template-id illustrative-6
python workflow.py v2 status Batch_001
```

Readiness takes the standalone V2 proposal, not an outer candidates draft. `--template-id` selects the template/mockup pair; it is optional for the existing source/product check. Read `template_ready`, `mockup_ready`, `template_mockup_ready`, `template_mockup_blockers` and their dependencies. Existing source/product and creative results remain separate. `passed: true` is not production readiness; full `production_ready` remains false pending later integration and actual approvals.

Changing selected artwork, observations, candidate layout, template settings/background version or relevant approvals requires the affected current render and review. Unselected edits and same-byte filename aliases do not give a changed selection new authority. Returning to an older substantive version cannot reactivate its historical approval. Arabic-only editorial changes remain separate from English wording and from the rendered artistic selection.

Repeated unchanged submissions/renders preserve saved versions and bytes. Replaying a historical decision cannot replace a later reversal. Missing or altered snapshots, rendered files, history or committed heads block current authority. Read commands do not repair records. Preserve an interrupted operation and retry its exact request while the original inputs remain current; do not delete journal records or rewrite pointers to clear a blocker.

For example, a stale decision produces a `Stale wall review` error. Show the current version and obtain a new actual decision; never replace the hash while carrying consent forward from an earlier view. A layout mismatch requires a matching submitted candidate/template, not an edited approval record.
