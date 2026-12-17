# V2 foundation commands and artifacts

The foundation prepares source evidence and validates declared layouts and proposals. [MILESTONE.md](MILESTONE.md) records its historical verification and installation status. The [implemented and verified Stage 2](STAGE2_VERIFICATION-2026-09-29.md) adds individual source/product decisions, fact versions and selected readiness, described in the [Stage 2 guide](STAGE2_USAGE.md). The commands on this page prepare and validate declarations; they do not themselves record decisions, render layouts, launch agents or publish content. Full V2 production remains incomplete. Stage 2 installation is recorded separately by `docs/v2/STAGE2_INSTALLATION-2026-09-29.json` after target checks succeed.

## Select the workspace

Run the examples from the Framzia project containing this code. The default data root is the directory containing `workflow.py`. To use an existing isolated copy, put the global option before the subcommand:

```powershell
python workflow.py --root .tmp/v2-sandbox v2 status Batch_001
```

That example requires `.tmp/v2-sandbox/` to be the intended data workspace. Paths used to read batch files, masters, manifests and validation documents are relative to the selected data root, including paths inside a pair manifest. They cannot be absolute, contain `..` or a drive prefix, or pass through a symlink or junction. Windows-anchored paths are rejected even on a different operating system. `--root` itself selects the data workspace and is not subject to the relative-input restriction. Optional source metadata paths are declarations checked separately below.

## Prepare and inspect a batch

Place supported images directly in `inbox/Batch_001/`; optionally include `products.csv`. Finish copying before running:

```powershell
python workflow.py v2 prepare Batch_001
python workflow.py v2 status Batch_001
```

V2 preparation does not require a preceding legacy `scan`. When legacy work exists for that batch, it snapshots its current evidence without rewriting it. Imported catalog records retain `verification: "unverified"`. Imported visual notes retain `provenance: "legacy_observation_unverified"`. Language decisions are classified as `legacy_recorded_decision`; this does not establish independent owner consent.

The commands print JSON. Useful status fields are:

| Field | Meaning |
| --- | --- |
| `prepared`, `preparation_complete` | A complete V2 intake revision exists. |
| `revision` | Digest of the current preparation document. |
| `files`, `distinct_contents` | Current prepared image count and unique byte fingerprints. |
| `registered_contents` | Source identities retained across preparations and master imports; this can exceed the current batch count. |
| `legacy_sets`, `legacy_language_decisions` | Imported historical counts, not new approvals. |
| `source_inputs_current` | Current batch inputs still match the preparation. |
| `source_review` | Current report path/counts and whether its preparation and source inputs still match. Its `path` names `review.json`. |
| `unverified_product_records` | Imported catalog row count; imported rows remain unverified even when separate Stage 2 fact decisions exist. |
| `unresolved_artwork_sources` | Prepared content identities without current source approval. Preparation and proposed mappings do not resolve them. |
| `source_reviews`, `product_reviews` | Stage 2 current review-status counts and total decision counts; see the [Stage 2 guide](STAGE2_USAGE.md#read-status-and-preserve-history). |
| `new_approvals`, `production_ready` | Stage 2 approval-record count across current prepared identities, and `false`. Historical/reversed approval records are included in the count; status itself records no decision. |
| `next_actions` | Source, product and creative review still needed. |

Status verifies recorded snapshot hashes and, when present, source-review files. A successful preparation is not a creative review. A supported image that cannot be decoded fails preparation; V2 does not silently turn it into a valid source.

Outputs are under the data root:

| Path | Role |
| --- | --- |
| `work/v2/blobs/<sha256>` | Create-only snapshots of original bytes, including imported evidence. |
| `work/v2/Batch_001/registry.json` | Content identities, image metadata and retained path aliases. |
| `work/v2/Batch_001/revisions/<revision>.json` | Create-only preparation records. |
| `work/v2/Batch_001/current.json` | Current preparation pointer. |

Exact duplicate bytes share a SHA-256 identity. Moving unchanged bytes inside the batch and preparing again retains that identity and previous aliases; changed bytes create another identity. Repeating unchanged preparation retains the revision and earlier reviews. Never edit snapshots, saved preparations or review records to make a check pass.

## Stage candidate artwork-only masters

Copy candidate originals byte for byte into a separate folder inside the data root, for example `source-inputs/Batch_001/masters/`. Keep the owner's original folder and `inbox/Batch_001/` intact. Do not put masters under `work/v2/`, which is reserved for generated evidence. The master folder is scanned recursively for supported images. Every encountered entry is checked before descent; even an empty linked subfolder is rejected.

The alternative folder checked on 2026-09-28 contained 219 byte-identical copies of the product photographs. It cannot resolve the clean-master requirement. Actual artwork-only originals are needed for production review, while code completion and verification can proceed independently.

After staging real candidates:

```powershell
python workflow.py v2 sources Batch_001 --masters source-inputs/Batch_001/masters
```

Without `--pairs`, the command considers case-insensitive exact filenames, then exact stems if no full-name match exists. A unique match is only a proposal. Conflicting proposed master identities for aliases of the same photo content are reported as ambiguous for every alias. Ambiguous matches require a chosen pair; an identical photo/master fingerprint is `unsuitable`, not a clean-master proposal. Filename matching does not inspect the depicted artwork or prove product identity.

The JSON result includes `review_hash`, `manifest_path` and `review_path`. Open the HTML file named by `review_path`; do not guess a revision folder. Reports live at:

```text
work/v2/Batch_001/source-reviews/<review_hash>/review.json
work/v2/Batch_001/source-reviews/<review_hash>/review.html
work/v2/Batch_001/source-reviews/<review_hash>/images/<sha256>.jpg
work/v2/Batch_001/source-review-current.json
```

The report shows product photos, candidate masters, exact paths and hashes, with proposed, ambiguous, unmatched and unsuitable cases. JPEG previews are resized and padded for comparison; original snapshots retain their bytes. No cropping or background removal is performed. Inspect the full originals when the preview is insufficient.

Changed files, a changed pair manifest, or changes to the master-folder image inventory make a saved source comparison stale. `source_review.current` also becomes false when the prepared batch inputs are stale, including catalog changes. Run `prepare` again if batch inputs changed, then rerun `sources` to create the corresponding comparison. The earlier report remains history. Stage 2 decisions require a separate individual `v2 review` view; the batch comparison remains an unapproved proposal and its hash is not a decision token.

### Explicit photo/master pairs

Use an explicit manifest when filenames differ or matching is ambiguous. Each pair needs a current batch photo, a candidate from `--masters`, and their exact lowercase SHA-256 hashes. A photo can appear only once. Aliases of identical photo bytes cannot claim different master identities. Photos omitted from the manifest remain unmatched.

The following PowerShell example uses the default project root and assumes you have deliberately chosen the two candidate files at the paths shown. Replace both example paths with your actual review pair before running it. When using a different `--root`, calculate hashes from that data root and retain paths relative to it in the manifest. This creates a manifest for review; it does not confirm that the mapping is correct.

```powershell
$photoPath = 'inbox/Batch_001/product-photo.jpg'
$masterPath = 'source-inputs/Batch_001/masters/artwork-master.png'
$photoHash = (Get-FileHash -LiteralPath $photoPath -Algorithm SHA256).Hash.ToLowerInvariant()
$masterHash = (Get-FileHash -LiteralPath $masterPath -Algorithm SHA256).Hash.ToLowerInvariant()
$pairDocument = @{
    schema_version = 2
    kind = 'source-pairs'
    pairs = @(@{
        photo = $photoPath
        master = $masterPath
        photo_sha256 = $photoHash
        master_sha256 = $masterHash
    })
}
$pairDocument | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath 'source-inputs/Batch_001/pairs.json' -Encoding utf8
python workflow.py v2 sources Batch_001 --masters source-inputs/Batch_001/masters --pairs source-inputs/Batch_001/pairs.json
```

Use a fresh manifest name when preserving an existing draft. The source command snapshots the manifest used for each saved report. Hash mismatch stops the command; inspect the changed inputs and prepare a new review instead of modifying historical evidence.

## Validate declared geometry

`v2 validate` accepts UTF-8 JSON with `schema_version: 2` and `kind: "layout"` or `kind: "proposal"`. It prints the result and writes no artifact. It validates declarations only: source hash syntax and distinctness, selected fields, geometry and dependencies. It does not read source bytes, look up registry membership, inspect artistic quality or verify catalog facts.

Save the following synthetic single-slot contract example as `source-inputs/layout-example.json`, creating that folder if needed:

```json
{
  "schema_version": 2,
  "kind": "layout",
  "layout_id": "example-slot",
  "version": 1,
  "units": "cm",
  "coordinate_origin": "top-left",
  "wall": {"width_cm": 80, "height_cm": 80, "scale": "illustrative", "evidence": "Synthetic example; no measured room."},
  "minimum_gap_cm": 5,
  "slots": [
    {
      "slot_id": "slot-a",
      "x_cm": 20,
      "y_cm": 15,
      "print": {"width_cm": 30, "height_cm": 40},
      "outer_frame": {"width_cm": 36, "height_cm": 46},
      "mat_cm": {"left": 2, "right": 2, "top": 2, "bottom": 2},
      "frame_cm": {"left": 1, "right": 1, "top": 1, "bottom": 1}
    }
  ]
}
```

```powershell
python workflow.py v2 validate source-inputs/layout-example.json
```

This example declares one slot to show the contract. Any nonempty slot list is supported by the validator; slot IDs must be unique, and layout `version` must be a positive integer. Batch, layout, proposal and slot IDs use 1–80 ASCII letters, digits, underscores or hyphens, starting with a letter or digit. Multi-slot tests cover 3, 4, 5, 6 and 12 slots, including mixed dimensions. These fixtures do not supply production room templates, and validation does not extend the legacy horizontal renderer.

Coordinates identify each outer frame's top-left corner. Dimensions must be finite and positive. Coordinates, border thicknesses and `minimum_gap_cm` must be finite and nonnegative. The outer frame equals the print plus left/right or top/bottom mat and frame borders. Frames must fit within the wall and cannot overlap. Minimum gap is the shortest Euclidean distance between their outer rectangles. A zero gap permits touching edges.

`wall.scale` is `illustrative` or `measured`; `wall.evidence` is always text and must be nonempty for measured walls. The validator checks that evidence is present, not that a measurement is true. A measured label must not be used without actual measurements. Unknown fields in these fixed-shape objects are rejected.

### Proposal fields and dependencies

A proposal embeds the entire layout, not a path or layout ID alone. Required top-level fields are `schema_version`, `kind`, `proposal_id`, `name`, `rationale`, `room`, `layout`, `sources`, `products`, `observations` and `assignments`. `editorial` is optional. `name`, `rationale` and `room` must be nonempty text; a populated rationale does not substitute for inspection.

| Record | Contract |
| --- | --- |
| `sources` | Object keyed by lowercase 64-character SHA-256. Selected records require matching `sha256`, `source_kind` (`unknown`, `product_photo` or `artwork_master`) and `review_status: "unreviewed"`. Optional declared metadata: `aliases`, `snapshot`, `media_type`, `width_px`, `height_px`. A declared source kind does not prove artwork-only quality. |
| `products` | Object keyed by product ID. A selected record requires matching `product_id`, `verification: "unverified"`, `supported_print_sizes_cm` and `facts`. Sizes are width/height objects, or `null`/an empty list while unknown. Nonempty declared sizes must contain the selected print size. When `facts.sizes_cm` is supplied, it uses strings such as `30x40;45x60` and must also permit the selected size. |
| `observations` | Object keyed by source SHA-256. Every selected source needs nonempty text describing the actual observation; synthetic fixtures must identify their observations as synthetic. |
| `assignments` | Exactly one record per slot with `slot_id`, `source_sha256`, `product_id` and `presentation`. Every selected source identity must be distinct. `product_id: null` is allowed while the product mapping is unknown; it remains a production blocker. |
| `presentation` | `fit: "contain"` and `crop: null`, or a crop object with `units: "normalized"`, `x`, `y`, `width`, `height`. Coordinates are nonnegative source fractions; width/height are positive and the rectangle must fit within `[0, 1]`. Crop is recorded intent, not an executed transform. |
| `editorial` | Optional `ar` and/or `en` objects; each requires nonempty `title` and `body`. Missing editions remain in `pending_languages` and get no invented language fingerprint. |

For optional selected-source metadata, `width_px` and `height_px` must be positive integers, `media_type` must be nonempty text, `aliases` must be a list of nonempty relative paths, and `snapshot` must be a nonempty relative path. Absolute, Windows-anchored and parent-traversal metadata paths are rejected. These declarations are not read or checked for existence; use preparation/source review to verify actual file bytes.

Save this synthetic proposal as `source-inputs/proposal-example.json`. Its declared hash is an example marker with no corresponding image; this demonstrates why a structurally valid result cannot establish source readiness.

```json
{
  "schema_version": 2,
  "kind": "proposal",
  "proposal_id": "example-proposal",
  "name": "Synthetic contract example",
  "rationale": "Exercise one declared assignment; no artistic selection was performed.",
  "room": "Illustrative wall",
  "layout": {
    "schema_version": 2,
    "kind": "layout",
    "layout_id": "example-slot",
    "version": 1,
    "units": "cm",
    "coordinate_origin": "top-left",
    "wall": {"width_cm": 80, "height_cm": 80, "scale": "illustrative", "evidence": "Synthetic example; no measured room."},
    "minimum_gap_cm": 5,
    "slots": [{
      "slot_id": "slot-a", "x_cm": 20, "y_cm": 15,
      "print": {"width_cm": 30, "height_cm": 40},
      "outer_frame": {"width_cm": 36, "height_cm": 46},
      "mat_cm": {"left": 2, "right": 2, "top": 2, "bottom": 2},
      "frame_cm": {"left": 1, "right": 1, "top": 1, "bottom": 1}
    }]
  },
  "sources": {
    "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef": {
      "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
      "source_kind": "unknown",
      "review_status": "unreviewed"
    }
  },
  "products": {},
  "observations": {
    "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef": "Synthetic declaration only; no real artwork inspected."
  },
  "assignments": [{
    "slot_id": "slot-a",
    "source_sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
    "product_id": null,
    "presentation": {"fit": "contain", "crop": null}
  }]
}
```

```powershell
python workflow.py v2 validate source-inputs/proposal-example.json
```

A valid document returns `passed: true` with `production_ready: false`, unresolved `production_blockers`, and fingerprints. The proposal example leaves both languages pending. Validation accepts only declared unreviewed sources and unverified products; setting a status to approved or verified cannot replace separate Stage 2 decision records. Use `v2 readiness` in the [Stage 2 guide](STAGE2_USAGE.md#check-a-selected-proposal) to resolve a real selected proposal against those records.

The shared fingerprint includes proposal identity/name/rationale/room, the full layout, slot-to-artwork placement, presentation, selected source identity/kind/status, selected observations and selected products. Assignment records are sorted by slot ID before hashing. Unselected sources, products and observations, and optional source aliases/metadata, do not participate. Reordering the layout's slot list does affect the full-layout dependency.

Each present language fingerprint includes that shared fingerprint and only its own editorial payload. An Arabic-only wording change leaves English unchanged; a shared fact change affects both present editions. These fingerprints are returned for V2 documents and are not connected to the legacy renderer or article approval pipeline.

## Existing proposal submissions

The legacy `submit` path now compares only the observations belonging to a set's selected artwork, while retaining the batch revision and all other submitted fields. An unrelated note edit preserves the current set's literal proposal hash, saved files and historical decisions. New proposal records contain selected observations only; existing global-note records are not rewritten.

A meaningful selected change creates the corresponding version. If that exact version already exists, submission reuses its intact proposal and review board without regenerating them. A missing or altered saved proposal is an error, not an invitation to repair history automatically. Decisions remain bound to the exact version they originally approved; an approval for a different hash cannot carry over.

## Failures and recovery

Malformed input exits nonzero with `Workflow error: ...`; passing structural validation can still report production blockers. Correct drafts and rerun the command. Examples of implemented errors include:

| Error | Action |
| --- | --- |
| `Run 'v2 prepare Batch_001' before requesting this V2 operation.` | Prepare that batch before running `sources`. |
| `Source pair hash mismatch: an input changed or the supplied identity is incorrect.` | Inspect both actual files, recompute the chosen pair's hashes and prepare a new review. |
| `V2 paths must be relative to the workspace without '..'.` | Move/copy inputs into the chosen data workspace and pass their relative paths. |
| `slot slot-a: outer frame must equal print plus mat and frame borders.` | Correct the draft's physical dimensions; do not alter source evidence. |
| `V2 snapshot integrity failure: ...` | Stop using that evidence and investigate the mismatch. Do not rewrite the recorded hash to accept changed bytes. |

V2 mutations use `work/v2/.lock`; legacy commands use `.workflow.lock`. Avoid simultaneous changes to the same batch or source files. If a process crashes, first confirm it has stopped; only then remove its single stale lock. Keep `work/`, historical records and source originals intact.
